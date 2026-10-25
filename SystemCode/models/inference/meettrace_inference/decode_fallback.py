"""Finite v5 fallback with restored generation state."""
from .decode_words import WatchdogAbort
from .decode_control import POLICY,bad_text
from .decode_trace import observe
import hashlib
import copy
import inspect

class SeekBudgetAbort(Exception):pass


def _decode_impl(runtime,pcm,start_sample,mode,context):
    import numpy as np
    from .decode_parse import parse_native,parse_off
    waveform=np.frombuffer(pcm,dtype='<i2').astype(np.float32)/32768.
    context.check()
    features=runtime.processor(waveform,sampling_rate=16000,return_tensors='pt',return_attention_mask=True)
    decode_ids=lambda ids:runtime.processor.tokenizer.decode(ids,skip_special_tokens=True)
    class Check(runtime.StoppingCriteria):
        def __call__(self,input_ids,scores,**kwargs):
            context.check()
            if mode=='off-beam1':
                rows=input_ids.tolist();matches=[bad_text(decode_ids(ids)) for ids in rows]
                if rows and all(matches):raise WatchdogAbort(rows,dict(beam_count=len(rows),matches=matches))
            return False
    kwargs=dict(language='english',task='transcribe',do_sample=False,num_beams=5 if mode in ('native-beam5','off-beam5') else 1,
                max_new_tokens=440,return_timestamps=mode=='native-beam5',condition_on_prev_tokens=False,
                temperature=0.0,return_dict_in_generate=True,stopping_criteria=runtime.StoppingCriteriaList([Check()]))
    if mode=='native-beam5':kwargs['return_segments']=True
    calls=[]
    original=runtime.model.generate_with_fallback
    had_instance='generate_with_fallback' in runtime.model.__dict__
    saved_instance=runtime.model.__dict__.get('generate_with_fallback')
    config=runtime.model.generation_config
    runtime.model.generation_config=copy.deepcopy(config)
    signature=inspect.signature(original)
    def wrapped(*args,**kw):
        bound=signature.bind(*args,**kw).arguments
        if len(calls)>=(POLICY['max_native_seek_calls'] if mode=='native-beam5' else 1):raise SeekBudgetAbort()
        entry=dict(call_index=len(calls),seek_frames=bound['seek'].tolist(),decoder_prefix_ids=bound['decoder_input_ids'].tolist(),status='entered')
        calls.append(entry)
        value=original(*args,**kw)
        entry.update(status='returned',raw_token_rows=[v['sequences'].tolist() for v in value[1]])
        return value
    runtime.model.generate_with_fallback=wrapped
    try:
        with runtime.torch.inference_mode():
            output=runtime.model.generate(features.input_features.to(runtime.config.device,dtype=runtime.dtype),attention_mask=features.attention_mask.to(runtime.config.device),**kwargs)
    except WatchdogAbort as exc:
        runtime.synchronize();context.check()
        return dict(text='',artificial_abort=True,termination='watchdog_abort',partial_raw_token_rows=exc.rows,watchdog_reason=exc.reason,generate_overrides={k:v for k,v in kwargs.items() if k!='stopping_criteria'},segments_available=False,native_call_trace=calls)
    except SeekBudgetAbort:
        runtime.synchronize();context.check()
        return dict(text='',artificial_abort=True,termination='native_seek_budget_abort',native_call_trace=calls,segments_available=False,generate_overrides={k:v for k,v in kwargs.items() if k!='stopping_criteria'})
    finally:
        runtime.model.generation_config=config
        if had_instance:runtime.model.generate_with_fallback=saved_instance
        else:del runtime.model.generate_with_fallback
    runtime.synchronize();context.check()
    text,generation,tokens=parse_native(output,runtime.processor,runtime.model,len(waveform)) if mode=='native-beam5' else parse_off(output,runtime.processor,runtime.model)
    return dict(text=text,generation=generation,token_evidence=tokens,artificial_abort=False,termination='generate_returned',generate_overrides={k:v for k,v in kwargs.items() if k!='stopping_criteria'},segments_available=mode=='native-beam5',native_call_trace=calls)


def decode_fallback(runtime,pcm,start_sample,mode,context):
    if mode not in ('native-beam5','off-beam1','off-beam5'):raise ValueError('unknown mode')
    with observe(runtime) as trace:part=_decode_impl(runtime,pcm,start_sample,mode,context)
    trace.update(pcm_samples=len(pcm)//2,pcm_sha256=hashlib.sha256(pcm).hexdigest(),start_sample=start_sample,end_sample=start_sample+len(pcm)//2)
    part['execution_trace']=trace
    return part
