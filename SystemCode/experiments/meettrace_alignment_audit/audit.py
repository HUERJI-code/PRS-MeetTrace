"""Offline failure audit. Validate published predictions before reading dev references."""
from collections import Counter
import html
import json
import wave
import numpy as np
from meettrace_asr.config import canonical_hash,dataset_path
from meettrace_asr.scoring import aggregate,score,reference_text
from meettrace_alignment.config import model_path,LOCK
from meettrace_alignment.dev import bind_native,read
from meettrace_alignment.window_experiment import bind_baseline,source_groups
from meettrace_alignment.window_diagnostics import load_predictions
from meettrace_data.index import SharedDataset
from meettrace_data.io import DataError,digest,write_json
from meettrace_data.manifest import REPOSITORY
from .protocol import ROOT,PROTOCOL
from .evidence import reference_events,opcode_labels,greedy_words,detailed_path,word_evidence,select_samples,summarize
from .oracle import window_events,paired_oracle,oracle_summary


def load_inputs(run,context):
    binding=read(ROOT/'binding.json')
    report=REPOSITORY/'SystemCode/experiments/ctc-source-window-comparison.summary.json'
    if digest(report)!=binding['comparison_report_file_sha256'] or digest(run/'prediction-summary.json')!=binding['prediction_summary_file_sha256']:
        raise DataError('frozen comparison report/run identity differs')
    diagnostic=dataset_path('Dataset/runs/alignment/native-source-window-ab-v1-diagnostic/diagnostic-summary.json')
    if digest(diagnostic)!=binding['diagnostic_summary_file_sha256']:raise DataError('frozen comparison diagnostic differs')
    bound,native=bind_native(context);baseline,old=bind_baseline(context)
    prediction,outputs=load_predictions(run,bound,baseline,native,old,context)
    if prediction['experiment_identity_sha256']!=binding['comparison_identity'] or prediction['source_sha256']!=binding['comparison_source_sha256']:
        raise DataError('comparison execution source differs')
    vocab=load_vocab()
    return bound,native,baseline,prediction,vocab


def load_vocab():
    path=model_path()/'vocab.json';expected=LOCK['files']['vocab.json']
    if path.stat().st_size!=expected['bytes'] or digest(path)!=expected['sha256']:
        raise DataError('cached alignment vocabulary identity differs')
    return read(path)


def clip(path,recording,start,end):
    if not 0<=start<end<=recording.normalized_samples:raise DataError('invalid review PCM interval')
    if path.exists():return
    with wave.open(str(recording.normalized_path),'rb') as audio:
        audio.setpos(start);raw=audio.readframes(end-start)
    if len(raw)!=(end-start)*2:raise DataError('review PCM truncated')
    with wave.open(str(path),'wb') as audio:
        audio.setparams((1,2,16000,0,'NONE','not compressed'));audio.writeframes(raw)


def review_html(item,events,rows,selections,oracles,out,context):
    mid=item.recording.meeting_id;sections=[]
    groups=list(source_groups(item))
    for selected in selections:
        context.check();row=selected['row'];index=row['source_index'];start,end,words=groups[index]
        filename=mid+f'.source-{index:03d}.wav';clip(out/filename,item.recording,start,end)
        audio=f'<p>Original source [{start/16000:.3f},{end/16000:.3f}) <audio controls src="{filename}"></audio></p>'
        intervals=[]
        if row['candidate_start_sec'] is not None:
            intervals.append(('Raw forced candidate',row['candidate_start_sec'],row['candidate_end_sec']))
        intervals.extend(('Local matched automatic reference',p['start_sec'],p['end_sec']) for p in row['local_matched_reference_pairs'])
        intervals.extend(('Global matched automatic reference',p['start_sec'],p['end_sec']) for p in row['matched_reference_pairs'])
        seen=set()
        for title,a,b in intervals:
            lo=max(0,int(a*16000)-32000);hi=min(item.recording.normalized_samples,int(b*16000)+32000)
            if (lo,hi) in seen:continue
            seen.add((lo,hi));name=mid+f'.context-{lo}-{hi}.wav';clip(out/name,item.recording,lo,hi)
            audio+=f'<p>{html.escape(title)} context [{lo/16000:.3f},{hi/16000:.3f}) <audio controls src="{name}"></audio></p>'
        refs=window_events(events,start/16000,end/16000)
        sections.append('<section><h2>'+html.escape(mid+' '+row['word_id']+' '+row['text'])+'</h2><p>Selected strata: '+html.escape(', '.join(selected['selection_strata']))+'</p>'+audio+
            '<p>Native ASR source: '+html.escape(' '.join(w.text for w in words))+'</p><p>Automatic reference: '+html.escape(' '.join(e['text'] for e in refs))+'</p><pre>'+html.escape(json.dumps(row,ensure_ascii=False,indent=2))+'</pre></section>')
    for oracle in oracles:
        index=oracle['source_index'];start,end,_=groups[index];name=mid+f'.source-{index:03d}.wav'
        clip(out/name,item.recording,start,end)
        sections.append(f'<section><h2>Reference-assisted oracle {mid} source {index}</h2><audio controls src="{name}"></audio><pre>'+html.escape(json.dumps(oracle,ensure_ascii=False,indent=2))+'</pre></section>')
    page='<!doctype html><meta charset="utf-8"><title>CTC failure evidence</title><style>body{font:16px sans-serif;margin:24px}section{border-top:2px solid #888;padding:20px 0}pre{white-space:pre-wrap}audio{width:500px;max-width:100%}</style><h1>Fixed stratified failure audit</h1><p>No subjective listening performed. Raw forced paths are not confirmed words. Reference times are automatic, lexical edit paths can mismatch repeats, and overlapping speech may not admit a single monotone CTC target. Greedy uses the same acoustic model. Gate ablations and reference-target oracles are diagnostic only.</p>'+''.join(sections)
    (out/(mid+'.html')).write_text(page,encoding='utf8',newline='\n')


def audit(run,out,context):
    bound,native,baseline,prediction,vocab=load_inputs(run,context)
    data=SharedDataset(REPOSITORY/'Dataset')
    allrows=[];allsamples=[];alloracle=[];meetings=[];greedy_scores=[];input_hashes={}
    for item,metadata in zip(bound,native['meetings'],strict=True):
        context.check();mid=item.recording.meeting_id
        print(json.dumps({'meeting':mid,'phase':'cached-global-path'}),flush=True)
        with np.load(run/(mid+'.global-emissions.npz'),allow_pickle=False) as cache:
            p=cache['log_probs'];centers=cache['centers']
        previous=baseline[mid]['diagnostics'];words=item.recognition.words
        chars=detailed_path(words,p,centers,vocab,previous['words'],previous['ctc'],context)
        greedy,_=greedy_words(p,centers,vocab)
        write_json(out/(mid+'.greedy.json'),greedy)
        # All publication, binding, cache hashes and exact original path checks precede reference body access.
        reference=data.reference(mid)
        if canonical_hash(reference)!=metadata['reference_canonical_sha256_expected_metadata_only']:
            raise DataError('diagnostic reference identity differs')
        events=reference_events(reference);labels,pairs=opcode_labels(events,words)
        local_labels=[];local_pairs=[];source=[];cursor=0
        for index,(start,end,group) in enumerate(source_groups(item)):
            group_events=window_events(events,start/16000,end/16000)
            tags,paired=opcode_labels(group_events,group)
            local_labels.extend(tags);local_pairs.extend({**v,'word_index':v['word_index']+cursor} for v in paired)
            source.extend([index]*len(group));cursor+=len(group)
        arms=[read(run/(mid+'.'+arm+'.diagnostics.json')) for arm in ('A','B')]
        rows=[]
        for i,word in enumerate(words):
            context.check()
            rows.append(word_evidence(i,word,previous['words'][i],chars[i],labels[i],local_labels[i],pairs,local_pairs,
                greedy,[a['words'][i] for a in arms],source[i],words[max(0,i-10):i+11],events))
        samples,population=select_samples(mid,rows)
        print(json.dumps({'meeting':mid,'phase':'paired-reference-target-oracle','sample_words':len(samples)}),flush=True)
        oracles=paired_oracle(item,events,p,centers,vocab,arms[0],context)
        write_json(out/(mid+'.evidence.json'),rows);write_json(out/(mid+'.samples.json'),samples)
        write_json(out/(mid+'.oracle.json'),oracles)
        review_html(item,events,rows,samples,oracles,out,context)
        greedy_score=score(reference_text(reference),' '.join(w['text'] for w in greedy));greedy_scores.append(greedy_score)
        meetings.append({'meeting_id':mid,'population':summarize(rows),'strata_population_nonexclusive':population,
            'selected_unique_words':len(samples),'sample_distribution_not_population':summarize([s['row'] for s in samples]),
            'oracle':oracle_summary(oracles),'greedy_diagnostic_wer':greedy_score})
        allrows.extend(rows);allsamples.extend(s['row'] for s in samples);alloracle.extend(oracles)
        if digest(item.recording.normalized_path)!=item.recording.normalized_sha256:raise DataError('source audio changed during audit')
        input_hashes[mid]={'audio_sha256':item.recording.normalized_sha256,
            'global_emissions_sha256':digest(run/(mid+'.global-emissions.npz')),
            'reference_sha256':metadata['reference_file_sha256_expected_metadata_only']}
    context.check()
    # Revalidate every frozen input after all diagnostics; never publish a success on changing input.
    load_inputs(run,context)
    artifact_hashes={p.name:digest(p) for p in sorted(out.iterdir()) if p.is_file()}
    return {'experiment':PROTOCOL['name'],'protocol':PROTOCOL,'input_binding':read(ROOT/'binding.json'),
        'all_original_global_paths_exact':True,'reference_assisted_diagnostic_only':True,'public_predictions_created':False,
        'meetings':meetings,'population':summarize(allrows),'selected_unique_words':len(allsamples),
        'sample_distribution_not_population':summarize(allsamples),'oracle':oracle_summary(alloracle),
        'greedy_diagnostic_corpus_wer':aggregate(greedy_scores),'native_corpus_wer_unchanged':native['native_corpus_wer_unchanged'],
        'input_hashes':input_hashes,'artifact_sha256':artifact_hashes,
        'limitations':'Rule bins and mechanical triggers are not causal percentages. Reference-assisted strata are not representative. Automatic reference times and global/local lexical edit paths are not manual gold; repeats and overlap remain ambiguous. Greedy is the same acoustic model. No subjective listening. Joint posterior removal is stress only, not a usable policy. No default/schema/model/ASR changes.'}
