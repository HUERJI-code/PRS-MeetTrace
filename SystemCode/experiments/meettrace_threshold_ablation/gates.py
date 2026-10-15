"""Only two score predicates vary; raw identity and all other flags stay frozen."""
import copy
import math
from collections import Counter
from meettrace_alignment.ctc import normalize_word
from meettrace_alignment.config import POLICY
from meettrace_asr.config import canonical_hash
from meettrace_data.io import DataError

SCORE={'low_character_posterior','low_character_peak'}
KNOWN=SCORE|{'unsupported_word','no_ctc_path','outside_original_duration','long_word_span',
             'long_character_occupancy','long_internal_blank'}


def score_reasons(chars,geo,peak):
    return ({'low_character_posterior'} if any(c['geometric_posterior']<geo for c in chars) else set())|(
            {'low_character_peak'} if any(c['peak_posterior']<peak for c in chars) else set())


def validate_detail(word,detail,duration):
    if set(detail)!={'word_id','text','normalized','reasons','candidate_start_sec','candidate_end_sec','characters'}:raise DataError('detail structure differs')
    if detail['word_id']!=word['word_id'] or detail['text']!=word['text'] or detail['normalized']!=normalize_word(word['text']):raise DataError('word identity/normalization mismatch')
    reasons=detail['reasons'];chars=detail['characters'];norm=detail['normalized']
    if reasons!=sorted(set(reasons)) or not set(reasons)<=KNOWN:raise DataError('unknown/duplicate original reason')
    start,end=detail['candidate_start_sec'],detail['candidate_end_sec']
    if (start is None)!=(end is None):raise DataError('raw time must be two nulls')
    if chars:
        if norm is None or len(chars)!=len(norm):raise DataError('character count differs')
        if not all(type(v) in (int,float) and math.isfinite(v) for v in (start,end)) or not 0<=start<=duration or not 0<=end<=duration:raise DataError('invalid raw bounds')
        for c in chars:
            if (set(c)!={'geometric_posterior','peak_posterior','occupied_frames'} or type(c['occupied_frames']) is not int or c['occupied_frames']<1
                    or any(type(c[k]) not in (int,float) or not math.isfinite(c[k]) for k in ('geometric_posterior','peak_posterior'))
                    or not 0<=c['geometric_posterior']<=c['peak_posterior']+1e-12 or not c['peak_posterior']<=1):raise DataError('invalid character statistics')
    elif start is not None:raise DataError('raw boundaries without characters')
    expected=score_reasons(chars,.5,.2)
    if norm is None:expected.add('unsupported_word')
    elif not chars:expected.add('no_ctc_path')
    if chars:
        if end<=start:expected.add('outside_original_duration')
        if end-start>POLICY['max_word_seconds']:expected.add('long_word_span')
        if any(c['occupied_frames']*.02>POLICY['max_character_seconds'] for c in chars):expected.add('long_character_occupancy')
    # Internal gaps cannot be reconstructed from aggregate char statistics.
    if 'long_internal_blank' in reasons:expected.add('long_internal_blank')
    if expected!=set(reasons):raise DataError('recomputable baseline gates differ')


def project(timeline,details,arm,version):
    if len(timeline['words'])!=len(details):raise DataError('unequal words/diagnostics')
    out=copy.deepcopy(timeline);out['alignment_version']=version;mask=[];reasons=[]
    for word,detail in zip(out['words'],details,strict=True):
        validate_detail(word,detail,timeline['duration_sec'])
        why=sorted((set(detail['reasons'])-SCORE)|score_reasons(detail['characters'],arm['geo'],arm['peak']))
        passed=not why
        if not detail['reasons'] and not passed:raise DataError('relaxed arm lost original candidate')
        word.update(start_sec=detail['candidate_start_sec'] if passed else None,
                    end_sec=detail['candidate_end_sec'] if passed else None,alignment_status='aligned' if passed else 'failed')
        mask.append(passed);reasons.append(why)
    return out,{'mask':mask,'reasons':reasons,'raw_identity_sha256':canonical_hash(details)}


def source_rows(prediction,details,mask):
    rows=[];cursor=0
    for source_index,chunk in enumerate(prediction['chunks']):
        start,end=chunk['start_sample']/16000,chunk['end_sample']/16000
        for _ in chunk['text'].split():
            d=details[cursor]
            if mask[cursor]:
                a,b=d['candidate_start_sec'],d['candidate_end_sec']
                if b<=start or a>=end:rows.append({'word_id':d['word_id'],'source_index':source_index,'gap':max(start-b,a-end,0.)})
            cursor+=1
    if cursor!=len(details):raise DataError('source/word cursor mismatch')
    return rows


def counts(details,mask,baseline,prediction,arm_reasons=None):
    supported=sum(d['normalized'] is not None for d in details);n=len(details)
    reasons=Counter(r for d in details for r in d['reasons'])
    disjoint=source_rows(prediction,details,mask)
    return {'raw':n,'supported':supported,'unsupported':n-supported,'normalized_characters':sum(len(d['characters']) for d in details),
            'candidates':sum(mask),'candidate_fraction':sum(mask)/n if n else None,'supported_candidate_fraction':sum(mask)/supported if supported else None,
            'retained':sum(a and b for a,b in zip(mask,baseline,strict=True)),
            'new':sum(a and not b for a,b in zip(mask,baseline,strict=True)),'lost':sum(b and not a for a,b in zip(mask,baseline,strict=True)),
            'source_disjoint':disjoint,'baseline_failure_reasons':dict(sorted(reasons.items())),
            'arm_failure_reasons':dict(sorted(Counter(r for why in (arm_reasons if arm_reasons is not None else [d['reasons'] for d in details]) for r in why).items()))}
