"""Bundle-only lazy CUDA loaders; reuse native decoding and pure CTC geometry."""
import gc
import hashlib
import importlib.metadata
import os
import time
import wave
from pathlib import Path
import numpy as np
from meettrace_asr.config import canonical_hash
from .config import Config
from meettrace_asr.native import NativeRuntime
from meettrace_asr.runtime import inspect_audio, windows
from meettrace_data.io import digest
from .decode import window
from .decode_control import POLICY as DECODE_POLICY
from meettrace_alignment.runtime import acoustic_windows, owned_frames, geometry
from meettrace_data.io import DataError, secure_path
from .policy import VERSIONS, ASR_VERSION, POLICY, load_json
from .lifecycle import scrub_failure


def strict_loading(info):
    if set(info)!={'missing_keys','unexpected_keys','mismatched_keys','error_msgs'} or any(
            not isinstance(info[k],list) or info[k] for k in info):
        raise DataError('incomplete safetensors loading is not allowed')


def prepare_torch(context):
    context.check()
    if os.environ.get('CUBLAS_WORKSPACE_CONFIG') not in (None,':4096:8'):
        raise DataError('incompatible CUBLAS workspace')
    os.environ.update(CUBLAS_WORKSPACE_CONFIG=':4096:8',HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1')
    for package,version in VERSIONS.items():
        if importlib.metadata.version(package).split('+')[0]!=version:
            raise DataError('unsupported runtime version: '+package)
    import torch
    if not torch.cuda.is_available():raise DataError('CUDA:0 required; no CPU fallback')
    # Peak accounting requires an initialized CUDA context on a fresh process.
    torch.cuda.init();torch.cuda.set_device(0)
    torch.manual_seed(0);torch.use_deterministic_algorithms(True)
    torch.backends.cuda.matmul.allow_tf32=False;torch.backends.cudnn.allow_tf32=False
    context.check();return torch


class ManagedRuntime:
    torch=None
    model=None
    processor=None

    def close(self):
        self.model=None;self.processor=None
        gc.collect()
        if self.torch is not None:
            self.torch.cuda.empty_cache()
            return {'cuda_allocated_bytes_after_close':self.torch.cuda.memory_allocated(0),
                    'cuda_reserved_bytes_after_close':self.torch.cuda.memory_reserved(0)}
        return {}

    def environment(self):
        torch=self.torch
        return {'loading_info':self.loading_info,'versions':{p:importlib.metadata.version(p) for p in VERSIONS},
            'device':torch.cuda.get_device_name(0),'cuda_runtime':torch.version.cuda,
            'parameter_dtype':str(next(self.model.parameters()).dtype),
            'parameter_device':str(next(self.model.parameters()).device),'model_training':self.model.training,
            'attention_implementation':self.model.config._attn_implementation,
            'deterministic':torch.are_deterministic_algorithms_enabled(),
            'tf32_matmul':torch.backends.cuda.matmul.allow_tf32,'tf32_cudnn':torch.backends.cudnn.allow_tf32,
            'cuda_peak_allocated_bytes':torch.cuda.max_memory_allocated(0),
            'cuda_peak_reserved_bytes':torch.cuda.max_memory_reserved(0)}


class WhisperRuntime(ManagedRuntime,NativeRuntime):
    def __init__(self,bundle,manifest,context):
        self.model=self.processor=self.torch=None;failure=None
        try:
            self.torch=prepare_torch(context);self.torch.cuda.reset_peak_memory_stats(0)
            from transformers import WhisperProcessor,WhisperForConditionalGeneration,StoppingCriteria,StoppingCriteriaList
            root=Path(bundle)/'asr';self.config=Config().checked();self.dtype=self.torch.float16
            self.StoppingCriteria,self.StoppingCriteriaList=StoppingCriteria,StoppingCriteriaList
            self.processor=WhisperProcessor.from_pretrained(root,local_files_only=True)
            self.processor.tokenizer.set_prefix_tokens(language='english',task='transcribe',predict_timestamps=True)
            if self.processor.tokenizer.encode('',add_special_tokens=True)!=[50258,50259,50359,50257]:
                raise DataError('actual English/transcribe tokenizer prefix differs')
            self.model,self.loading_info=WhisperForConditionalGeneration.from_pretrained(root,
                local_files_only=True,use_safetensors=True,torch_dtype=self.dtype,attn_implementation='eager',output_loading_info=True)
            strict_loading(self.loading_info)
            self.model=self.model.to('cuda:0').eval();self.model.generation_config.forced_decoder_ids=None
            self.weight_identity=manifest['weight_identity'];self.model_version=ASR_VERSION
            if self.model.config.use_cache is not True or self.model.training:
                raise DataError('Whisper inference cache/eval configuration differs')
            context.check()
        except BaseException as exc:
            failure=scrub_failure(exc,'Whisper loading')
            failure.resource_after_close=self.close()
        if failure is not None:raise failure from None

    def infer(self,path,context,*,progress=None):
        if progress is None:progress=getattr(self,'progress',None)
        context.check();self.synchronize();started=time.perf_counter()
        identity=inspect_audio(path);chunks=[]
        with wave.open(str(secure_path(path)),'rb') as audio:
            for index,(start,end) in enumerate(windows(identity['samples'])):
                context.check();audio.setpos(start);pcm=audio.readframes(end-start)
                if len(pcm)!=(end-start)*2:raise DataError('truncated original input PCM')
                evidence=window(self,pcm,start,context)
                chunks.append({'start_sample':start,'end_sample':end,'pcm_sha256':hashlib.sha256(pcm).hexdigest(),
                    'text':evidence['control']['text'],**evidence})
                if self.torch.cuda.max_memory_allocated(0)>POLICY['max_gpu_allocated_bytes']:
                    raise DataError('observed GPU allocated memory exceeded safety budget')
                if progress:progress(index+1,len(windows(identity['samples'])))
        context.check()
        if digest(path)!=identity['audio_sha256']:raise DataError('audio changed during inference')
        result={**identity,'text':' '.join(c['text'] for c in chunks if c['text']),'chunks':chunks,
            'inference_seconds':time.perf_counter()-started,'inference_policy':DECODE_POLICY,
            'model_id':self.config.model_id,'base_model_revision':self.weight_identity['base_model_revision'],
            'model_revision':ASR_VERSION,'model_version':ASR_VERSION,
            'weights_sha256':self.weight_identity['weights_sha256'],'config_sha256':canonical_hash(self.weight_identity)}
        self.last_prediction=result
        return result

    def environment(self):
        return {**super().environment(),'use_cache':self.model.config.use_cache,
            'actual_tokenizer_empty_english_transcribe_ids':self.processor.tokenizer.encode('',add_special_tokens=True),
            'generation_config_sha256':canonical_hash(self.model.generation_config.to_dict())}


class RobustRuntime(ManagedRuntime):
    def __init__(self,bundle,manifest,context):
        self.model=self.processor=self.torch=None;failure=None
        try:
            self.torch=prepare_torch(context);self.torch.cuda.reset_peak_memory_stats(0)
            from transformers import Wav2Vec2Processor,Wav2Vec2ForCTC
            root=Path(bundle)/'alignment';self.vocab=load_json(root/'vocab.json')
            self.processor=Wav2Vec2Processor.from_pretrained(root,local_files_only=True)
            self.model,self.loading_info=Wav2Vec2ForCTC.from_pretrained(root,local_files_only=True,
                use_safetensors=True,dtype=self.torch.float32,attn_implementation='eager',output_loading_info=True)
            strict_loading(self.loading_info)
            cfg=self.model.config;extractor=self.processor.feature_extractor
            if (geometry(cfg.conv_kernel,cfg.conv_stride)!=(400,320) or cfg.pad_token_id!=0 or cfg.vocab_size!=32
                    or cfg.feat_extract_norm!='layer' or cfg.do_stable_layer_norm is not True
                    or cfg.hidden_size!=1024 or cfg.num_hidden_layers!=24 or getattr(cfg,'add_adapter',False)
                    or extractor.return_attention_mask is not True or extractor.sampling_rate!=16000
                    or extractor.do_normalize is not True or extractor.padding_side!='right'
                    or extractor.padding_value!=0 or len(self.vocab)!=32 or self.vocab.get('<pad>')!=0
                    or self.vocab.get('|')!=4 or self.vocab.get('A')!=8):
                raise DataError('Robust official geometry/processor/config/vocabulary differs')
            self.model=self.model.to('cuda:0').eval();context.check()
        except BaseException as exc:
            failure=scrub_failure(exc,'Robust loading')
            failure.resource_after_close=self.close()
        if failure is not None:raise failure from None

    def environment(self):
        cfg=self.model.config
        return {**super().environment(),'effective_inference_config':{
            **{key:getattr(cfg,key) for key in ('feat_extract_norm','do_stable_layer_norm','hidden_size',
                'num_hidden_layers','mask_time_prob','mask_feature_prob','apply_spec_augment','conv_kernel','conv_stride')},
            'return_attention_mask':self.processor.feature_extractor.return_attention_mask,
            'inference_config_overrides':{}}}

    def emissions(self,path,samples,context,progress=None):
        probabilities,frame_centers,windows=[],[],[]
        torch=self.torch;torch.cuda.synchronize(0);started=time.perf_counter()
        with wave.open(str(secure_path(path)),'rb') as audio:
            for index,(start,end,lo,hi) in enumerate(acoustic_windows(samples)):
                context.check();centers,keep=owned_frames(start,end,lo,hi)
                if not len(centers):continue
                audio.setpos(start);raw=audio.readframes(end-start)
                if len(raw)!=(end-start)*2:raise DataError('Robust PCM truncated')
                waveform=np.frombuffer(raw,dtype='<i2').astype(np.float32)/32768.
                features=self.processor(waveform,sampling_rate=16000,return_tensors='pt',padding=False,return_attention_mask=True)
                if (tuple(features.input_values.shape)!=(1,len(waveform))
                        or tuple(features.attention_mask.shape)!=(1,len(waveform))
                        or not np.all(np.asarray(features.attention_mask)==1)):
                    raise DataError('Robust complete unpadded attention mask differs')
                context.check()
                with torch.inference_mode():
                    logits=self.model(input_values=features.input_values.to('cuda:0',dtype=torch.float32),
                        attention_mask=features.attention_mask.to('cuda:0')).logits
                    if tuple(logits.shape)!=(1,len(centers),32) or not torch.isfinite(logits).all():
                        raise DataError('Robust logits/grid differ')
                    result=logits[0].log_softmax(-1).cpu().numpy()
                context.check();probabilities.append(result[keep]);frame_centers.append(centers[keep])
                windows.append({'start_sample':start,'end_sample':end,'core_start_sample':lo,'core_end_sample':hi,
                    'emission_frames':len(centers),'owned_frames':int(keep.sum()),'attention_mask_passed':True})
                if progress:progress(index+1,len(list(acoustic_windows(samples))))
        torch.cuda.synchronize(0);context.check()
        probs=np.concatenate(probabilities) if probabilities else np.empty((0,32),dtype=np.float32)
        centers=np.concatenate(frame_centers) if frame_centers else np.empty(0)
        count=max(0,(samples-400)//320+1)
        if len(centers)!=count or not np.array_equal(centers,199.5+320*np.arange(count)):
            raise DataError('Robust fullaudio frame ownership differs')
        self.last_emissions=(probs,centers)
        return probs,centers,{'windows':windows,'acoustic_seconds':time.perf_counter()-started,
            'cuda_peak_allocated_bytes':torch.cuda.max_memory_allocated(0),
            'cuda_peak_reserved_bytes':torch.cuda.max_memory_reserved(0)}
