"""Mechanical diagnostics and cautious support rules; no inference service."""
from collections import Counter
import hashlib
import math
import numpy as np
from rapidfuzz.distance import Levenshtein
from meettrace_asr.scoring import normalize
from meettrace_alignment.ctc import targets,viterbi,normalize_word
from meettrace_alignment.config import POLICY
from meettrace_data.io import DataError
from .protocol import PROTOCOL

HOMOPHONES=[{'TO','TOO','TWO'},{'THEIR','THERE',"THEY'RE"},{'ITS',"IT'S"},{'YOUR',"YOU'RE"},{'NO','KNOW'},{'FOR','FOUR'},{'RIGHT','WRITE'}]


def reference_events(reference):
    return [{**w,'agent':agent,'source_index':index} for _,agent,index,w in sorted((w['time']['start_sec'],speaker['agent'],i,w)
        for speaker in reference['speakers'] for i,w in enumerate(speaker['words']) if w['lexical'])]


def opcode_labels(events,words):
    ref=[(token,w,j) for j,w in enumerate(events) for token in normalize(w['text'])]
    hyp=[(token,i) for i,w in enumerate(words) for token in normalize(w.text)]
    labels=[[] for _ in words];pairs=[]
    for op in Levenshtein.opcodes([r[0] for r in ref],[h[0] for h in hyp]):
        for _,i in hyp[op.dest_start:op.dest_end]:labels[i].append(op.tag)
        if op.tag=='equal':
            for (token,w,j),(_,i) in zip(ref[op.src_start:op.src_end],hyp[op.dest_start:op.dest_end],strict=True):
                pairs.append({'word_index':i,'token':token,'start_sec':w['time']['start_sec'],
                              'end_sec':w['time']['end_sec'],'equal_block_tokens':op.dest_end-op.dest_start,'reference_index':j})
    return [sorted(set(x)) for x in labels],pairs


def greedy_words(p,centers,vocab):
    ids=np.argmax(p,axis=1);reverse={v:k for k,v in vocab.items()}
    changes=np.r_[0,np.flatnonzero(ids[1:]!=ids[:-1])+1,len(ids)] if len(ids) else [0]
    result=[];word=[]
    def flush():
        if word:
            result.append({'text':''.join(c['token'] for c in word),'start_sec':max(0.,(float(centers[word[0]['first']])-160)/16000),
                'end_sec':(float(centers[word[-1]['last']])+160)/16000,'characters':list(word)})
            word.clear()
    for a,b in zip(changes,changes[1:]):
        token=reverse[int(ids[a])]
        if int(ids[a])==0:continue
        if token=='|':flush();continue
        word.append({'token':token if len(token)==1 else '?','first':int(a),'last':int(b-1)})
    flush();return result,ids


def detailed_path(words,p,centers,vocab,stored,expected_ctc,context):
    labels,owners,normalized=targets(words,vocab)
    spans,score,resources=viterbi(p,labels,context,block=POLICY['checkpoint_frames'])
    if {'best_path_log_score':score,**resources}!=expected_ctc or spans is None:
        raise DataError('cached global CTC failed exact baseline reproduction')
    rows=[[] for _ in words];argmax=np.argmax(p,axis=1)
    for label,owner,span in zip(labels,owners,spans,strict=True):
        context.check()
        if owner is None:continue
        a,b=span['first'],span['last']+1
        values=np.exp(p[a:b,int(label)].astype(np.float64))
        geometric=math.exp(span['log_sum']/span['frames'])
        # Independent direct aggregation of all occupied label-state frames.
        direct=float(np.exp(np.mean(p[a:b,int(label)].astype(np.float64))))
        arithmetic=float(np.mean(values));peak=float(np.max(values))
        if (span['frames']!=b-a or not math.isclose(geometric,direct,rel_tol=1e-10,abs_tol=1e-14)
                or not geometric<=arithmetic+1e-12<=peak+2e-12):
            raise DataError('character probability/occupancy invariant failed')
        rows[owner].append({'token':{v:k for k,v in vocab.items()}[int(label)],
            'first_frame':a,'last_frame':b-1,'occupied_frames':b-a,'geometric_posterior':geometric,
            'arithmetic_posterior':arithmetic,'peak_posterior':peak,
            'argmax_agreement_fraction':float(np.mean(argmax[a:b]==label)),
            'blank_argmax_fraction':float(np.mean(argmax[a:b]==0)),
            'start_sec':max(0.,(float(centers[a])-160)/16000),'end_sec':(float(centers[b-1])+160)/16000})
    for i,(chars,old) in enumerate(zip(rows,stored,strict=True)):
        if len(chars)!=len(old['characters']):raise DataError('stored character count changed')
        for char,previous in zip(chars,old['characters']):
            if (char['geometric_posterior']!=previous['geometric_posterior']
                    or char['occupied_frames']!=previous['occupied_frames']
                    or not math.isclose(char['peak_posterior'],previous['peak_posterior'],rel_tol=1e-12)):
                raise DataError('stored character aggregation changed')
        if chars and (chars[0]['start_sec']!=old['candidate_start_sec'] or chars[-1]['end_sec']!=old['candidate_end_sec']):
            raise DataError('character RF time mapping changed')
    return rows


def ablation_accept(detail,arm):
    cfg=PROTOCOL['ablations'][arm];reasons=set(detail['reasons'])
    if 'geo' in cfg:
        if cfg['geo'] is None or (detail['characters'] and min(c['geometric_posterior'] for c in detail['characters'])>=cfg['geo']):
            reasons.discard('low_character_posterior')
    if cfg.get('peak',False) is None:reasons.discard('low_character_peak')
    if cfg.get('duration') is False:reasons-={'long_character_occupancy','long_word_span','long_internal_blank'}
    return not reasons


def word_evidence(index,word,detail,chars,global_labels,local_labels,pairs,local_pairs,greedy,other_details,source,neighbors,events):
    start,end=detail['candidate_start_sec'],detail['candidate_end_sec'];value=normalize_word(word.text)
    midpoint=(start+end)/2 if start is not None else None
    matched=[p for p in pairs if p['word_index']==index]
    refdist=[abs(midpoint-(p['start_sec']+p['end_sec'])/2) for p in matched] if midpoint is not None else []
    local_matched=[p for p in local_pairs if p['word_index']==index]
    local_refdist=[abs(midpoint-(p['start_sec']+p['end_sec'])/2) for p in local_matched] if midpoint is not None else []
    nearby=[g for g in greedy if start is not None and g['end_sec']>=start-.25 and g['start_sec']<=end+.25]
    exact=bool(value and any(g['text']==value for g in nearby))
    relaxed=bool(value and any(g['text'].replace("'",'')==value.replace("'",'') for g in nearby))
    positions=[midpoint]
    for other in other_details:
        a,b=other['candidate_start_sec'],other['candidate_end_sec'];positions.append((a+b)/2 if a is not None else None)
    spread=max(positions)-min(positions) if all(x is not None for x in positions) else None
    repeated=bool(value and sum(normalize_word(w.text)==value for w in neighbors)>=2)
    equal_global=global_labels==['equal'];equal_local=local_labels==['equal']
    low_geo_only=detail['reasons']==['low_character_posterior']
    near=bool(local_refdist and max(local_refdist)<=.2)
    agreement=min((c['argmax_agreement_fraction'] for c in chars),default=None)
    homophone=bool(value and any(value in group and any(normalize_word(e['text']) in group-{value}
        and midpoint is not None and abs((e['time']['start_sec']+e['time']['end_sec'])/2-midpoint)<=.5 for e in events) for group in HOMOPHONES))
    if not detail['reasons']:category='passed_control'
    elif value is None:category='representation_unsupported'
    elif equal_global!=equal_local or (repeated and refdist and max(refdist)>1):category='editpath_or_repeat_ambiguous'
    elif not equal_global and not equal_local and global_labels and local_labels and not exact:category='text_mismatch_supported_not_proven'
    elif low_geo_only and equal_local and near and spread is not None and spread<=.2 and exact:category='threshold_only_suspected'
    elif equal_local and (min((c['peak_posterior'] for c in chars),default=1)<.2 or (agreement is not None and agreement<.5)):category='acoustic_or_forced_path_weak'
    elif spread is not None and spread>.2:category='position_unstable'
    else:category='mixed_or_uncertain'
    return {'word_id':word.word_id,'text':word.text,'failed':bool(detail['reasons']),'failure_reasons':detail['reasons'],
        'candidate_start_sec':start,'candidate_end_sec':end,'characters':chars,'source_index':source,
        'global_edit_labels':global_labels,'local_edit_labels':local_labels,'global_equal':equal_global,'local_equal':equal_local,
        'matched_reference_pairs':matched,'maximum_reference_midpoint_difference':max(refdist) if refdist else None,
        'local_matched_reference_pairs':local_matched,'maximum_local_reference_midpoint_difference':max(local_refdist) if local_refdist else None,
        'reference_near_020':near,'greedy_exact_near':exact,'greedy_apostrophe_relaxed_near':relaxed,
        'greedy_nearby':nearby,'path_midpoint_spread_v1_a_b':spread,'repeated_context':repeated,
        'possible_homophone_ambiguity':homophone,'support_category':category,
        'representation':{'ctc_supported':value is not None,'digits':any(c.isdigit() for c in word.text),
            'non_ascii':not word.text.isascii(),'apostrophe':"'" in word.text or '\u2019' in word.text},
        'ablations':{arm:ablation_accept(detail,arm) for arm in PROTOCOL['ablations']}}


def strata(row):
    reasons=row['failure_reasons'];labels=[]
    if not row['failed']:return ['passed_control']
    if 'unsupported_word' in reasons:labels.append('unsupported')
    if any(x.startswith('long_') for x in reasons):labels.append('span_blank')
    if 'low_character_peak' in reasons:labels.append('low_peak')
    if reasons==['low_character_posterior']:
        labels.append('geo_only_near_035' if min(c['geometric_posterior'] for c in row['characters'])>=.35 else 'geo_only_far_035')
    if row['repeated_context']:labels.append('repeated_failed')
    if row['global_edit_labels'] and not row['global_equal']:labels.append('global_edit_failed')
    if row['local_edit_labels'] and not row['local_equal']:labels.append('local_edit_failed')
    return labels


def select_samples(mid,rows):
    selected={};counts={}
    for label in PROTOCOL['strata']:
        candidates=[r for r in rows if label in strata(r)]
        candidates.sort(key=lambda r:hashlib.sha256(f"{PROTOCOL['seed']}|{mid}|{label}|{r['word_id']}".encode()).hexdigest())
        counts[label]=len(candidates)
        for row in candidates[:PROTOCOL['per_meeting_per_stratum']]:selected.setdefault(row['word_id'],{'row':row,'selection_strata':[]})['selection_strata'].append(label)
    return [selected[k] for k in sorted(selected)],counts


def summarize(rows):
    failed=[r for r in rows if r['failed']]
    output={'words':len(rows),'failed_words':len(failed),'failure_triggers_nonexclusive':dict(Counter(x for r in failed for x in r['failure_reasons'])),
        'support_categories_failed':dict(Counter(r['support_category'] for r in failed)),
        'category_meaning':'rule-based supportive evidence, not proven human causes','ablations':{}}
    output['failed_evidence_flags_nonexclusive']={key:sum(bool(r[key]) for r in failed) for key in
        ('global_equal','local_equal','reference_near_020','greedy_exact_near','repeated_context','possible_homophone_ambiguity')}
    output['failed_evidence_flags_nonexclusive']['position_unstable_020']=sum(r['path_midpoint_spread_v1_a_b'] is not None and r['path_midpoint_spread_v1_a_b']>.2 for r in failed)
    for arm in PROTOCOL['ablations']:
        accepted=[r for r in rows if r['ablations'][arm]];added=[r for r in accepted if r['failed']]
        pair_differences=[abs((r['candidate_start_sec']+r['candidate_end_sec']-p['start_sec']-p['end_sec'])/2)
            for r in added for p in r['local_matched_reference_pairs'] if r['candidate_start_sec'] is not None]
        output['ablations'][arm]={'accepted_diagnostic_only':len(accepted),'newly_accepted':len(added),
            'new_global_equal':sum(r['global_equal'] for r in added),'new_local_equal':sum(r['local_equal'] for r in added),
            'new_global_and_local_nonequal':sum(not r['global_equal'] and not r['local_equal'] for r in added),
            'new_reference_near_020':sum(r['reference_near_020'] for r in added),
            'new_greedy_exact_near':sum(r['greedy_exact_near'] for r in added),
            'new_position_unstable_020':sum(r['path_midpoint_spread_v1_a_b'] is not None and r['path_midpoint_spread_v1_a_b']>.2 for r in added),
            'new_local_equal_token_pair_midpoint':{'pairs':len(pair_differences),'within_020':sum(d<=.2 for d in pair_differences),
                'within_1':sum(d<=1 for d in pair_differences),'over_1':sum(d>1 for d in pair_differences),'over_2':sum(d>2 for d in pair_differences)},
            'new_category_counts':dict(Counter(r['support_category'] for r in added))}
    if output['ablations']['no_peak_negative_control']['newly_accepted']:
        raise DataError('peak negative control violated geometric <= peak')
    return output
