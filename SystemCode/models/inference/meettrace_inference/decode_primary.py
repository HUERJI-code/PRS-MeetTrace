"""Native beam-one primary with complete token evidence."""
from .decode_parse import parse_native

def decode(runtime,waveform,context,beams=1):
 context.check();features=runtime.processor(waveform,sampling_rate=16000,return_tensors='pt',return_attention_mask=True)
 class Check(runtime.StoppingCriteria):
  def __call__(self,input_ids,scores,**kwargs):context.check();return False
 with runtime.torch.inference_mode():
  output=runtime.model.generate(features.input_features.to(runtime.config.device,dtype=runtime.dtype),attention_mask=features.attention_mask.to(runtime.config.device),language='english',task='transcribe',do_sample=False,num_beams=beams,max_new_tokens=440,return_timestamps=True,return_segments=True,condition_on_prev_tokens=False,temperature=0.0,return_dict_in_generate=True,stopping_criteria=runtime.StoppingCriteriaList([Check()]))
 runtime.synchronize();context.check()
 return parse_native(output,runtime.processor,runtime.model,len(waveform))
