"""Equivalent v5 selection only; original v4 comparator omitted, original sources unchanged."""
import hashlib
import time
from .decode_trace import observe
from .decode_fallback import decode_fallback
from .decode_control import schedule


def window(runtime,pcm,start_sample,context):
    import numpy as np
    from .decode_primary import decode
    started=time.perf_counter()
    with observe(runtime) as primary_trace:
        text,generation,tokens=decode(runtime,np.frombuffer(pcm,dtype='<i2').astype(np.float32)/32768.,context,1)
    primary=dict(text=text,generation=generation,token_evidence=tokens,start_sample=start_sample,
        end_sample=start_sample+len(pcm)//2,pcm_sha256=hashlib.sha256(pcm).hexdigest())
    primary_trace.update(pcm_samples=len(pcm)//2,pcm_sha256=primary['pcm_sha256'],start_sample=start_sample,end_sample=start_sample+len(pcm)//2,padding='processor padded feature frames; original PCM bounds separately recorded')
    primary_done=time.perf_counter()
    decode_ids=lambda ids:runtime.processor.tokenizer.decode(ids,skip_special_tokens=True)
    control=schedule(pcm,start_sample,primary,primary_trace,
        lambda data,start,mode:decode_fallback(runtime,data,start,mode,context),decode_ids,context)
    return dict(primary=primary,primary_trace=primary_trace,control=control,
        timings=dict(primary_seconds=primary_done-started,control_attempt_seconds=time.perf_counter()-primary_done))
