"""Reference-free v5 output guard and finite complete-coverage repair tree."""
import hashlib
import re
from .decode_words import periodic,words,analyze

POLICY=dict(schema='phrase-control-v5-draft1',word_policy='unchanged-v4',character_periods=[1,2,3,4],
 character_minimum='max(40,20*period) within each english-ascii-v1 word',
 raw_only='retain primary verbatim only with clean aggregate and every emitted segment, actual last call EOS and strict native feature seek completion',
 prefix=['native-beam5','off-beam1','split15-off-beam1'],tree_seconds=[10,5,2.5],tree_beams=[1,1,5],
 max_tree_calls=21,max_prefix_outer_calls=4,max_native_seek_calls=8,max_new_tokens=440,
 whole_candidate_nonempty='nonempty primary cannot be replaced by normalized-empty whole candidate; empty leaves retained; empty primary natural-empty is completed_empty not speech recovery',
 reference_access=False,partial_accept=False,join='literal spaces; no dedup or deletion',
 raw_warning_semantics='classification.raw_anomalies records original forever; selected_raw_unresolved/unresolved_raw describe selected output execution',
 quality_signals='diagnostic only; no probability selection',coverage_claim='feature seek completion is not proof of acoustic word coverage')


def character_periodic(text):
 for wi,w in enumerate(words(text)):
  for start in range(len(w)):
   for period in POLICY['character_periods']:
    minimum=max(40,20*period)
    if start+minimum>len(w):continue
    end=start+period
    while end<len(w) and w[end]==w[start+(end-start)%period]:end+=1
    if end-start>=minimum:return dict(word_index=wi,start_character=start,end_character=end,period=period,unit=w[start:start+period],character_count=end-start)
 return None


def pathology(text):
 return dict(word_periodic=periodic(text),character_periodic=character_periodic(text))


def bad_text(text):
 p=pathology(text)
 return p if any(p.values()) else None


def output_anomalies(primary):
 issues=[]
 for source,text in [('aggregate',primary['text'])]+[(f'segment:{i}',s['text']) for i,s in enumerate(primary['generation']['segments'])]:
  p=bad_text(text)
  if p:issues.append(dict(source=source,**p))
 return issues


def seek_complete(trace):
 calls=trace.get('calls',[]);maximum=trace.get('max_frames')
 if not trace.get('completed') or not calls or not maximum or len(maximum)!=1 or maximum[0]<=0:return False
 if trace.get('initial_seek')!=[0] or calls[0]['seek_before']!=[0]:return False
 previous=[0]
 for c in calls:
  before,after=c['seek_before'],c.get('seek_after')
  if c['status']!='returned' or before!=previous or not after or len(after)!=1 or after[0]<=before[0]:return False
  previous=after
 return trace.get('final_seek')==previous and previous[0]>=maximum[0]


def classify(primary,trace,decode_ids):
 raw=[]
 for c in trace.get('calls',[]):
  for ri,ids in enumerate(c.get('raw_token_rows',[])):
   p=pathology(decode_ids(ids));eos=bool(ids and ids[-1]==50257)
   if any(p.values()) or not eos:raw.append(dict(call_index=c['call_index'],row_index=ri,**p,no_eos=not eos))
 out=output_anomalies(primary);last=trace.get('calls',[])[-1:]
 last_eos=bool(last and last[0].get('raw_token_rows') and all(ids and ids[-1]==50257 for ids in last[0]['raw_token_rows']))
 last_clean=bool(last and last[0].get('raw_token_rows') and all(not bad_text(decode_ids(ids)) for ids in last[0]['raw_token_rows']))
 complete=seek_complete(trace)
 segments=primary['generation']['segments'];mapping=trace.get('emitted_raw_call_indices',[])
 lexical_primary=bool(words(primary['text']));lexical_last=False
 if last and len(mapping)==len(segments):
  for segment,link in zip(segments,mapping):
   ri=link['row_index'];skips=last[0].get('should_skip') or []
   if link['call_index']==last[0]['call_index'] and 0<=ri<len(skips) and not skips[ri] and words(segment['text']):lexical_last=True
 recovered=bool(raw and not out and last_eos and last_clean and complete and lexical_primary and segments and lexical_last)
 return dict(trace_available=bool(trace.get('calls')),trace_completed=bool(trace.get('completed')),raw_anomalies=raw,output_anomalies=out,native_seek_complete=complete,last_executed_call_natural_eos=last_eos,last_executed_call_anomaly_free=last_clean,primary_lexical_nonempty=lexical_primary,emitted_segments_nonempty=bool(segments),last_call_emitted_lexical_non_skipped=lexical_last,output_recovered=recovered)


def acceptable(attempt,decode_ids):
 if attempt.get('artificial_abort'):return False
 g=attempt['generation']
 if analyze(g,decode_ids,require_calls=True) or output_anomalies(attempt):return False
 trace=attempt.get('execution_trace',{})
 if not trace.get('completed') or not trace.get('calls'):return False
 if attempt.get('segments_available') and not seek_complete(trace):return False
 if classify(attempt,trace,decode_ids)['raw_anomalies']:return False
 return all(not character_periodic(decode_ids(c['raw_token_ids'])) for c in g['raw_generation_calls'])


def whole_candidate_safety(primary_text,candidate_text):
 joined_pathology=bad_text(candidate_text)
 empty_replacement_rejected=bool(words(primary_text) and not words(candidate_text))
 return dict(acceptable=not joined_pathology and not empty_replacement_rejected,
  joined_pathology=joined_pathology,empty_replacement_rejected=empty_replacement_rejected,
  completed_empty=not words(primary_text) and not words(candidate_text))


def schedule(pcm,start,primary,trace,run,decode_ids,context):
 context.check();state=classify(primary,trace,decode_ids)
 result=dict(classification=state,trigger=bool(state['raw_anomalies'] or state['output_anomalies']),attempts=[],tree_nodes=[],leaf_ids=[],selected='primary',text=primary['text'],selected_completed_empty=False,unresolved_raw=bool(state['raw_anomalies']),selected_raw_unresolved=bool(state['raw_anomalies']),unverified_termination=bool(state['raw_anomalies'] and not state['output_recovered']),unresolved_output=bool(state['output_anomalies'] or (state['raw_anomalies'] and not state['output_recovered'])))
 if not result['trigger']:
  result['selection_reason']='untriggered primary verbatim';return result
 if state['output_recovered']:
  result['selection_reason']='output recovered; raw anomaly retained';return result
 n=len(pcm)//2
 if not 0<n<=480000 or len(pcm)%2:raise ValueError('invalid PCM')
 def perform(a,b,mode):
  context.check();data=pcm[2*a:2*b];p=run(data,start+a,mode)
  p.update(start_sample=start+a,end_sample=start+b,pcm_sha256=hashlib.sha256(data).hexdigest())
  p['acceptable']=acceptable(p,decode_ids);return p
 for mode in POLICY['prefix']:
  bounds=[(0,n)] if mode!='split15-off-beam1' else [(a,min(a+240000,n)) for a in range(0,n,240000)]
  parts=[perform(a,b,'off-beam1' if mode=='split15-off-beam1' else mode) for a,b in bounds]
  joined=' '.join(p['text'] for p in parts if p['text'])
  safety=whole_candidate_safety(primary['text'],joined)
  result['attempts'].append(dict(mode=mode,parts=parts,joined_pathology=safety['joined_pathology'],whole_candidate_safety=safety))
  if all(p['acceptable'] for p in parts) and safety['acceptable']:
   result.update(selected=mode,text=joined,selected_completed_empty=safety['completed_empty'],unresolved_raw=False,selected_raw_unresolved=False,unverified_termination=False,unresolved_output=False,selection_reason='first complete acceptable prefix fallback');return result
 leaves=[]
 def visit(a,b,depth,parent):
  node_id=len(result['tree_nodes'])
  if node_id>=POLICY['max_tree_calls']:raise ValueError('tree call budget exceeded')
  mode='off-beam5' if depth==2 else 'off-beam1';p=perform(a,b,mode)
  node=dict(id=node_id,parent=parent,start_sample=start+a,end_sample=start+b,depth=depth,mode=mode,attempt=p,children=[])
  result['tree_nodes'].append(node)
  if p['acceptable']:leaves.append(node_id);return
  if depth==2 or b-a<=1:leaves.append(node_id);return
  mid=(a+b)//2
  for lo,hi in [(a,mid),(mid,b)]:
   child=len(result['tree_nodes']);node['children'].append(child);visit(lo,hi,depth+1,node_id)
 for a in range(0,n,160000):visit(a,min(a+160000,n),0,None)
 result['leaf_ids']=leaves
 joined=' '.join(result['tree_nodes'][i]['attempt']['text'] for i in leaves if result['tree_nodes'][i]['attempt']['text'])
 safety=whole_candidate_safety(primary['text'],joined)
 result['tree_joined_pathology']=safety['joined_pathology']
 result['tree_whole_candidate_safety']=safety
 if all(result['tree_nodes'][i]['attempt']['acceptable'] for i in leaves) and safety['acceptable']:
  result.update(selected='coverage-tree',text=joined,selected_completed_empty=safety['completed_empty'],unresolved_raw=False,selected_raw_unresolved=False,unverified_termination=False,unresolved_output=False,selection_reason='all first acceptable leaves naturally ended and cover full PCM')
 else:result['selection_reason']='all finite complete candidates failed; primary verbatim'
 return result
