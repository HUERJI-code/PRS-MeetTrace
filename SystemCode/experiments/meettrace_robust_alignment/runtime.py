"""Pinned Robust-Libri float32 CUDA runtime, official layer-norm processor."""
import importlib.metadata
import json
import os
import time
import wave
import numpy as np
from meettrace_alignment.config import POLICY
from meettrace_alignment.runtime import geometry,acoustic_windows,owned_frames
from meettrace_data.io import DataError,secure_path
from .artifacts import validate
from .config import PROTOCOL


def check_components(config,extractor,vocab):
    if (geometry(config.conv_kernel,config.conv_stride)!=(400,320) or config.pad_token_id!=0 or config.vocab_size!=32
            or config.feat_extract_norm!='layer' or config.do_stable_layer_norm is not True
            or config.hidden_size!=1024 or config.num_hidden_layers!=24 or getattr(config,'add_adapter',False)
            or extractor.return_attention_mask is not True or extractor.sampling_rate!=16000
            or extractor.do_normalize is not True or extractor.padding_side!='right' or extractor.padding_value!=0
            or len(vocab)!=32 or vocab.get('<pad>')!=0 or vocab.get('|')!=4 or vocab.get('A')!=8):
        raise DataError('Robust-Libri official geometry/processor/vocabulary differs')


def processor_features(processor,waveform):
    features=processor(waveform,sampling_rate=16000,return_tensors='pt',padding=False,return_attention_mask=True)
    if (not hasattr(features,'attention_mask') or tuple(features.input_values.shape)!=(1,len(waveform))
            or tuple(features.attention_mask.shape)!=(1,len(waveform))
            or not np.all(np.asarray(features.attention_mask)==1)):
        raise DataError('Robust-Libri unpadded input/mask shape differs')
    return features


def check_loading(info):
    if any(info.get(k)!=[] for k in ('missing_keys','unexpected_keys','mismatched_keys','error_msgs')):
        raise DataError('Robust-Libri checkpoint loading keys differ')


class Runtime:
    def __init__(self,context):
        context.check();root=validate()
        os.environ.setdefault('CUBLAS_WORKSPACE_CONFIG',':4096:8')
        if os.environ['CUBLAS_WORKSPACE_CONFIG']!=':4096:8':raise DataError('Robust-Libri CUBLAS configuration differs')
        for package,version in {'torch':'2.10.0','transformers':'4.57.6','safetensors':'0.7.0','numpy':'2.3.4'}.items():
            if importlib.metadata.version(package).split('+')[0]!=version:raise DataError('Robust-Libri runtime version differs: '+package)
        import torch
        from transformers import Wav2Vec2Processor,Wav2Vec2ForCTC
        if not torch.cuda.is_available():raise DataError('Robust-Libri CUDA unavailable; no CPU fallback')
        self.torch=torch;torch.manual_seed(0);torch.use_deterministic_algorithms(True)
        torch.backends.cuda.matmul.allow_tf32=False;torch.backends.cudnn.allow_tf32=False
        self.vocab=json.loads((root/'vocab.json').read_text(encoding='utf8'))
        self.processor=Wav2Vec2Processor.from_pretrained(root,local_files_only=True)
        self.model,info=Wav2Vec2ForCTC.from_pretrained(root,local_files_only=True,use_safetensors=True,
            dtype=torch.float32,attn_implementation='eager',output_loading_info=True,**PROTOCOL['inference_config_overrides'])
        check_loading(info)
        self.loading_info=info;cfg=self.model.config
        check_components(cfg,self.processor.feature_extractor,self.vocab)
        self.effective_inference_config={k:getattr(cfg,k) for k in ('feat_extract_norm','do_stable_layer_norm',
            'hidden_size','num_hidden_layers','mask_time_prob','mask_feature_prob','apply_spec_augment','conv_kernel','conv_stride')}
        self.effective_inference_config['return_attention_mask']=self.processor.feature_extractor.return_attention_mask
        self.model=self.model.to('cuda:0').eval()
        if self.model.training:raise DataError('Robust-Libri model is not in eval mode')
        context.check()

    def emissions(self,path,samples,context,progress=None):
        probabilities,frame_centers,windows=[],[],[]
        self.torch.cuda.synchronize('cuda:0');started=time.perf_counter()
        self.torch.cuda.reset_peak_memory_stats('cuda:0')
        with wave.open(str(secure_path(path)),'rb') as audio:
            for index,(start,end,lo,hi) in enumerate(acoustic_windows(samples)):
                context.check();centers,keep=owned_frames(start,end,lo,hi)
                if not len(centers):continue
                audio.setpos(start);raw=audio.readframes(end-start)
                if len(raw)!=(end-start)*2:raise DataError('Robust-Libri PCM truncated')
                waveform=np.frombuffer(raw,dtype='<i2').astype(np.float32)/32768.
                features=processor_features(self.processor,waveform);context.check()
                with self.torch.inference_mode():
                    logits=self.model(input_values=features.input_values.to('cuda:0',dtype=self.torch.float32),
                        attention_mask=features.attention_mask.to('cuda:0')).logits
                    if tuple(logits.shape)!=(1,len(centers),32) or not self.torch.isfinite(logits).all():
                        raise DataError('Robust-Libri logits/grid differ')
                    result=logits[0].log_softmax(-1).cpu().numpy()
                context.check();probabilities.append(result[keep]);frame_centers.append(centers[keep])
                windows.append({'start_sample':start,'end_sample':end,'core_start_sample':lo,'core_end_sample':hi,
                    'emission_frames':len(centers),'owned_frames':int(keep.sum()),'attention_mask_passed':True})
                if progress:progress(index+1,len(list(acoustic_windows(samples))))
        self.torch.cuda.synchronize('cuda:0');context.check()
        probs=np.concatenate(probabilities) if probabilities else np.empty((0,32),dtype=np.float32)
        centers=np.concatenate(frame_centers) if frame_centers else np.empty(0)
        count=max(0,(samples-400)//320+1)
        if len(centers)!=count or not np.array_equal(centers,199.5+320*np.arange(count)):
            raise DataError('Robust-Libri global frame ownership differs')
        return probs,centers,{'windows':windows,'acoustic_seconds':time.perf_counter()-started,
            'cuda_peak_allocated_bytes':self.torch.cuda.max_memory_allocated('cuda:0'),
            'cuda_peak_reserved_bytes':self.torch.cuda.max_memory_reserved('cuda:0')}
