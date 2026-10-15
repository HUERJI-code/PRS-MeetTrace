"""Only after all normal predictions: automatic-reference and local review diagnostics."""
from collections import Counter
import html
import json
import numpy as np
from meettrace_asr.config import canonical_hash,dataset_path
from meettrace_asr.scoring import score,aggregate,reference_text
from meettrace_alignment.dev import read
from meettrace_alignment.config import model_path as base_model_path,LOCK as BASE_LOCK
from meettrace_alignment.window_diagnostics import measure_summary
from meettrace_alignment.window_experiment import distribution
from meettrace_alignment_audit.evidence import reference_events,opcode_labels,greedy_words
from meettrace_alignment_audit.oracle import window_events
from meettrace_alignment_audit.audit import clip
from meettrace_data.index import SharedDataset
from meettrace_data.io import DataError,digest,write_json
from meettrace_data.manifest import REPOSITORY
from .binding import inputs
from .prediction import load_fixed,load_full,common_binding
from .config import LOCK,PROTOCOL,model_path
from meettrace_asr.artifacts import validate_file


def values(pairs,timeline,details,mode,indices=None):
    result=[]
    for j,p in enumerate(pairs):
        i=p['word_index'];word=timeline.words[i];detail=details[i]
        if indices is not None and i not in indices:continue
        if mode=='candidate':
            if word.alignment_status!='aligned':continue
            start,end=word.start_sec,word.end_sec
        else:start,end=detail['candidate_start_sec'],detail['candidate_end_sec']
        if start is None:continue
        result.append({'word_index':i,'pair_index':j,'difference':abs((start+end-p['start_sec']-p['end_sec'])/2),
            'overlap':min(end,p['end_sec'])>max(start,p['start_sec']),'zero_reference':p['end_sec']<=p['start_sec']})
    return result


def groups(old,new):
    common,newly,lost=set(),set(),set()
    for i,(a,b) in enumerate(zip(old.words,new.words,strict=True)):
        was,now=a.alignment_status=='aligned',b.alignment_status=='aligned'
        if was and now:common.add(i)
        elif now:newly.add(i)
        elif was:lost.add(i)
    return {'overall':None,'common':common,'new':newly,'lost':lost}


def midpoint_changes(a,b,indices):
    changes=[]
    for i in indices:
        x,y=a[i],b[i]
        if x['candidate_start_sec'] is None or y['candidate_start_sec'] is None:continue
        changes.append(abs((x['candidate_start_sec']+x['candidate_end_sec']-y['candidate_start_sec']-y['candidate_end_sec'])/2))
    return distribution(changes)


def source_pairs(item,events):
    labels=[];pairs=[];cursor=0
    for chunk in item.chunks:
        count=len(chunk['text'].split());words=item.recognition.words[cursor:cursor+count]
        tags,paired=opcode_labels(window_events(events,chunk['start_sample']/16000,chunk['end_sample']/16000),words)
        labels.extend(tags);pairs.extend({**p,'word_index':p['word_index']+cursor} for p in paired);cursor+=count
    return labels,pairs


def case_html(item,events,cases,fixed_outputs,source,base,robust,greedy,global_pairs,local_pairs,out,context):
    mid=item.recording.meeting_id;sections=[];rows=[]
    original={w.word_id:i for i,w in enumerate(item.recognition.words)}
    for case in [c for c in cases if c['meeting_id']==mid]:
        context.check();i=original[case['word_id']];index=case['source_index'];chunk=item.chunks[index]
        fixed,diag=fixed_outputs[(mid,index)];j=next(j for j,w in enumerate(fixed.words) if w.word_id==case['word_id'])
        window=source[mid]['diagnostics']['windows'][index];bdiag=source[mid]['diagnostics']['words'][window['word_offset']+j]
        refs=window_events(events,chunk['start_sample']/16000,chunk['end_sample']/16000)
        record={**case,'original_text':item.recognition.words[i].text,'base_B_source':source[mid]['timeline'].words[i].model_dump(),
            'robust_source':fixed.words[j].model_dump(),'base_v1_global':base['timeline'].words[i].model_dump(),
            'robust_global':robust[0].words[i].model_dump(),'base_source_character_diagnostics':bdiag,
            'robust_source_character_diagnostics':diag['words'][j],
            'base_global_character_diagnostics':base['diagnostics']['words'][i],
            'robust_global_character_diagnostics':robust[1]['words'][i],
            'automatic_reference_source_context':refs,
            'global_lexical_equal_reference_pairs':[p for p in global_pairs if p['word_index']==i],
            'local_lexical_equal_reference_pairs':[p for p in local_pairs if p['word_index']==i],
            'greedy_source_context':{arm:[g for g in decoded if g['end_sec']>chunk['start_sample']/16000 and g['start_sec']<chunk['end_sample']/16000] for arm,decoded in greedy.items()}}
        name=mid+f'.source-{index:03d}.wav';clip(out/name,item.recording,chunk['start_sample'],chunk['end_sample'])
        audios=f'<p>Original native source [{chunk["start_sample"]/16000:.3f},{chunk["end_sample"]/16000:.3f}) <audio controls src="{name}"></audio></p>'
        # All four raw paths, including failures, get local original PCM context.
        seen=set()
        for title,d in [('base-source',bdiag),('robust-source',diag['words'][j]),('base-global',base['diagnostics']['words'][i]),('robust-global',robust[1]['words'][i])]:
            a,b=d['candidate_start_sec'],d['candidate_end_sec']
            if a is None:continue
            lo=max(0,int(a*16000)-32000);hi=min(item.recording.normalized_samples,int(b*16000)+32000)
            if (lo,hi) in seen:continue
            seen.add((lo,hi));filename=mid+f'.context-{lo}-{hi}.wav';clip(out/filename,item.recording,lo,hi)
            audios+=f'<p>{title} raw context [{lo/16000:.3f},{hi/16000:.3f}) <audio controls src="{filename}"></audio></p>'
        for pair in record['global_lexical_equal_reference_pairs']+record['local_lexical_equal_reference_pairs']:
            lo=max(0,int(pair['start_sec']*16000)-32000);hi=min(item.recording.normalized_samples,int(pair['end_sec']*16000)+32000)
            if (lo,hi) in seen:continue
            seen.add((lo,hi));filename=mid+f'.context-{lo}-{hi}.wav';clip(out/filename,item.recording,lo,hi)
            audios+=f'<p>Matched automatic reference context [{lo/16000:.3f},{hi/16000:.3f}) <audio controls src="{filename}"></audio></p>'
        sections.append('<section><h2>'+html.escape(mid+' '+case['word_id']+' '+item.recognition.words[i].text)+'</h2>'+audios+
            '<p>Unchanged native source targets: '+html.escape(chunk['text'])+'</p><pre>'+html.escape(json.dumps(record,ensure_ascii=False,indent=2))+'</pre></section>')
        rows.append(record)
    page='<!doctype html><meta charset="utf-8"><title>Fixed Robust-Libri cases</title><style>body{font:16px sans-serif;margin:24px}pre{white-space:pre-wrap}section{border-top:2px solid #888;padding:20px}audio{width:500px;max-width:100%}</style><h1>All fixed cases: base vs Robust-Libri</h1><p>No subjective listening performed. All selected cases are retained, including bad/uncertain and lost candidates. Selection was reference-assisted in the previous audit. Source-window comparison uses frozen B; full-recording comparison uses frozen v1. Automatic reference times/edit paths are not manual gold. Different model posteriors are not calibrated to each other; coverage is not accuracy.</p>'+''.join(sections)
    (out/(mid+'.html')).write_text(page,encoding='utf8',newline='\n')
    write_json(out/(mid+'.fixed-cases-review.json'),rows)


def diagnose(fixed_path,run,out,context):
    bound,native,baseline,baseline_binding,source,cases=inputs(context);binding=common_binding(native,baseline_binding)
    fixed_summary,fixed_outputs=load_fixed(fixed_path,bound,cases,source,binding,context)
    full_summary,full_outputs=load_full(run,bound,binding,digest(fixed_path/'fixed-summary.json'),context)
    before={'fixed':digest(fixed_path/'fixed-summary.json'),'full':digest(run/'full-summary.json')}
    validate_file(model_path()/'vocab.json',LOCK['files']['vocab.json'])
    validate_file(base_model_path()/'vocab.json',BASE_LOCK['files']['vocab.json'])
    vocab=read(model_path()/'vocab.json');base_vocab=read(base_model_path()/'vocab.json')
    # No reference body access occurs until every fixed/full identity and publication has been checked.
    data=SharedDataset(REPOSITORY/'Dataset');meetings=[];pooled={};greedy_scores={'base':[],'robust':[]};native_scores=[];tails=[]
    fixed_states=Counter();full_cases=[]
    for item,expected in zip(bound,native['meetings'],strict=True):
        context.check();mid=item.recording.meeting_id;reference=data.reference(mid)
        if canonical_hash(reference)!=expected['reference_canonical_sha256_expected_metadata_only']:raise DataError('diagnostic reference identity differs')
        events=reference_events(reference);global_labels,global_pairs=opcode_labels(events,item.recognition.words)
        local_labels,local_pairs=source_pairs(item,events)
        old=baseline[mid];new=full_outputs[mid];sets=groups(old['timeline'],new[0]);stats={};greedy={}
        for scope,pairs in [('global',global_pairs),('native_local',local_pairs)]:
            stats[scope]={}
            for group,indices in sets.items():
                stats[scope][group]={}
                for model,timeline,details in [('base',old['timeline'],old['diagnostics']['words']),('robust',new[0],new[1]['words'])]:
                    for mode in ('raw','candidate'):
                        key=model+'_'+mode;raw=values(pairs,timeline,details,mode,indices)
                        stats[scope][group][key]=measure_summary(raw)
                        pooled.setdefault((scope,group,key),[]).extend({**v,'word_index':(mid,v['word_index'])} for v in raw)
                        if group=='new' and model=='robust' and mode=='candidate':
                            tails.extend({'meeting_id':mid,'scope':scope,'word_id':item.recognition.words[v['word_index']].word_id,
                                'automatic_reference_pair':pairs[v['pair_index']],'midpoint_difference':v['difference']} for v in raw if v['difference']>1)
        for model,path,own_vocab in [('base',dataset_path('Dataset/runs/alignment/native-source-window-ab-v1')/(mid+'.global-emissions.npz'),base_vocab),('robust',run/(mid+'.global-emissions.npz'),vocab)]:
            with np.load(path,allow_pickle=False) as cache:decoded,_=greedy_words(cache['log_probs'],cache['centers'],own_vocab)
            greedy[model]=decoded;greedy_scores[model].append(score(reference_text(reference),' '.join(g['text'] for g in decoded)))
            write_json(out/(mid+'.'+model+'.greedy.json'),decoded)
        newly=sets['new'];new_info={'words':len(newly),'global_nonequal':sum(global_labels[i]!=['equal'] for i in newly),
            'local_nonequal':sum(local_labels[i]!=['equal'] for i in newly),
            'global_and_local_nonequal':sum(global_labels[i]!=['equal'] and local_labels[i]!=['equal'] for i in newly),
            'raw_cross_model_midpoint_change':midpoint_changes(old['diagnostics']['words'],new[1]['words'],newly)}
        subset_changes=[]
        for case in [c for c in cases if c['meeting_id']==mid]:
            i=next(i for i,w in enumerate(item.recognition.words) if w.word_id==case['word_id'])
            fixed_t,fd=fixed_outputs[(mid,case['source_index'])];j=next(j for j,w in enumerate(fixed_t.words) if w.word_id==case['word_id'])
            a,b=fd['words'][j],new[1]['words'][i]
            if a['candidate_start_sec'] is not None and b['candidate_start_sec'] is not None:
                subset_changes.append(abs((a['candidate_start_sec']+a['candidate_end_sec']-b['candidate_start_sec']-b['candidate_end_sec'])/2))
            base_word=source[mid]['timeline'].words[i];fixed_states[base_word.alignment_status+'->'+fixed_t.words[j].alignment_status]+=1
            full_cases.append({**case,'base_v1':old['timeline'].words[i].model_dump(exclude={'text'}),'robust_full':new[0].words[i].model_dump(exclude={'text'})})
        case_html(item,events,cases,fixed_outputs,source,old,new,greedy,global_pairs,local_pairs,out,context)
        native_scores.append(score(reference_text(reference),' '.join(w.text for w in item.recognition.words)))
        meetings.append({'meeting_id':mid,'reference_time_consistency':stats,'new_candidate_evidence':new_info,
            'fixed_case_robust_source_vs_global_raw_midpoint':distribution(subset_changes)})
    native_corpus=aggregate(native_scores);greedy_corpus={m:aggregate(s) for m,s in greedy_scores.items()}
    if native_corpus!=native['native_corpus_wer_unchanged']:raise DataError('native WER changed')
    old_audit=read(REPOSITORY/'SystemCode/experiments/ctc-alignment-failure-audit.summary.json')
    if greedy_corpus['base']!=old_audit['diagnostic']['greedy_diagnostic_corpus_wer']:raise DataError('base greedy diagnostic control changed')
    write_json(out/'all-new-candidate-reference-tails.json',tails)
    load_fixed(fixed_path,bound,cases,source,binding,context);load_full(run,bound,binding,before['fixed'],context)
    if before!={'fixed':digest(fixed_path/'fixed-summary.json'),'full':digest(run/'full-summary.json')}:raise DataError('prediction summary changed during diagnosis')
    return {'normal_predictions_created':False,'meetings':meetings,'prediction_summary_sha256':before,
        'fixed_case_source_state_changes_vs_base_B':dict(fixed_states),'all_107_full_case_changes_vs_base_v1':full_cases,
        'greedy_diagnostic_corpus_wer':greedy_corpus,'native_corpus_wer_unchanged':native_corpus,
        'pooled_reference_time_consistency':{'/'.join(k):measure_summary(v) for k,v in pooled.items()},
        'new_candidate_reference_tail_counts':dict(Counter(t['scope'] for t in tails)),
        'artifact_sha256':{p.name:digest(p) for p in sorted(out.iterdir()) if p.is_file()},
        'limitations':PROTOCOL['limitations']+' Reference may contain overlap/word errors. Global/local repeats may mismatch. Raw times include failed paths. Candidate subsets are selected, not whole-system accuracy; no oracle reference targets in normal prediction.'}
