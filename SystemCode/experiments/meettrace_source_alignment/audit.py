"""Bounded read-only reproduction of all nineteen published source-disjoint cases."""
import json,hashlib,html
from collections import Counter
from meettrace_data.io import DataError,digest
from meettrace_asr.config import canonical_hash,dataset_path
from meettrace_alignment.dev import read
from meettrace_robust_alignment.binding import inputs
from meettrace_alignment_audit.evidence import reference_events,opcode_labels
from meettrace_alignment_audit.oracle import window_events
from meettrace_alignment_audit.audit import clip
from meettrace_alignment.ctc import normalize_word
from meettrace_asr.scoring import normalize
from meettrace_data.index import SharedDataset
from meettrace_data.manifest import REPOSITORY
from meettrace_backend.pipeline.contracts import Context

def repeat(tokens):
 best={'period_words':0,'repeats':0,'covered_words':0,'start_word_offset':None}
 for p in range(2,min(20,len(tokens)//2)+1):
  for start in range(len(tokens)-2*p+1):
   n=1
   while start+(n+1)*p<=len(tokens) and tokens[start:start+p]==tokens[start+n*p:start+(n+1)*p]:n+=1
   if n>=3 and n*p>best['covered_words']:best={'period_words':p,'repeats':n,'covered_words':n*p,'start_word_offset':start}
 return best
def audit(bound,baseline,cases,out,context):
 _,native,base,bb,source,oldcases=inputs(context)
 run=dataset_path('Dataset/runs/alignment/robust-libri-full-dev-v1');fixed=dataset_path('Dataset/runs/alignment/robust-libri-fixed-v1');dr=dataset_path('Dataset/runs/alignment/robust-libri-diagnostic-v1')
 rs=read(run/'full-summary.json');fs=read(fixed/'fixed-summary.json');ds=read(dr/'diagnostic-summary.json')
 allrows=[];safe=[];data=SharedDataset(REPOSITORY/'Dataset')
 for item in bound:
  context.check()
  mid=item.recording.meeting_id;words=item.recognition.words;src=[j for j,ch in enumerate(item.chunks) for _ in ch['text'].split()]
  diag=json.loads((run/(mid+'.diagnostics.json')).read_text());expected=next(m for m in rs['meetings'] if m['meeting_id']==mid)
  from meettrace_asr.config import canonical_hash
  
  if canonical_hash(diag)!=expected['diagnostics_sha256']:raise DataError('old diagnostics changed')
  gp=dr/(mid+'.robust.greedy.json');
  if hashlib.sha256(gp.read_bytes()).hexdigest()!=ds['artifact_sha256'][gp.name]:raise DataError('old greedy changed')
  greedy=json.loads(gp.read_text())
  ref=data.reference(mid)
  expected_reference=next(m for m in native['meetings'] if m['meeting_id']==mid)['reference_canonical_sha256_expected_metadata_only']
  if canonical_hash(ref)!=expected_reference:raise DataError('diagnostic reference changed')
  events=reference_events(ref);labels,pairs=opcode_labels(events,words)
  offsets=[sum(len(ch['text'].split()) for ch in item.chunks[:j]) for j in range(len(item.chunks))]
  def disjoint(i):
   d=diag['words'][i];ch=item.chunks[src[i]];a,b=d['candidate_start_sec'],d['candidate_end_sec']
   return a is not None and (b<=ch['start_sample']/16000 or a>=ch['end_sample']/16000)
  for case in [x for x in cases if x['meeting_id']==mid]:
   i=next(i for i,w in enumerate(words) if w.word_id==case['word_id']);j=case['source_index'];ch=item.chunks[j];start,end=ch['start_sample']/16000,ch['end_sample']/16000
   d=diag['words'][i];a,b=d['candidate_start_sec'],d['candidate_end_sec'];gap=max(start-b,a-end,0.);target=normalize_word(words[i].text)
   off=offsets[j];count=len(ch['text'].split());local_events=window_events(events,start,end);ll,lp=opcode_labels(local_events,words[off:off+count]);matched=[x for x in pairs if x['word_index']==i];localmatched=[x for x in lp if x['word_index']==i-off]
   gsource=[g for g in greedy if g['end_sec']>start and g['start_sec']<end];gplace=[g for g in greedy if g['end_sec']>=a-.25 and g['start_sec']<=b+.25]
   rgsource=[e for e in events if e['time']['end_sec']>start and e['time']['start_sec']<end];rgplace=[e for e in events if e['time']['end_sec']>a-3 and e['time']['start_sec']<b+3]
   lo=hi=i
   while lo>0 and disjoint(lo-1):lo-=1
   while hi+1<len(words) and disjoint(hi+1):hi+=1
   chain=[{'index':k,'word_id':words[k].word_id,'text':words[k].text,'source_index':src[k],'robust_global':diag['words'][k],'base_global':base[mid]['diagnostics']['words'][k]} for k in range(lo,hi+1)]
   rep=repeat([normalize_word(w.text) or w.text for w in words[off:off+count]])
   source_prediction=None;name=mid+f'.source-{j:03d}';expected_f=next((w for w in fs['windows'] if w['meeting_id']==mid and w['source_index']==j),None)
   if expected_f:
    sd=json.loads((fixed/(name+'.diagnostics.json')).read_text());
    if canonical_hash(sd)!=expected_f['diagnostics_sha256']:raise DataError('old fixed changed')
    source_prediction=sd['words'][i-off]
   severity='<=0.1s' if gap<=.1 else '(0.1,1]s' if gap<=1 else '(1,5]s' if gap<=5 else '(5,30]s' if gap<=30 else '>30s'
   row={**case,'word_index':i,'text':words[i].text,'source_start_sec':start,'source_end_sec':end,'candidate_start_sec':a,'candidate_end_sec':b,'disjoint_distance_seconds':gap,'severity_diagnostic_only':severity,'global_edit_labels':labels[i],'local_edit_labels':ll[i-off],'global_pairs':matched,'local_pairs':localmatched,'source_asr_text':ch['text'],'source_max_contiguous_repeat':rep,'source_target_occurrences':sum(normalize_word(w.text)==target for w in words[off:off+count]),'greedy_source_context':gsource,'greedy_placement_context':gplace,'reference_source_context':rgsource,'reference_placement_context':rgplace,'native_neighbor_windows':[{**item.chunks[k],'index':k} for k in range(max(0,j-1),min(len(item.chunks),j+2))],'disjoint_raw_target_chain':chain,'source_all_raw_paths':[{'word_id':words[k].word_id,'text':words[k].text,'robust_global':diag['words'][k],'base_global':base[mid]['diagnostics']['words'][k]} for k in range(off,off+count)],'previous_robust_source_prediction':source_prediction}
   chain_start=min(z['robust_global']['candidate_start_sec'] for z in row['source_all_raw_paths'] if z['robust_global']['candidate_start_sec'] is not None);chain_end=max(z['robust_global']['candidate_end_sec'] for z in row['source_all_raw_paths'] if z['robust_global']['candidate_end_sec'] is not None)
   row['reference_entire_source_target_chain_context']=[e for e in events if e['time']['end_sec']>chain_start-2 and e['time']['start_sec']<chain_end+2]
   row['greedy_entire_source_target_chain_context']=[g for g in greedy if g['end_sec']>chain_start-2 and g['start_sec']<chain_end+2]
   allrows.append(row)
   safe_row={k:row[k] for k in ('meeting_id','word_id','source_index','source_start_sec','source_end_sec','candidate_start_sec','candidate_end_sec','disjoint_distance_seconds','severity_diagnostic_only','global_edit_labels','local_edit_labels','source_max_contiguous_repeat','source_target_occurrences')}
   safe_row.update(greedy_source_exact=any(g['text']==target for g in gsource),greedy_placement_exact=any(g['text']==target for g in gplace),greedy_placement_substring_only=not any(g['text']==target for g in gplace) and any(target and target in g['text'] for g in gplace),raw_chain_first=words[lo].word_id,raw_chain_last=words[hi].word_id,raw_chain_words=hi-lo+1,raw_chain_aligned=sum(not x['robust_global']['reasons'] for x in chain),source_prediction_known=source_prediction is not None,source_prediction_passed=not source_prediction['reasons'] if source_prediction is not None else None)
   safe.append(safe_row)
   audios=[]
   for title,left,right in [('entire-source-target-chain',max(0,int(chain_start*16000)-32000),min(item.recording.normalized_samples,int(chain_end*16000)+32000)),('native-source',ch['start_sample'],ch['end_sample']),('placement-context',max(0,int(a*16000)-80000),min(item.recording.normalized_samples,int(b*16000)+80000))]:
    filename=mid+f'.{case["word_id"]}.{title}.wav';clip(out/filename,item.recording,left,right);audios.append(f'<p>{title} [{left/16000:.6f},{right/16000:.6f}) <audio controls src="{filename}"></audio></p>')
   page='<!doctype html><meta charset="utf-8"><title>Source-disjoint evidence</title><h1>'+html.escape(mid+' '+case['word_id'])+'</h1><p>Read-only published evidence; no subjective listening. Automatic references/greedy are not manual truth. Includes every source target and contiguous disjoint raw target chain, including failed words.</p>'+''.join(audios)+'<pre style="white-space:pre-wrap">'+html.escape(json.dumps(row,ensure_ascii=False,indent=2))+'</pre>'
   (out/(mid+'.'+case['word_id']+'.html')).write_text(page,encoding='utf8')
 (out/'all19.private-evidence.json').write_text(json.dumps(allrows,ensure_ascii=False,indent=2)+'\n',encoding='utf8')
 (out/'all19.safe-summary.json').write_text(json.dumps({'case_count':len(safe),'severity_counts':dict(Counter(r['severity_diagnostic_only'] for r in safe)),'cases':safe},ensure_ascii=False,indent=2)+'\n',encoding='utf8')
 return {'normal_predictions_created':False,'reference_body_accessed':True,'safe_evidence':read(out/'all19.safe-summary.json'),'artifact_sha256':{p.name:digest(p) for p in sorted(out.iterdir()) if p.is_file()}}
