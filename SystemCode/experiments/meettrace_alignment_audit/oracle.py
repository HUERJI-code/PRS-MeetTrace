"""Explicit reference-assisted target intervention, never a system prediction."""
from collections import Counter
import hashlib
from types import SimpleNamespace
from meettrace_asr.scoring import normalize
from meettrace_alignment.ctc import candidates,normalize_word
from meettrace_alignment.window_experiment import select_global_frames,source_groups
from meettrace_data.io import DataError
from .evidence import opcode_labels
from .protocol import PROTOCOL


def window_events(events,start,end):
    return [e for e in events if start <= (e['time']['start_sec']+e['time']['end_sec'])/2 < end]


def in_core(event,start,end):
    return start+2 <= event['time']['start_sec'] <= event['time']['end_sec'] <= end-2


def other_speaker_overlap(event,events):
    return any(e['agent']!=event['agent'] and min(e['time']['end_sec'],event['time']['end_sec'])>
               max(e['time']['start_sec'],event['time']['start_sec']) for e in events)


def select_windows(mid,groups,events):
    eligible=[]
    for index,(start,end,words) in enumerate(groups):
        if index in (0,len(groups)-1):continue
        refs=window_events(events,start/16000,end/16000)
        if sum(normalize_word(w.text) is not None for w in words)>=20 and sum(in_core(e,start/16000,end/16000) for e in refs)>=20:
            eligible.append(index)
    eligible.sort(key=lambda i:hashlib.sha256(f"{PROTOCOL['seed']}|{mid}|oracle|{i}".encode()).hexdigest())
    count=PROTOCOL['oracle']['windows_per_meeting']
    if len(eligible)<count:raise DataError('not enough eligible fixed oracle windows')
    return sorted(eligible[:count])


def paired_oracle(item,events,p,centers,vocab,old_a,context):
    groups=list(source_groups(item));mid=item.recording.meeting_id;results=[]
    for index in select_windows(mid,groups,events):
        context.check();start,end,words=groups[index]
        probs,grid=select_global_frames(p,centers,start,end)
        original,ctc=candidates(words,vocab,probs,grid,item.recording.duration_sec,context)
        offset=sum(len(g[2]) for g in groups[:index])
        expected=old_a['words'][offset:offset+len(words)]
        if original!=expected or ctc!=old_a['windows'][index]['ctc']:
            raise DataError('oracle ASR-target control differs from frozen A')
        refs=window_events(events,start/16000,end/16000)
        target=[SimpleNamespace(word_id=f'oracle-{j:06d}',text=e['text']) for j,e in enumerate(refs)]
        changed,oracle_ctc=candidates(target,vocab,probs,grid,item.recording.duration_sec,context)
        _,pairs=opcode_labels(refs,words)
        refcounts=Counter(t for e in refs for t in normalize(e['text']))
        hypcounts=Counter(t for w in words for t in normalize(w.text))
        records=[]
        for pair in pairs:
            a,b=original[pair['word_index']],changed[pair['reference_index']]
            event=refs[pair['reference_index']]
            if not in_core(event,start/16000,end/16000):continue
            overlap=other_speaker_overlap(event,events)
            strong=refcounts[pair['token']]==hypcounts[pair['token']]==1 and pair['equal_block_tokens']>=3
            def metrics(d):
                midpoint=(d['candidate_start_sec']+d['candidate_end_sec'])/2 if d['candidate_start_sec'] is not None else None
                return {'passed':not d['reasons'],'reasons':d['reasons'],
                    'min_geo':min((c['geometric_posterior'] for c in d['characters']),default=None),
                    'min_peak':min((c['peak_posterior'] for c in d['characters']),default=None),
                    'midpoint':midpoint,'reference_midpoint_difference':abs(midpoint-(pair['start_sec']+pair['end_sec'])/2) if midpoint is not None else None}
            records.append({**pair,'other_speaker_reference_overlap':overlap,'unique_context':strong,
                'unique_context_nonoverlap':strong and not overlap,'asr_target':metrics(a),'reference_target':metrics(b)})
        results.append({'meeting_id':mid,'source_index':index,'start_sample':start,'end_sample':end,
            'asr_target_control_exact':True,'asr_ctc':ctc,'oracle_ctc':oracle_ctc,
            'reference_target_words':len(refs),'boundary_reference_words':sum(not in_core(e,start/16000,end/16000) for e in refs),
            'asr_target':original,'reference_target':changed,'core_equal_pairs':records})
    return results


def oracle_summary(results):
    pairs=[p for r in results for p in r['core_equal_pairs']]
    output={'windows':len(results),'asr_target_controls_exact':all(r['asr_target_control_exact'] for r in results),
        'boundary_reference_words_excluded':sum(r['boundary_reference_words'] for r in results),'subsets':{}}
    for name,subset in [('core_equal',pairs),('unique_context',[p for p in pairs if p['unique_context']]),
                        ('unique_context_nonoverlap',[p for p in pairs if p['unique_context_nonoverlap']])]:
        output['subsets'][name]={'token_pairs':len(subset),'other_speaker_reference_overlap':sum(p['other_speaker_reference_overlap'] for p in subset),
            'both_pass':sum(p['asr_target']['passed'] and p['reference_target']['passed'] for p in subset),
            'newly_pass_reference_target':sum(not p['asr_target']['passed'] and p['reference_target']['passed'] for p in subset),
            'lost_pass_reference_target':sum(p['asr_target']['passed'] and not p['reference_target']['passed'] for p in subset),
            'both_fail':sum(not p['asr_target']['passed'] and not p['reference_target']['passed'] for p in subset),
            'min_geo_increased':sum(p['asr_target']['min_geo'] is not None and p['reference_target']['min_geo'] is not None and p['reference_target']['min_geo']>p['asr_target']['min_geo'] for p in subset),
            'reference_target_pass_but_midpoint_over_1s':sum(p['reference_target']['passed'] and p['reference_target']['reference_midpoint_difference']>1 for p in subset)}
    return output
