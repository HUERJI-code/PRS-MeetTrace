"""After complete publication: all cases, raw tails and automatic-reference consistency."""
from collections import Counter
import html
import json
import numpy as np
from meettrace_asr.config import canonical_hash,dataset_path
from meettrace_asr.scoring import score,aggregate,reference_text
from meettrace_alignment.dev import read
from meettrace_alignment.window_diagnostics import measure_summary
from meettrace_alignment.window_experiment import distribution
from meettrace_alignment_audit.evidence import reference_events,opcode_labels,greedy_words
from meettrace_alignment_audit.audit import clip
from meettrace_robust_alignment.diagnostics import values,groups,midpoint_changes,source_pairs
from meettrace_robust_alignment.config import LOCK,model_path
from meettrace_asr.artifacts import validate_file
from meettrace_data.index import SharedDataset
from meettrace_data.io import DataError,digest,write_json
from meettrace_data.manifest import REPOSITORY
from .binding import inputs
from .prediction import load_run,same_prediction
from .config import PROTOCOL

def review_html(item,events,cases,old,new,greedy,global_pairs,local_pairs,out,context):
    sections=[];private=[];mid=item.recording.meeting_id
    for case in [c for c in cases if c['meeting_id']==mid]:
        context.check();i=next(i for i,w in enumerate(item.recognition.words) if w.word_id==case['word_id'])
        chunk=item.chunks[case['source_index']];a=chunk['start_sample'];b=chunk['end_sample']
        row={**case,'text':item.recognition.words[i].text,'source_text':chunk['text'],
            'robust_global':old[0].words[i].model_dump(),'robust_source':new[0].words[i].model_dump(),
            'global_path':old[1]['words'][i],'source_path':new[1]['words'][i],
            'source_automatic_reference':[e for e in events if e['time']['end_sec']>a/16000 and e['time']['start_sec']<b/16000],
            'global_pairs':[p for p in global_pairs if p['word_index']==i],
            'local_pairs':[p for p in local_pairs if p['word_index']==i],
            'greedy_source_context':{arm:[g for g in words if g['end_sec']>a/16000 and g['start_sec']<b/16000] for arm,words in greedy.items()}}
        intervals=[('native-source',a,b)]
        for title,d in [('global-path',old[1]['words'][i]),('source-path',new[1]['words'][i])]:
            if d['candidate_start_sec'] is not None:
                intervals.append((title,max(0,int(d['candidate_start_sec']*16000)-32000),min(item.recording.normalized_samples,int(d['candidate_end_sec']*16000)+32000)))
        for p in row['global_pairs']+row['local_pairs']:
            intervals.append(('automatic-reference',max(0,int(p['start_sec']*16000)-32000),min(item.recording.normalized_samples,int(p['end_sec']*16000)+32000)))
        audios=[];seen=set()
        for title,start,end in intervals:
            if (start,end) in seen:continue
            seen.add((start,end));name=mid+f'.pcm-{start}-{end}.wav';clip(out/name,item.recording,start,end)
            audios.append(f'<p>{title} [{start/16000:.6f},{end/16000:.6f}) <audio controls src="{name}"></audio></p>')
        private.append(row);sections.append('<section><h2>'+html.escape(mid+' '+case['word_id'])+'</h2>'+''.join(audios)+'<pre>'+html.escape(json.dumps(row,ensure_ascii=False,indent=2))+'</pre></section>')
    page='<!doctype html><meta charset="utf-8"><title>All fixed source-aware cases</title><style>body{font:16px sans-serif;margin:24px}pre{white-space:pre-wrap}section{border-top:2px solid #888}audio{max-width:100%}</style><h1>All 125 fixed cases</h1><p>No subjective listening. Original 107 selection was reference-assisted; all 19 disjoint cases added without selection by improvement. Automatic references and same-model greedy are not human truth. Containment is constructed, not accuracy. Failed and lost cases are retained.</p>'+''.join(sections)
    (out/(mid+'.html')).write_text(page,encoding='utf8',newline='\n');write_json(out/(mid+'.cases.private.json'),private)

def diagnose(fixed_path,run,out,context):
    bound,binding,source,cases,original,outliers,controls,baseline=inputs(context)
    fs,fo,_=load_run(fixed_path,'fixed',bound,source,cases,baseline,controls,binding,context)
    full,windows,outputs=load_run(run,'full',bound,source,cases,baseline,controls,binding,context,digest(fixed_path/'fixed-summary.json'))
    if any(not same_prediction(windows[k],v) for k,v in fo.items()):raise DataError('full/fixed predictions differ')
    before={'fixed':digest(fixed_path/'fixed-summary.json'),'full':digest(run/'full-summary.json')}
    validate_file(model_path()/'vocab.json',LOCK['files']['vocab.json']);vocab=read(model_path()/'vocab.json')
    # Publication and immutable historical bindings are completely checked before reference access.
    data=SharedDataset(REPOSITORY/'Dataset');pooled={};meetings=[];case_rows=[];tails=[];scores=[];native_scores=[]
    outlier_ids={(c['meeting_id'],c['word_id']) for c in outliers};original_ids={(c['meeting_id'],c['word_id']) for c in original}
    previous=read(dataset_path('Dataset/runs/alignment/robust-libri-diagnostic-v1/diagnostic-summary.json'))
    for item in bound:
        context.check();mid=item.recording.meeting_id;reference=data.reference(mid)
        expected=next(m for m in binding['native_binding']['meetings'] if m['meeting_id']==mid)['reference_canonical_sha256_expected_metadata_only']
        if canonical_hash(reference)!=expected:raise DataError('diagnostic reference identity differs')
        events=reference_events(reference);global_labels,gp=opcode_labels(events,item.recognition.words);local_labels,lp=source_pairs(item,events)
        old,new=baseline[mid],outputs[mid];sets=groups(old[0],new[0]);stats={};greedy_source=[]
        for scope,pairs in [('global',gp),('native_local',lp)]:
            stats[scope]={}
            for group,indices in sets.items():
                stats[scope][group]={}
                for arm,(timeline,diag) in [('global',old),('source',new)]:
                    for mode in ('raw','candidate'):
                        key=arm+'_'+mode;rows=values(pairs,timeline,diag['words'],mode,indices)
                        stats[scope][group][key]=measure_summary(rows)
                        pooled.setdefault((scope,group,key),[]).extend({**r,'word_index':(mid,r['word_index'])} for r in rows)
                        # Keep every tail, including common/lost/raw baseline failures, not only improvements.
                        tails.extend({'meeting_id':mid,'scope':scope,'group':group,'arm':arm,'mode':mode,
                            'word_id':item.recognition.words[r['word_index']].word_id,'reference_pair':pairs[r['pair_index']],
                            'difference_seconds':r['difference'],'overlap':r['overlap']} for r in rows if r['difference']>1)
        for index,chunk in enumerate(item.chunks):
            with np.load(run/(mid+f'.source-{index:03d}.emissions.npz'),allow_pickle=False) as cache:
                decoded,_=greedy_words(cache['log_probs'],cache['centers']+chunk['start_sample'],vocab)
            greedy_source.extend(decoded)
        path=dataset_path('Dataset/runs/alignment/robust-libri-diagnostic-v1')/(mid+'.robust.greedy.json')
        if digest(path)!=previous['artifact_sha256'][path.name]:raise DataError('global greedy publication changed')
        greedy_global=read(path);write_json(out/(mid+'.source.greedy.json'),greedy_source)
        scores.append(score(reference_text(reference),' '.join(g['text'] for g in greedy_source)))
        native_scores.append(score(reference_text(reference),' '.join(w.text for w in item.recognition.words)))
        for case in [c for c in cases if c['meeting_id']==mid]:
            i=next(i for i,w in enumerate(item.recognition.words) if w.word_id==case['word_id']);key=(mid,case['word_id'])
            case_rows.append({**case,'in_original_107':key in original_ids,'in_disjoint_19':key in outlier_ids,
                'global':old[0].words[i].model_dump(exclude={'text'}),'source':new[0].words[i].model_dump(exclude={'text'}),
                'global_raw_start_sec':old[1]['words'][i]['candidate_start_sec'],'global_raw_end_sec':old[1]['words'][i]['candidate_end_sec'],
                'source_raw_start_sec':new[1]['words'][i]['candidate_start_sec'],'source_raw_end_sec':new[1]['words'][i]['candidate_end_sec'],
                'source_failure_reasons':new[1]['words'][i]['reasons'],'global_edit_labels':global_labels[i],'local_edit_labels':local_labels[i]})
        newly=sets['new'];lost=sets['lost']
        def evidence(indices):return {'words':len(indices),'global_nonequal':sum(global_labels[i]!=['equal'] for i in indices),
            'local_nonequal':sum(local_labels[i]!=['equal'] for i in indices),
            'both_nonequal':sum(global_labels[i]!=['equal'] and local_labels[i]!=['equal'] for i in indices),
            'raw_global_source_midpoint_change':midpoint_changes(old[1]['words'],new[1]['words'],indices)}
        meetings.append({'meeting_id':mid,'reference_time_consistency':stats,'new_candidate_evidence':evidence(newly),
            'lost_candidate_evidence':evidence(lost),'source_disjoint':new[1]['native_source_window_review']})
        review_html(item,events,cases,old,new,{'global':greedy_global,'source':greedy_source},gp,lp,out,context)
    native=aggregate(native_scores)
    if native!=binding['native_binding']['native_corpus_wer_unchanged']:raise DataError('native text score changed')
    write_json(out/'all-reference-tails.private.json',tails)
    load_run(fixed_path,'fixed',bound,source,cases,baseline,controls,binding,context)
    load_run(run,'full',bound,source,cases,baseline,controls,binding,context,before['fixed'])
    if before!={'fixed':digest(fixed_path/'fixed-summary.json'),'full':digest(run/'full-summary.json')}:raise DataError('publication changed during diagnosis')
    def states(rows):return dict(Counter(r['global']['alignment_status']+'->'+r['source']['alignment_status'] for r in rows))
    return {'normal_predictions_created':False,'reference_body_accessed':True,'prediction_summary_sha256':before,
        'meetings':meetings,'all_125_case_changes':case_rows,'all_19_case_changes':[r for r in case_rows if r['in_disjoint_19']],
        'state_changes_19':states([r for r in case_rows if r['in_disjoint_19']]),'state_changes_107':states([r for r in case_rows if r['in_original_107']]),
        'pooled_reference_time_consistency':{'/'.join(k):measure_summary(v) for k,v in pooled.items()},
        'source_greedy_diagnostic_corpus_wer':aggregate(scores),'global_greedy_diagnostic_corpus_wer':previous['greedy_diagnostic_corpus_wer']['robust'],
        'native_corpus_wer_unchanged':native,'artifact_sha256':{p.name:digest(p) for p in sorted(out.iterdir()) if p.is_file()},
        'limitations':PROTOCOL['limitations']+' Local/global equal tokens may match a repeated instance incorrectly. Raw times include rejected paths. Subsets are selected, not whole-system time accuracy. Source greedy is the same acoustic model and a changed cropping protocol.'}
