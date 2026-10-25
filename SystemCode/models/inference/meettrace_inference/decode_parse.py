"""Strict native token evidence parsing."""
import math
from meettrace_data.io import DataError
from meettrace_asr.native import POLICY as NATIVE_POLICY

def token_ids(value,vocab,dimensions):
    shape=tuple(value.shape)
    if len(shape)!=dimensions or (dimensions==2 and shape[0]!=1):raise DataError('unknown generation token shape')
    ids=value.tolist()
    values=ids[0] if dimensions==2 else ids
    if any(type(i) is not int or not 0<=i<vocab for i in values):raise DataError('invalid token IDs')
    return ids


def parse_native(output,processor,model,samples):
    aggregate=token_ids(output['sequences'],model.config.vocab_size,2)[0]
    if len(output['segments'])!=1:raise DataError('unknown native segment batch')
    calls,seen,segments=[],{},[];segment_tokens=[];call_indices=[]
    for segment in output['segments'][0]:
        raw=segment['result']
        if id(raw) not in seen:
            seen[id(raw)]=len(calls);ids=token_ids(raw['sequences'],model.config.vocab_size,1)
            ended=bool(ids and ids[-1]==model.generation_config.eos_token_id)
            calls.append({'raw_token_ids':ids,'token_sequence_length':len(ids),'ended_with_eos':ended,'possible_token_cap':not ended})
        segment_tokens.append(token_ids(segment['tokens'],model.config.vocab_size,1));call_indices.append(seen[id(raw)])
        start,end=float(segment['start']),float(segment['end'])
        if not math.isfinite(start) or not math.isfinite(end):raise DataError('nonfinite native segment')
        segments.append({'start_sec_relative_to_chunk':start,'end_sec_relative_to_chunk':end,
                         'outside_input':start<0 or end>samples/16000,
                         'text':processor.tokenizer.decode(segment['tokens'],skip_special_tokens=True)})
    evidence={'policy':NATIVE_POLICY['name'],'raw_generation_calls':calls,'segments':segments,
              'ended_with_eos':all(c['ended_with_eos'] for c in calls) if calls else None,
              'possible_token_cap':any(c['possible_token_cap'] for c in calls)}
    return processor.batch_decode(output['sequences'],skip_special_tokens=True)[0].strip(),evidence,{'aggregate_token_ids':aggregate,'segment_token_ids':segment_tokens,'segment_raw_call_indices':call_indices}


def parse_off(output,processor,model):
    ids=token_ids(output.sequences,model.config.vocab_size,2)[0]
    ended=bool(ids and ids[-1]==model.generation_config.eos_token_id)
    call={'raw_token_ids':ids,'token_sequence_length':len(ids),'ended_with_eos':ended,'possible_token_cap':not ended}
    return processor.batch_decode(output.sequences,skip_special_tokens=True)[0].strip(),{
        'policy':'shortform-no-timestamp-beam1-v2','raw_generation_calls':[call],'segments':[],
        'segments_available':False,'ended_with_eos':ended,'possible_token_cap':not ended},{'aggregate_token_ids':ids,'segment_token_ids':[],'segment_raw_call_indices':[]}
