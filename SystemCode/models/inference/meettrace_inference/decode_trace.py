"""Observation-only native execution trace; no tensor escapes context lifetime."""
import copy
import inspect
import functools
from contextlib import contextmanager


@contextmanager
def observe(runtime):
 model=runtime.model
 names=['generate_with_fallback','_retrieve_max_frames_and_seek','generate']
 saved={name:(name in model.__dict__,model.__dict__.get(name),getattr(model,name)) for name in names}
 original_config=model.generation_config;snapshot=copy.deepcopy(original_config.__dict__)
 trace=dict(calls=[],max_frames=None,initial_seek=None,final_seek=None,completed=False,emitted_raw_call_indices=[],input_feature_shape=None,attention_mask_sum=None)
 pending=[];raw_map={};seek_refs=[]
 signature=inspect.signature(saved['generate_with_fallback'][2])
 def finish_previous():
  if pending:
   entry,seek=pending.pop();entry['seek_after']=seek.tolist()
 @functools.wraps(saved['generate_with_fallback'][2])
 def fallback(*args,**kwargs):
  finish_previous();bound=signature.bind(*args,**kwargs).arguments;seek=bound['seek']
  entry=dict(call_index=len(trace['calls']),seek_before=seek.tolist(),seek_after=None,
    decoder_prefix_ids=bound['decoder_input_ids'].tolist(),segment_input_shape=list(bound['segment_input'].shape),status='entered',raw_token_rows=[],should_skip=None)
  trace['calls'].append(entry);pending.append((entry,seek));seek_refs.append(seek)
  value=saved['generate_with_fallback'][2](*args,**kwargs)
  entry.update(status='returned',raw_token_rows=[x['sequences'].tolist() for x in value[1]],should_skip=[bool(x) for x in value[2]])
  for ri,raw in enumerate(value[1]):raw_map[id(raw)]=(entry['call_index'],ri)
  return value
 @functools.wraps(saved['_retrieve_max_frames_and_seek'][2])
 def maximum(*args,**kwargs):
  value=saved['_retrieve_max_frames_and_seek'][2](*args,**kwargs)
  trace.update(max_frames=value[0].tolist(),initial_seek=value[1].tolist())
  return value
 @functools.wraps(saved['generate'][2])
 def generate(*args,**kwargs):
  features=args[0] if args else kwargs.get('input_features')
  if features is not None:trace['input_feature_shape']=list(features.shape)
  mask=kwargs.get('attention_mask')
  if mask is not None:trace['attention_mask_sum']=mask.sum(-1).tolist()
  output=saved['generate'][2](*args,**kwargs)
  if isinstance(output,dict) and 'segments' in output:
   for segment in output['segments'][0]:
    key=id(segment['result'])
    if key not in raw_map:raise ValueError('emitted native result has no actual execution object mapping')
    ci,ri=raw_map[key];trace['emitted_raw_call_indices'].append(dict(call_index=ci,row_index=ri))
  trace['completed']=True
  return output
 model.generate_with_fallback=fallback;model._retrieve_max_frames_and_seek=maximum;model.generate=generate
 try:yield trace
 finally:
  finish_previous()
  if seek_refs:trace['final_seek']=seek_refs[-1].tolist()
  pending.clear();seek_refs.clear();raw_map.clear()
  for name,(existed,value,original) in saved.items():
   if existed:setattr(model,name,value)
   else:delattr(model,name)
  model.generation_config=original_config
  original_config.__dict__.clear();original_config.__dict__.update(snapshot)
