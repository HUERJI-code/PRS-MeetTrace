"""Standard CTC Viterbi with checkpointed, bounded-memory traceback.

No acoustic model or reference labels are imported here. Label spans are forced
path candidates; posterior gates do not establish that a word was spoken.
"""
import math
import re
import string
import numpy as np
from meettrace_data.io import DataError
from .config import POLICY


def normalize_word(text):
    text = text.replace('\u2019', "'").replace('\u2018', "'")
    text = text.strip(string.punctuation.replace("'", ''))
    if not re.fullmatch("[A-Za-z]+(?:'[A-Za-z]+)*|'[A-Za-z]+|[A-Za-z]+'", text):
        return None
    return text.upper()


def targets(words, vocab):
    labels, owners, normalized = [], [], []
    for index, word in enumerate(words):
        value = normalize_word(word.text)
        normalized.append(value)
        if value is None:
            continue
        projected = len(labels) + len(value) + bool(labels)
        if 2*projected+1 > POLICY['max_states']:
            raise DataError('CTC target state budget exceeded')
        if labels:
            labels.append(vocab['|'])
            owners.append(None)
        labels.extend(vocab[c] for c in value)
        owners.extend([index] * len(value))
    return np.asarray(labels, dtype=np.int64), owners, normalized


def budget(frames, states, block):
    if type(block) is not int or block < 1:
        raise DataError('invalid CTC checkpoint size')
    cells = frames * states
    # float64 checkpoints + one uint8 traceback block + conservative workspace.
    memory = ((frames + block - 1)//block + 1)*states*8 + min(block, frames)*states + states*80
    if (states > POLICY['max_states'] or cells > POLICY['max_cells']
            or memory > POLICY['max_dp_bytes']):
        raise DataError('CTC state/cell/memory budget exceeded')
    return {'frame_state_cells': cells, 'estimated_dp_bytes': memory, 'states': states, 'frames': frames}


def viterbi(log_probs, labels, context, *, block=512):
    """Return (per-label frame spans/statistics, best score, resource metadata).

    Paths must consume all target labels; repeats require an intervening blank.
    Boundary blank loops consume omitted/silent audio. No star/unknown token is
    added and no posterior is treated as a calibrated correctness probability.
    """
    context.check()
    p = np.asarray(log_probs)
    y = np.asarray(labels)
    if (p.ndim != 2 or p.shape[1] < 2 or p.dtype.kind != 'f'
            or not np.isfinite(p).all() or np.any(p > 1e-5)
            or not np.allclose(np.exp(p.astype(np.float64)).sum(1), 1, atol=1e-4)
            or y.ndim != 1 or y.dtype.kind not in 'iu'
            or np.any(y <= 0) or np.any(y >= p.shape[1])):
        raise DataError('invalid normalized CTC log probabilities/labels')
    frames, count = len(p), len(y)
    resources = budget(frames, 2*count+1, block)
    minimum = count + int(np.sum(y[1:] == y[:-1]))
    if frames < minimum:
        return None, None, resources
    states = np.zeros(2*count+1, dtype=np.int64)
    states[1::2] = y
    skip = np.zeros(len(states), dtype=bool)
    skip[2:] = (states[2:] != 0) & (states[2:] != states[:-2])
    prev = np.full(len(states), -np.inf, dtype=np.float64)
    prev[0] = 0
    checkpoints = []

    def advance(previous, row, trace=None):
        best = previous.copy()
        if trace is not None:
            trace.fill(0)
        choose = previous[:-1] > best[1:]
        best[1:] = np.where(choose, previous[:-1], best[1:])
        if trace is not None:
            trace[1:][choose] = 1
        choose = skip[2:] & (previous[:-2] > best[2:])
        best[2:] = np.where(choose, previous[:-2], best[2:])
        if trace is not None:
            trace[2:][choose] = 2
        best += row[states]
        return best

    for t, row in enumerate(p):
        if t % POLICY['check_every_frames'] == 0:
            context.check()
        if t % block == 0:
            checkpoints.append(prev.copy())
        prev = advance(prev, row)
    terminal = len(states)-1
    if count and prev[terminal-1] > prev[terminal]:
        terminal -= 1
    score = float(prev[terminal])
    if not math.isfinite(score):
        return None, None, resources
    spans = [{'first': None, 'last': None, 'frames': 0, 'log_sum': 0.0, 'peak': 0.0} for _ in y]
    state = terminal
    for b in range(len(checkpoints)-1, -1, -1):
        context.check()
        start, end = b*block, min(frames, (b+1)*block)
        trace = np.empty((end-start, len(states)), dtype=np.uint8)
        previous = checkpoints[b]
        for t in range(start, end):
            if t % POLICY['check_every_frames'] == 0:
                context.check()
            previous = advance(previous, p[t], trace[t-start])
        for t in range(end-1, start-1, -1):
            if t % POLICY['check_every_frames'] == 0:
                context.check()
            if state % 2:
                span = spans[state//2]
                span['first'] = t
                if span['last'] is None:
                    span['last'] = t
                span['frames'] += 1
                value = float(p[t, states[state]])
                span['log_sum'] += value
                span['peak'] = max(span['peak'], math.exp(value))
            state -= int(trace[t-start, state])
    if state != 0 or any(s['first'] is None for s in spans):
        raise DataError('invalid CTC traceback')
    context.check()
    return spans, score, resources


def candidates(words, vocab, log_probs, centers, duration, context, *, block=512):
    labels, owners, normalized = targets(words, vocab)
    centers = np.asarray(centers)
    if (centers.ndim != 1 or len(centers) != len(log_probs)
            or not np.isfinite(centers).all()
            or (len(centers) > 1 and not np.all(np.diff(centers) == POLICY['frame_stride']))):
        raise DataError('invalid CTC frame grid')
    spans, score, resources = viterbi(log_probs, labels, context, block=block)
    diagnostics = []
    for index, word in enumerate(words):
        context.check()
        reason, selected = [], []
        if normalized[index] is None:
            reason.append('unsupported_word')
        elif spans is None:
            reason.append('no_ctc_path')
        else:
            selected = [spans[i] for i, owner in enumerate(owners) if owner == index]
        raw_start = raw_end = None
        char_scores = []
        if selected:
            raw_start = max(0.0, (float(centers[selected[0]['first']])-160)/16000)
            raw_end = min(duration, (float(centers[selected[-1]['last']])+160)/16000)
            if raw_end <= raw_start:
                reason.append('outside_original_duration')
            if raw_end - raw_start > POLICY['max_word_seconds']:
                reason.append('long_word_span')
            for char in selected:
                geometric = math.exp(char['log_sum']/char['frames'])
                char_scores.append({'geometric_posterior': geometric, 'peak_posterior': char['peak'],
                                    'occupied_frames': char['frames']})
                if geometric < POLICY['min_character_geometric_posterior']:
                    reason.append('low_character_posterior')
                if char['peak'] < POLICY['min_character_peak_posterior']:
                    reason.append('low_character_peak')
                if char['frames']*0.02 > POLICY['max_character_seconds']:
                    reason.append('long_character_occupancy')
            if any((b['first']-a['last']-1)*0.02 > POLICY['max_internal_blank_seconds']
                   for a, b in zip(selected, selected[1:])):
                reason.append('long_internal_blank')
        diagnostics.append({'word_id': word.word_id, 'text': word.text,
                            'normalized': normalized[index], 'reasons': sorted(set(reason)),
                            'candidate_start_sec': raw_start, 'candidate_end_sec': raw_end,
                            'characters': char_scores})
    return diagnostics, {'best_path_log_score': score, **resources}
