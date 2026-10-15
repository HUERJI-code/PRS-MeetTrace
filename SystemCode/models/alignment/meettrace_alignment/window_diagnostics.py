"""Post-publication comparison only. Reference times never enter inference."""
from collections import Counter
import hashlib
import html
import json
from pathlib import Path
import wave
import numpy as np
from rapidfuzz.distance import Levenshtein
from meettrace_asr.config import canonical_hash,dataset_path
from meettrace_asr.scoring import normalize,score,reference_text,aggregate
from meettrace_contracts import WordTimeline
from meettrace_data.index import SharedDataset
from meettrace_data.io import DataError,digest,write_json
from meettrace_data.manifest import REPOSITORY
from .config import MODULE,POLICY,LOCK
from .dev import bind_native,read
from .window_experiment import bind_baseline,experiment_identity,arm_version,compare_predictions,distribution


def load_predictions(run,bound,baseline,native_binding,baseline_binding,context):
    """Complete all arm/hash/word checks before caller can open references."""
    summary = read(run/'prediction-summary.json')
    if (summary.get('all_predictions_published') is not True or summary.get('reference_body_accessed') is not False
            or summary['experiment_identity_sha256'] != experiment_identity()
            or summary['native_binding'] != native_binding or summary['baseline_binding'] != baseline_binding
            or summary['v1_quality_policy'] != POLICY or summary['model_lock_sha256'] != canonical_hash(LOCK)
            or [m['meeting_id'] for m in summary['meetings']] != [i.recording.meeting_id for i in bound]):
        raise DataError('complete frozen prediction publication is required before reference access')
    outputs = {}
    for item,meeting in zip(bound,summary['meetings']):
        mid = item.recording.meeting_id
        context.check()
        if meeting['global_control_exact'] is not True:
            raise DataError('global baseline control failed')
        if digest(run/(mid+'.global-emissions.npz')) != meeting['global_emissions_file_sha256']:
            raise DataError('saved global emissions changed')
        outputs[mid] = {'v1':baseline[mid]['timeline']}
        for arm in ('A','B'):
            timeline = WordTimeline.model_validate_json((run/(mid+'.'+arm+'.words.json')).read_text(encoding='utf8'))
            diagnostic = read(run/(mid+'.'+arm+'.diagnostics.json'))
            expected = meeting['arms'][arm]
            if (canonical_hash(timeline.model_dump()) != expected['timeline_sha256']
                    or canonical_hash(diagnostic) != expected['diagnostics_sha256']
                    or timeline.alignment_version != arm_version(arm)
                    or timeline.model_version != item.recognition.model_version
                    or timeline.transcript_revision != 1 or timeline.duration_sec != item.recording.duration_sec
                    or [(w.word_id,w.text) for w in timeline.words] != [(w.word_id,w.text) for w in item.recognition.words]):
                raise DataError('published window prediction identity/hash changed')
            outputs[mid][arm] = timeline
    context.check()
    return summary,outputs


def equal_pairs(reference,recognition):
    """Frozen global lexical edit-path pairs; no use of timing in matching."""
    events = [(w['time']['start_sec'],s['agent'],index,w)
              for s in reference['speakers'] for index,w in enumerate(s['words']) if w['lexical']]
    ref = []
    for _,_,_,word in sorted(events,key=lambda e:e[:3]):
        for token in normalize(word['text']):
            ref.append({'token':token,'start_sec':word['time']['start_sec'],'end_sec':word['time']['end_sec']})
    hyp = [(token,index) for index,word in enumerate(recognition.words) for token in normalize(word.text)]
    result = []
    for opcode in Levenshtein.opcodes([r['token'] for r in ref],[h[0] for h in hyp]):
        if opcode.tag == 'equal':
            for r,h in zip(ref[opcode.src_start:opcode.src_end],hyp[opcode.dest_start:opcode.dest_end],strict=True):
                result.append({'word_index':h[1],**r})
    return result


def measures(pairs,timeline,indices=None):
    values = []
    for pair_index,pair in enumerate(pairs):
        i = pair['word_index'];word = timeline.words[i]
        if word.alignment_status != 'aligned' or (indices is not None and i not in indices):continue
        difference = abs((word.start_sec+word.end_sec-pair['start_sec']-pair['end_sec'])/2)
        values.append({'word_index':i,'pair_index':pair_index,'difference':difference,
            'overlap':min(word.end_sec,pair['end_sec'])>max(word.start_sec,pair['start_sec']),
            'zero_reference':pair['end_sec'] <= pair['start_sec']})
    return values


def measure_summary(values):
    differences = [v['difference'] for v in values]
    return {**distribution(differences),'lexically_equal_candidate_token_pairs':len(values),
        'distinct_recognition_words':len({v['word_index'] for v in values}),
        'within_0_2_seconds':sum(v<=.2 for v in differences),'within_1_second':sum(v<=1 for v in differences),
        'positive_interval_overlap':sum(v['overlap'] for v in values),
        'zero_duration_reference_pairs':sum(v['zero_reference'] for v in values)}


def grouped_metrics(pairs,old,new):
    common,new_ids,lost = set(),set(),set()
    for i,(a,b) in enumerate(zip(old.words,new.words,strict=True)):
        was,now = a.alignment_status == 'aligned',b.alignment_status == 'aligned'
        if was and now:common.add(i)
        elif now:new_ids.add(i)
        elif was:lost.add(i)
    raw = {'overall':measures(pairs,new),'common_v1':measures(pairs,old,common),
        'common_arm':measures(pairs,new,common),'new_arm':measures(pairs,new,new_ids),
        'lost_v1':measures(pairs,old,lost)}
    return {k:measure_summary(v) for k,v in raw.items()},raw


def review_selection(bound,baseline,outputs,pairs_by_mid,run):
    """Union of fixed old failures/smoke and every new >1s tail; no cherry picking."""
    reasons = {}
    def add(mid,chunk,reason):reasons.setdefault((mid,chunk),set()).add(reason)
    for item in bound:
        mid = item.recording.meeting_id
        by_id = {w.word_id:i for i,w in enumerate(item.recognition.words)}
        source = [c for c,chunk in enumerate(item.chunks) for _ in chunk['text'].split()]
        for word in baseline[mid]['diagnostics']['native_source_window_review']['disjoint_words']:
            add(mid,source[by_id[word['word_id']]],'old_source_disjoint')
        for arm in ('A','B'):
            old_values = {v['pair_index']:v['difference'] for v in measures(pairs_by_mid[mid],outputs[mid]['v1'])}
            for value in measures(pairs_by_mid[mid],outputs[mid][arm]):
                i,difference = value['word_index'],value['difference']
                if difference>1 and (value['pair_index'] not in old_values or difference>old_values[value['pair_index']]):
                    add(mid,source[i],arm+'_new_or_worse_reference_tail_over_1s')
                if difference>2:add(mid,source[i],arm+'_all_reference_tail_over_2s')
        for value in measures(pairs_by_mid[mid],outputs[mid]['v1']):
            if value['difference']>2:add(mid,source[value['word_index']],'v1_all_reference_tail_over_2s')
    for case in read(MODULE/'dev.binding.json')['smoke_cases']:
        add(case['case_id'].split('-')[0],case['chunk'],'fixed_smoke_'+','.join(case['reasons']))
    return [{'meeting_id':m,'chunk':c,'reasons':sorted(r)} for (m,c),r in sorted(reasons.items())]


def review_html(bound,outputs,references,pairs_by_mid,selections,run,out,context):
    by_mid = {i.recording.meeting_id:i for i in bound}
    sections = []
    for selection in selections:
        context.check()
        mid,index = selection['meeting_id'],selection['chunk'];item = by_mid[mid]
        chunk = item.chunks[index];start,end = chunk['start_sample'],chunk['end_sample']
        name = mid+f'.source-{index:03d}.wav';source = run/name;target = out/name
        # Recheck actual B PCM against original input; publish an independent review clip.
        with wave.open(str(item.recording.normalized_path),'rb') as audio:
            audio.setpos(start);raw = audio.readframes(end-start)
        with wave.open(str(source),'rb') as audio:
            if audio.readframes(audio.getnframes()) != raw:raise DataError('review clip differs from original PCM')
        with wave.open(str(target),'wb') as audio:
            audio.setparams((1,2,16000,0,'NONE','not compressed'));audio.writeframes(raw)
        offset = sum(len(c['text'].split()) for c in item.chunks[:index]);count = len(chunk['text'].split())
        rows = []
        far_reference_contexts = set()
        for i in range(offset,offset+count):
            cells = [html.escape(item.recognition.words[i].word_id),html.escape(item.recognition.words[i].text)]
            for arm in ('v1','A','B'):
                w = outputs[mid][arm].words[i]
                cells.append('failed' if w.alignment_status == 'failed' else f'{w.start_sec:.6f}–{w.end_sec:.6f}')
            matched = [p for p in pairs_by_mid[mid] if p['word_index'] == i]
            cells.append(' '.join(f'{html.escape(p["token"])} [{p["start_sec"]:.6f},{p["end_sec"]:.6f})' for p in matched))
            for p in matched:
                if p['end_sec']<=start/16000 or p['start_sec']>=end/16000:
                    lo=max(0,int(p['start_sec']*16000)-32000)
                    hi=min(item.recording.normalized_samples,int(p['end_sec']*16000)+32000)
                    far_reference_contexts.add((lo,hi))
            rows.append('<tr>'+''.join('<td>'+v+'</td>' for v in cells)+'</tr>')
        refwords = []
        for speaker in references[mid]['speakers']:
            for word in speaker['words']:
                if word['lexical'] and word['time']['start_sec']<end/16000 and word['time']['end_sec']>start/16000:
                    refwords.append((word['time']['start_sec'],word['time']['end_sec'],word['text']))
        reftext = ' '.join(f'{html.escape(text)} [{a:.3f},{b:.3f})' for a,b,text in sorted(refwords))
        extra = []
        for lo,hi in sorted(far_reference_contexts):
            context.check()
            filename=mid+f'.reference-context-{lo}-{hi}.wav';path=out/filename
            if not path.exists():
                with wave.open(str(item.recording.normalized_path),'rb') as audio:
                    audio.setpos(lo);pcm=audio.readframes(hi-lo)
                with wave.open(str(path),'wb') as audio:
                    audio.setparams((1,2,16000,0,'NONE','not compressed'));audio.writeframes(pcm)
            extra.append(f'<p>Matched reference context [{lo/16000:.3f},{hi/16000:.3f}) <audio controls src="{filename}"></audio></p>')
        sections.append(f'<section><h2>{mid} source {index:03d} [{start/16000:g},{end/16000:g})</h2><p>{html.escape(", ".join(selection["reasons"]))}</p><audio controls src="{name}"></audio><p>Automatic reference timing (not manual gold): {reftext}</p>'+''.join(extra)+'<table><thead><tr><th>ID</th><th>ASR</th><th>v1</th><th>A</th><th>B</th><th>Lexically matched automatic reference</th></tr></thead><tbody>'+''.join(rows)+'</tbody></table></section>')
    page='<!doctype html><meta charset="utf-8"><title>Source-window comparison review</title><style>body{font:16px sans-serif;margin:24px}td,th{border:1px solid #aaa;padding:4px}table{border-collapse:collapse}section{margin:32px 0}</style><h1>Post-publication local review</h1><p>No subjective listening performed. Includes every old source-disjoint word window, all ten fixed smoke windows, every new/worse &gt;1s matched reference tail and every &gt;2s tail. ASR errors and repeated-word edit-path ambiguity remain. Reference timestamps are upstream automatic forced alignment.</p>'+''.join(sections)
    context.check();(out/'index.html').write_text(page,encoding='utf8',newline='\n')


def diagnose(run,out,context):
    bound,native_binding = bind_native(context)
    baseline,baseline_binding = bind_baseline(context)
    summary,predictions = load_predictions(run,bound,baseline,native_binding,baseline_binding,context)
    published_sha = digest(run/'prediction-summary.json')
    # No reference body has been accessed before the complete publication checks.
    data = SharedDataset(REPOSITORY/'Dataset')
    references,pairs_by_mid,meetings,scores,v1_values,tail_cases = {},{},[],[],[],[]
    pooled = {arm:{key:[] for key in ('overall','common_v1','common_arm','new_arm','lost_v1')} for arm in ('A','B')}
    ref_bindings = []
    for item,expected in zip(bound,native_binding['meetings'],strict=True):
        context.check();mid = item.recording.meeting_id
        reference = data.reference(mid)
        if canonical_hash(reference) != expected['reference_canonical_sha256_expected_metadata_only']:
            raise DataError('diagnostic reference canonical identity differs')
        references[mid] = reference
        pairs = equal_pairs(reference,item.recognition);pairs_by_mid[mid] = pairs
        original_values = measures(pairs,predictions[mid]['v1'])
        v1_values.extend({**v,'word_index':(mid,v['word_index'])} for v in original_values)
        old_by_pair = {v['pair_index']:v['difference'] for v in original_values}
        for arm in ('v1','A','B'):
            for value in measures(pairs,predictions[mid][arm]):
                if value['difference'] <= 1:continue
                word = predictions[mid][arm].words[value['word_index']]
                tail_cases.append({'meeting_id':mid,'arm':arm,'word_id':word.word_id,'text':word.text,
                    'candidate_start_sec':word.start_sec,'candidate_end_sec':word.end_sec,
                    'matched_automatic_reference':pairs[value['pair_index']],
                    'absolute_midpoint_difference_seconds':value['difference'],
                    'v1_difference_for_same_pair':old_by_pair.get(value['pair_index']),
                    'new_candidate':predictions[mid]['v1'].words[value['word_index']].alignment_status != 'aligned'})
        write_json(out/(mid+'.lexical-equal-pairs.json'),pairs)
        score_value = score(reference_text(reference),' '.join(w.text for w in item.recognition.words));scores.append(score_value)
        arms = {}
        for arm in ('A','B'):
            stats,raw = grouped_metrics(pairs,predictions[mid]['v1'],predictions[mid][arm])
            for key,values in raw.items():
                pooled[arm][key].extend({**v,'word_index':(mid,v['word_index'])} for v in values)
            arms[arm] = stats
        meetings.append({'meeting_id':mid,'reference_time_consistency':arms,'v1_reference':measure_summary(measures(pairs,predictions[mid]['v1'])),
            'wer':score_value,'equal_lexical_token_pairs':len(pairs)})
        ref_bindings.append({'meeting_id':mid,'canonical_sha256':canonical_hash(reference),
            'file_sha256':expected['reference_file_sha256_expected_metadata_only']})
    corpus = aggregate(scores)
    if corpus != native_binding['native_corpus_wer_unchanged']:
        raise DataError('post-publication WER differs from frozen native baseline')
    selection = review_selection(bound,baseline,predictions,pairs_by_mid,run)
    review_html(bound,predictions,references,pairs_by_mid,selection,run,out,context)
    write_json(out/'review-selection.json',selection)
    write_json(out/'tail-cases.json',tail_cases)
    if digest(run/'prediction-summary.json') != published_sha:raise DataError('prediction summary changed during diagnostic')
    context.check()
    return {'experiment':'native-source-window-ab-v1-post-publication-diagnostic',
        'prediction_summary_file_sha256':published_sha,'reference_bindings':ref_bindings,
        'meetings':meetings,'corpus_wer_unchanged':corpus,
        'pooled_reference_time_consistency':{arm:{k:measure_summary(v) for k,v in groups.items()} for arm,groups in pooled.items()},
        'pooled_v1_reference_time_consistency':measure_summary(v1_values),
        'tail_cases_file_sha256':digest(out/'tail-cases.json'),
        'tail_case_counts':dict(Counter(t['arm'] for t in tail_cases)),
        'review_selection':selection,'review_selection_file_sha256':digest(out/'review-selection.json'),
        'review_html_file_sha256':digest(out/'index.html'),
        'limitations':'Lexically equal normalized-token pairs only; candidate selection bias and repeated-word edit-path ambiguity. Automatic reference alignment is not manual ground truth. Source-window containment is imposed and is not accuracy evidence. No subjective listening. No threshold/default-service changes.'}
