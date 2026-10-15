"""Post-publication lexical diagnostics; reference tokens never become model inputs."""
from collections import Counter
import html
import json
import numpy as np
from rapidfuzz.distance import Levenshtein
from meettrace_asr.scoring import normalize, score, aggregate, reference_text
from meettrace_alignment.dev import bind_native
from meettrace_alignment_audit.evidence import reference_events, greedy_words
from meettrace_alignment_audit.audit import clip
from meettrace_data.index import SharedDataset
from meettrace_data.io import DataError, digest, write_json
from meettrace_data.manifest import REPOSITORY
from .protocol import MEETINGS, BASELINE, ROOT, read, validate, frozen_tree
from .prediction import load_asr, load_alignment


def reference_tokens(events):
    tokens = []
    for global_index, event in enumerate(events):
        # agent + original per-speaker event index remains stable inside any local crop.
        event_key = (event['agent'], event['source_index'])
        for index, token in enumerate(normalize(event['text'])):
            tokens.append({'key': (*event_key, index), 'global_event_index': global_index,
                'token': token, 'start_sec': event['time']['start_sec'], 'end_sec': event['time']['end_sec']})
    if len({t['key'] for t in tokens}) != len(tokens):
        raise DataError('reference event/token keys are not unique')
    return tokens


def pair_tokens(tokens, words, offset=0):
    hyp = [(token, i + offset) for i, w in enumerate(words) for token in normalize(w.text)]
    pairs = []
    for op in Levenshtein.opcodes([t['token'] for t in tokens], [t for t, _ in hyp]):
        if op.tag == 'equal':
            for ref, (_, index) in zip(tokens[op.src_start:op.src_end], hyp[op.dest_start:op.dest_end], strict=True):
                pairs.append({**ref, 'word_index': index, 'equal_block_tokens': op.src_end-op.src_start})
    return pairs


def pair_scopes(item, tokens):
    global_pairs = pair_tokens(tokens, item.recognition.words)
    local, cursor = [], 0
    for source_index, chunk in enumerate(item.chunks):
        start, end = chunk['start_sample']/16000, chunk['end_sample']/16000
        selected = [t for t in tokens if start <= (t['start_sec']+t['end_sec'])/2 < end]
        count = len(chunk['text'].split())
        local.extend({**p, 'source_index': source_index} for p in
                     pair_tokens(selected, item.recognition.words[cursor:cursor+count], cursor))
        cursor += count
    if cursor != len(item.recognition.words):
        raise DataError('local lexical pairing source cursor differs')
    for pairs in (global_pairs, local):
        if len({p['key'] for p in pairs}) != len(pairs):
            raise DataError('reference token reused in scope')
    return {'global': global_pairs, 'native_local': local}


def measures(rows):
    differences = [r['difference'] for r in rows]
    return {'count': len(rows), 'distinct_words': len({r['word_index'] for r in rows}),
        'median': float(np.median(differences)) if rows else None,
        'p90': float(np.percentile(differences, 90)) if rows else None,
        'max': max(differences, default=None),
        'le_0_2': sum(d <= .2 for d in differences), 'le_1': sum(d <= 1 for d in differences),
        'gt_1': sum(d > 1 for d in differences), 'gt_2': sum(d > 2 for d in differences),
        'overlap': sum(r['overlap'] for r in rows), 'zero_reference': sum(r['zero_reference'] for r in rows)}


def timing_rows(pairs, timeline, details, candidate):
    rows = []
    for pair in pairs:
        index = pair['word_index']; word = timeline.words[index]; detail = details[index]
        if candidate and word.alignment_status != 'aligned':
            continue
        start, end = ((word.start_sec, word.end_sec) if candidate else
                      (detail['candidate_start_sec'], detail['candidate_end_sec']))
        if start is None:
            continue
        rows.append({**pair, 'start': start, 'end': end,
            'difference': abs((start+end-pair['start_sec']-pair['end_sec'])/2),
            'overlap': min(end, pair['end_sec']) > max(start, pair['start_sec']),
            'zero_reference': pair['end_sec'] <= pair['start_sec']})
    return rows


def reference_coverage(native, ft):
    """Compare reference-paired candidate coverage, never unequal hypothesis IDs."""
    old = {tuple(r['key']): r for r in native}; new = {tuple(r['key']): r for r in ft}
    if len(old)!=len(native) or len(new)!=len(ft):
        raise DataError('reference coverage token keys are not unique')
    common, newly, lost = old.keys() & new.keys(), new.keys()-old.keys(), old.keys()-new.keys()
    changes = [{'key': k, 'native_word_index': old[k]['word_index'], 'ft_word_index': new[k]['word_index'],
                'native_start':old[k]['start'],'native_end':old[k]['end'],
                'ft_start':new[k]['start'],'ft_end':new[k]['end'],
                'midpoint_change': abs((old[k]['start']+old[k]['end']-new[k]['start']-new[k]['end'])/2)} for k in sorted(common)]
    deltas=[r['midpoint_change'] for r in changes]
    return {'common_reference_paired_candidate_tokens': len(common),
        'new_reference_paired_candidate_tokens': len(newly), 'lost_reference_paired_candidate_tokens': len(lost),
        'same_reference_midpoint_change': {'count':len(deltas),
            'median':float(np.median(deltas)) if deltas else None,
            'p90':float(np.percentile(deltas,90)) if deltas else None,'max':max(deltas,default=None)},
        'common_native_time_consistency':measures([old[k] for k in common]),
        'common_ft_time_consistency':measures([new[k] for k in common]),
        'new_reference_coverage_ft_time_consistency':measures([new[k] for k in newly]),
        'lost_reference_coverage_native_time_consistency':measures([old[k] for k in lost]),
        'common': changes, 'new_reference_keys': sorted(newly), 'lost_reference_keys': sorted(lost)}


def source_deviations(item, timeline, details):
    rows, cursor = [], 0
    for index, chunk in enumerate(item.chunks):
        a, b = chunk['start_sample']/16000, chunk['end_sample']/16000
        for word in timeline.words[cursor:cursor+len(chunk['text'].split())]:
            if word.alignment_status == 'aligned':
                gap = max(a-word.end_sec, word.start_sec-b, 0.)
                if word.end_sec <= a or word.start_sec >= b:
                    rows.append({'source_index': index, 'word_id': word.word_id, 'text': word.text,
                                 'gap': gap, 'public': word.model_dump(), 'raw': details[cursor]})
            cursor += 1
    if cursor != len(timeline.words):
        raise DataError('source deviation cursor differs')
    bins = [sum(r['gap'] <= .1 for r in rows), sum(.1 < r['gap'] <= 1 for r in rows),
            sum(1 < r['gap'] <= 5 for r in rows), sum(5 < r['gap'] <= 30 for r in rows), sum(r['gap'] > 30 for r in rows)]
    candidates = sum(w.alignment_status == 'aligned' for w in timeline.words)
    return {'count': len(rows), 'candidate_denominator': candidates,
            'candidate_fraction': len(rows)/candidates if candidates else None,
            'max_gap': max((r['gap'] for r in rows), default=0.),
            'bins_le_point1_point1_to1_1to5_5to30_gt30': bins, 'all_cases': rows}


def coverage_numeric(value):
    return {k:v for k,v in value.items() if k not in ('common','new_reference_keys','lost_reference_keys')}


def private_artifacts(out, context):
    result={}
    for path in sorted(out.iterdir()):
        context.check()
        if path.is_file() and path.name not in ('diagnostic-summary.json','failure.json'):
            result[path.name]=digest(path)
    return result


def check_score_controls(corpus, greedy_corpus):
    for arm,errors in [('native',6238),('ft',4922)]:
        if corpus[arm]['errors']!=errors or corpus[arm]['reference_words']!=16390:
            raise DataError('frozen native/epoch1 WER control differs')
    if greedy_corpus['errors']!=8450 or greedy_corpus['reference_words']!=16390:
        raise DataError('same-model greedy frozen control differs')


def outlier_review(item,timeline,diagnostic,case,tokens,greedy,out,context):
    """Source and landing are reviewed independently even without lexical matches."""
    context.check();index=case['source_index'];chunk=item.chunks[index]
    mid=item.recording.meeting_id;by_id={w.word_id:i for i,w in enumerate(timeline.words)}
    word_index=by_id[case['word_id']];detail=diagnostic['words'][word_index]
    source_lo,source_hi=chunk['start_sample'],chunk['end_sample']
    raw_lo=max(0,int(detail['candidate_start_sec']*16000)-32000)
    raw_hi=min(item.recording.normalized_samples,int(detail['candidate_end_sec']*16000)+32000)
    context_intervals={'source':(source_lo,source_hi),'landing':(raw_lo,raw_hi)}
    row={**case,'public':timeline.words[word_index].model_dump(),'raw':detail,
        'source_text':chunk['text'],'contexts':{}}
    start=sum(len(c['text'].split()) for c in item.chunks[:index]);count=len(chunk['text'].split())
    row['source_all_raw_paths']=diagnostic['words'][start:start+count]
    for title,(lo,hi) in context_intervals.items():
        name=mid+f'.review-{lo}-{hi}.wav';clip(out/name,item.recording,lo,hi)
        row['contexts'][title]={'pcm':name,'start_sample':lo,'end_sample':hi,
            'automatic_reference':[t for t in tokens if t['end_sec']>=lo/16000 and t['start_sec']<=hi/16000],
            'same_model_greedy':[w for w in greedy if w['end_sec']>=lo/16000 and w['start_sec']<=hi/16000]}
    return row


def diagnose(asr_path, smoke, full, out, context):
    validate(context); frozen = frozen_tree(); bound, native_binding = bind_native(context)
    ft = load_asr(asr_path, bound, context, frozen)
    smoke_summary, outputs = load_alignment(smoke, bound, ft, context, frozen, MEETINGS[:1], asr_path)
    full_summary, rest = load_alignment(full, bound, ft, context, frozen, MEETINGS[1:], asr_path, smoke); outputs.update(rest)
    asr_sha = digest(asr_path/'asr-summary.json')
    if (smoke_summary['asr_summary_sha256'] != asr_sha or full_summary['asr_summary_sha256'] != asr_sha
            or full_summary['smoke_summary_sha256'] != digest(smoke/'alignment-summary.json')):
        raise DataError('prediction phases do not form a single bound experiment')
    # No reference body has been read before this complete-publication barrier.
    data = SharedDataset(REPOSITORY/'Dataset'); meetings=[]; scores={'native': [], 'ft': []}; pooled={}; greedy_scores=[];coverage_pools={}
    from meettrace_robust_alignment.config import model_path
    vocab = read(model_path()/'vocab.json')
    baseline_cases = read(ROOT.parent/'meettrace_source_alignment/outlier-cases.json')
    cases = baseline_cases['cases']
    for old, binding in zip(bound, native_binding['meetings'], strict=True):
        context.check(); mid = old.recording.meeting_id
        reference = data.reference(mid)
        from meettrace_asr.config import canonical_hash
        if canonical_hash(reference) != binding['reference_canonical_sha256_expected_metadata_only']:
            raise DataError('reference changed after publication')
        tokens = reference_tokens(reference_events(reference)); stats={}; scoped={}; tails=[]; failures={}
        for arm in ('native','ft'):
            context.check()
            item, timeline, diagnostic = outputs[(mid,arm)]
            values = score(reference_text(reference), ' '.join(w.text for w in item.recognition.words))
            scores[arm].append(values)
            pairs = pair_scopes(item,tokens); scoped[arm]={}
            write_json(out/(mid+'.'+arm+'.lexical-pairs.json'),pairs)
            stats[arm]={'wer':values,'raw_words':len(timeline.words),
                'candidates':sum(w.alignment_status=='aligned' for w in timeline.words),
                'failure_reasons':dict(Counter(reason for d in diagnostic['words'] for reason in d['reasons'])),
                'source_disjoint':source_deviations(item,timeline,diagnostic['words']), 'timing':{}}
            failures[arm] = [d for d in diagnostic['words'] if d['reasons']]
            from meettrace_alignment.ctc import targets
            labels, _, normalized = targets(item.recognition.words,vocab)
            supported=sum(value is not None for value in normalized)
            stats[arm].update(unsupported_words=len(normalized)-supported,supported_words=supported,
                normalized_characters=sum(len(value) for value in normalized if value is not None),
                ctc_target_labels_including_separators=len(labels),
                candidate_fraction_of_raw=stats[arm]['candidates']/len(timeline.words) if timeline.words else None,
                candidate_fraction_of_supported=stats[arm]['candidates']/supported if supported else None)
            for scope, paired in pairs.items():
                scoped[arm][scope] = timing_rows(paired,timeline,diagnostic['words'],True)
                stats[arm]['timing'][scope]={'lexical_equal_pairs':len(paired),
                    'distinct_lexical_equal_words':len({p['word_index'] for p in paired})}
                for pool in ('raw','candidate'):
                    rows=timing_rows(paired,timeline,diagnostic['words'],pool=='candidate')
                    stats[arm]['timing'][scope][pool]=measures(rows)
                    pooled.setdefault((arm,scope,pool),[]).extend({**r,'word_index':(mid,r['word_index'])} for r in rows)
                    if pool=='candidate':
                        coverage_pools.setdefault((arm,scope),[]).extend({**r,
                            'key':(mid,*r['key']),'word_index':(mid,r['word_index'])} for r in rows)
                    tails.extend({'arm':arm,'scope':scope,'pool':pool,**r} for r in rows if r['difference']>1)
        coverage={scope:reference_coverage(scoped['native'][scope],scoped['ft'][scope]) for scope in ('global','native_local')}
        with np.load((smoke if mid==MEETINGS[0] else full)/(mid+'.global-emissions.npz'),allow_pickle=False) as cache:
            greedy,_=greedy_words(cache['log_probs'],cache['centers'],vocab)
        if greedy != read(REPOSITORY/'Dataset/runs/alignment/robust-libri-diagnostic-v1'/(mid+'.robust.greedy.json')):
            raise DataError('same-model greedy word/character/time control differs')
        write_json(out/(mid+'.greedy.json'),greedy)
        greedy_score=score(reference_text(reference),' '.join(w['text'] for w in greedy));greedy_scores.append(greedy_score)
        # Both arms consume identical probabilities: greedy is a same-model control, not gold.
        write_json(out/(mid+'.all-tails.json'),tails);write_json(out/(mid+'.raw-failures.json'),failures)
        write_json(out/(mid+'.reference-coverage.json'),coverage)
        sections=[]; case_rows=[]
        expected_cases=[c for c in cases if c['meeting_id']==mid]
        actual_cases=stats['native']['source_disjoint']['all_cases']
        if {(c['word_id'],c['source_index']) for c in expected_cases} != {(c['word_id'],c['source_index']) for c in actual_cases}:
            raise DataError('original19 cases no longer equal native disjoint population')
        for case in [c for c in cases if c['meeting_id']==mid]:
            index=case['source_index']; chunk=old.chunks[index]; row={**case,'arms':{}}
            name=mid+f'.source-{index:03d}.wav';clip(out/name,old.recording,chunk['start_sample'],chunk['end_sample'])
            for arm in ('native','ft'):
                item,timeline,diagnostic=outputs[(mid,arm)]; start=sum(len(c['text'].split()) for c in item.chunks[:index]);count=len(item.chunks[index]['text'].split())
                row['arms'][arm]={'source_text':item.chunks[index]['text'],'words':[w.model_dump() for w in timeline.words[start:start+count]],'raw_paths':diagnostic['words'][start:start+count]}
            item,timeline,diagnostic=outputs[(mid,'native')]
            row['original_outlier_context']=outlier_review(item,timeline,diagnostic,case,tokens,greedy,out,context)
            for part in row['original_outlier_context']['contexts'].values():
                sections.append('<audio controls src="'+part['pcm']+'"></audio>')
            case_rows.append(row);sections.append('<h2>'+html.escape(case['word_id'])+'</h2><audio controls src="'+name+'"></audio><pre>'+html.escape(json.dumps(row,ensure_ascii=False,indent=2))+'</pre>')
        new_outliers=[]
        for case in stats['ft']['source_disjoint']['all_cases']:
            item,timeline,diagnostic=outputs[(mid,'ft')]
            row=outlier_review(item,timeline,diagnostic,case,tokens,greedy,out,context);new_outliers.append(row)
            sections.append('<h2>FT source-disjoint candidate</h2><pre>'+html.escape(json.dumps(row,ensure_ascii=False,indent=2))+'</pre>')
            for part in row['contexts'].values():sections.append('<audio controls src="'+part['pcm']+'"></audio>')
        write_json(out/(mid+'.ft-disjoint-reviews.json'),new_outliers)
        # Every >1s tail and every new source-disjoint candidate gets exact PCM context.
        review= tails + [{'arm':'ft','scope':'source-disjoint',**r['raw']} for r in stats['ft']['source_disjoint']['all_cases']]
        for index,row in enumerate(review):
            context.check()
            a=row.get('start',row.get('candidate_start_sec'));b=row.get('end',row.get('candidate_end_sec'))
            if a is None:continue
            lo=max(0,int(a*16000)-32000);hi=min(old.recording.normalized_samples,int(b*16000)+32000)
            name=mid+f'.tail-{index:05d}-{lo}-{hi}.wav';clip(out/name,old.recording,lo,hi)
            sections.append('<audio controls src="'+name+'"></audio><pre>'+html.escape(json.dumps(row,ensure_ascii=False))+'</pre>')
            if 'start_sec' in row:
                lo=max(0,int(row['start_sec']*16000)-32000);hi=min(old.recording.normalized_samples,int(row['end_sec']*16000)+32000)
                name=mid+f'.reference-{index:05d}-{lo}-{hi}.wav';clip(out/name,old.recording,lo,hi)
                sections.append('<p>Matched automatic reference context</p><audio controls src="'+name+'"></audio>')
        write_json(out/(mid+'.old19-source-reviews.json'),case_rows)
        (out/(mid+'.html')).write_text('<!doctype html><meta charset="utf-8"><h1>Automatic comparison; no subjective listening</h1><p>Reference times are automatic, edit paths may be ambiguous. Original baseline IDs identify source windows only; no new FT word correspondence is asserted.</p>'+''.join(sections),encoding='utf8',newline='\n')
        meetings.append({'meeting_id':mid,'arms':stats,'reference_coverage':{s:coverage_numeric(value) for s,value in coverage.items()},'same_model_greedy':greedy_score,'tails_count':len(tails),'old19_case_count':len(case_rows)})
    validate(context);load_asr(asr_path,bound,context,frozen)
    load_alignment(smoke,bound,ft,context,frozen,MEETINGS[:1],asr_path);load_alignment(full,bound,ft,context,frozen,MEETINGS[1:],asr_path,smoke)
    if frozen_tree()!=frozen:raise DataError('source changed during diagnosis')
    corpus={arm:aggregate(rows) for arm,rows in scores.items()};greedy_corpus=aggregate(greedy_scores)
    check_score_controls(corpus,greedy_corpus)
    write_json(out/'diagnostic-summary.json',{'freeze':frozen,'meetings':meetings,
        'corpus_wer':corpus,
        'same_model_greedy':greedy_corpus,
        'pooled_timing':{'/'.join(key):measures(rows) for key,rows in pooled.items()},
        'pooled_reference_coverage':{scope:coverage_numeric(reference_coverage(
            coverage_pools[('native',scope)],coverage_pools[('ft',scope)])) for scope in ('global','native_local')},
        'artifact_files_sha256':private_artifacts(out,context),
        'prediction_summaries_sha256':{'asr':asr_sha,'smoke':digest(smoke/'alignment-summary.json'),'full':digest(full/'alignment-summary.json')},
        'no_subjective_listening':True,'candidate_coverage_is_not_timing_accuracy':True,
        'reference_body_accessed_only_after_all_predictions':True})
