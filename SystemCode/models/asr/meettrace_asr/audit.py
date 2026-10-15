"""Reference-assisted offline diagnostics; never an inference/benchmark protocol.

Edit-path attribution is ambiguous for repeated/overlapped speech. Reference times
are upstream forced alignment, and hypothesis tokens have chunk IDs, not times.
"""
import math
import re
import struct
from rapidfuzz.distance import Levenshtein
from .scoring import normalize, reference_text, score


def reference_tokens(reference):
    events = sorted((w['time']['start_sec'], s['agent'], i, w)
                    for s in reference['speakers']
                    for i, w in enumerate(s['words']) if w['lexical'])
    result = []
    for start, agent, index, word in events:
        for part, token in enumerate(normalize(word['text'])):
            result.append({'token': token, 'word_id': word['id'], 'agent': agent,
                           'source_text': word['text'],
                           'source_event_index': index, 'part': part,
                           'start_sec': start, 'end_sec': word['time']['end_sec'],
                           'source': word['provenance']})
    if [t['token'] for t in result] != normalize(reference_text(reference)):
        raise ValueError('per-event normalization differs from frozen full stream')
    return result


def audit(reference, prediction):
    ref = reference_tokens(reference)
    hyp = [{'token': token, 'chunk': c, 'part': i}
           for c, chunk in enumerate(prediction['chunks'])
           for i, token in enumerate(normalize(chunk['text']))]
    if [t['token'] for t in hyp] != normalize(prediction['text']):
        raise ValueError('chunk text differs from whole hypothesis')
    chunks = prediction['chunks']
    cursor = 0
    for chunk in chunks:
        if chunk['start_sample'] != cursor or chunk['end_sample'] <= cursor:
            raise ValueError('chunk coverage has a gap/overlap/empty chunk')
        if chunk['end_sample'] != min(prediction['samples'], cursor + 480000):
            raise ValueError('chunk differs from fixed 30-second partition')
        cursor = chunk['end_sample']
    if cursor != prediction['samples']:
        raise ValueError('chunk coverage differs from recording')
    operations = [{'operation': e.tag, 'reference_index': e.src_pos,
                   'hypothesis_index': e.dest_pos}
                  for e in Levenshtein.editops([t['token'] for t in ref], [t['token'] for t in hyp])]
    for token in ref:
        token['overlap'] = any(other['agent'] != token['agent']
                               and other['start_sec'] < token['end_sec']
                               and other['end_sec'] > token['start_sec'] for other in ref)
        token['boundary_2sec'] = any(abs(token['start_sec'] - c['start_sample'] / 16000) < 2
                                      for c in chunks[1:])
    deleted = {e['reference_index'] for e in operations if e['operation'] == 'delete'}
    rows = []
    for c, chunk in enumerate(chunks):
        indices = [i for i, t in enumerate(ref)
                   if chunk['start_sample'] / 16000 <= t['start_sec'] < chunk['end_sample'] / 16000]
        d = sum(i in deleted for i in indices)
        rows.append({'chunk': c, 'start_sec': chunk['start_sample'] / 16000,
                     'end_sec': chunk['end_sample'] / 16000, 'reference_words': len(indices),
                     'attributed_deletions': d, 'deletion_rate': d / len(indices) if indices else None,
                     'overlap_words': sum(ref[i]['overlap'] for i in indices),
                     'boundary_words': sum(ref[i]['boundary_2sec'] for i in indices),
                     'hypothesis_words': sum(t['chunk'] == c for t in hyp)})
        rows[-1]['independent_start_time_window_score_diagnostic_only'] = score(
            ' '.join(ref[i]['token'] for i in indices), chunk['text'])
    runs = []
    for i in sorted(deleted):
        if not runs or i != runs[-1]['end_reference_index']:
            runs.append({'start_reference_index': i, 'end_reference_index': i + 1})
        else:
            runs[-1]['end_reference_index'] = i + 1
    for run in runs:
        tokens = ref[run['start_reference_index']:run['end_reference_index']]
        run.update(words=len(tokens), start_sec=min(t['start_sec'] for t in tokens),
                   end_sec=max(t['end_sec'] for t in tokens))
    strata = {}
    for name in ('overlap', 'boundary_2sec'):
        for value in (False, True):
            indices = [i for i, t in enumerate(ref) if t[name] == value]
            strata[f'{name}={value}'] = {'reference_words': len(indices),
                                       'attributed_deletions': sum(i in deleted for i in indices)}
    categories = {
        'explicit_uh_um_er_erm_hmm_mm_mhm': lambda t: t['token'] in ('uh', 'um', 'er', 'erm', 'hmm', 'mm', 'mhm'),
        'explicit_yes_yeah_ok_okay_right': lambda t: t['token'] in ('yes', 'yeah', 'ok', 'okay', 'right'),
        'source_with_apostrophe': lambda t: any(c in t['source_text'] for c in ("'", '\u2019')),
        'source_with_digits': lambda t: bool(re.search(r'[0-9]', t['source_text'])),
        'source_multi_normalized_tokens': lambda t: len(normalize(t['source_text'])) > 1,
    }
    for name, predicate in categories.items():
        indices = [i for i, t in enumerate(ref) if predicate(t)]
        strata[name] = {'reference_words': len(indices), 'attributed_deletions': sum(i in deleted for i in indices)}
    return {'reference_tokens': ref, 'hypothesis_tokens': hyp, 'edit_operations': operations,
            'windows': rows, 'deletion_runs': sorted(runs, key=lambda r: (-r['words'], r['start_sec'])),
            'strata': strata, 'score': score(reference_text(reference), prediction['text'])}


def select_cases(result):
    """Predeclared per-meeting: max D window, longest D run window, low-D control.

    Controls require >=30 reference tokens. Stable ties choose earliest chunk.
    Selection is reference-assisted and cannot estimate corpus improvement.
    """
    rows = result['windows']
    choices = [(max(rows, key=lambda r: (r['attributed_deletions'], -r['chunk']))['chunk'], 'max_deletions')]
    if result['deletion_runs']:
        start = result['deletion_runs'][0]['start_sec']
        choices.append((next(r['chunk'] for r in rows if r['start_sec'] <= start < r['end_sec']), 'longest_run'))
    eligible = [r for r in rows if r['reference_words'] >= 30]
    if eligible:
        choices.append((min(eligible, key=lambda r: (r['deletion_rate'], r['chunk']))['chunk'], 'low_deletion_control'))
    selected = {}
    for chunk, reason in choices:
        selected.setdefault(chunk, []).append(reason)
    return [{'chunk': chunk, 'reasons': reasons} for chunk, reasons in selected.items()]


def pcm_statistics(pcm):
    """Signal diagnostics only; RMS cannot establish speech/intelligibility."""
    if not pcm or len(pcm) % 2:
        raise ValueError('nonempty complete PCM16 samples required')
    values = struct.unpack('<' + 'h' * (len(pcm) // 2), pcm)
    rms = math.sqrt(sum(v * v for v in values) / len(values)) / 32768
    return {'frames': len(values), 'pcm_bytes': len(pcm), 'rms': rms,
            'rms_dbfs': 20 * math.log10(rms) if rms else None,
            'peak': max(abs(v) for v in values) / 32768,
            'zero_fraction': sum(v == 0 for v in values) / len(values),
            'clipped_fraction': sum(v in (-32768, 32767) for v in values) / len(values)}
