"""Sliding windows inside predicted speech, average-linkage AHC and SpeakerTimeline intervals.

Pure numpy/scipy: no model, no reference labels and no true speaker count. All times stay on
the original recording timeline because windows are cut from the original-offset intervals.
"""
from dataclasses import dataclass
import math
import numpy as np


@dataclass(frozen=True)
class DiarizationConfig:
    threshold: float              # cosine-distance cut for average linkage, selected on dev
    window_sec: float = 1.5
    hop_sec: float = 0.75
    min_window_sec: float = 0.5   # shorter speech gets no embedding of its own
    min_speaker_sec: float = 150.0      # clusters owning less speech merge into the nearest cluster...
    min_speaker_fraction: float = 0.10  # ...capped at this share of windowed speech for short recordings
    review_margin: float = 0.05   # best minus second centroid similarity below this needs review
    attach_gap_sec: float = 1.0   # windowless speech this close to a labelled span inherits it (uncertain)
    bridge_gap_sec: float = 0.0   # predicted-VAD pauses up to this long are joined before windowing
    min_speech_sec: float = 0.0   # joined speech shorter than this is dropped as a likely false alarm

    def __post_init__(self):
        values = (self.threshold, self.window_sec, self.hop_sec, self.min_window_sec, self.min_speaker_sec,
                  self.min_speaker_fraction, self.review_margin, self.attach_gap_sec, self.bridge_gap_sec,
                  self.min_speech_sec)
        if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in values):
            raise ValueError('diarization configuration must be finite numbers')
        if not (0 < self.threshold < 2 and 0 < self.min_window_sec <= self.window_sec
                and 0 < self.hop_sec <= self.window_sec and self.min_speaker_sec >= 0
                and 0 <= self.min_speaker_fraction <= 1
                and self.review_margin >= 0 and self.attach_gap_sec >= 0
                and self.bridge_gap_sec >= 0 and self.min_speech_sec >= 0):
            raise ValueError('invalid diarization configuration')


@dataclass(frozen=True)
class Window:
    start_sec: float
    end_sec: float
    interval: int


def condition(intervals, config):
    """Join short pauses, then drop short leftovers; frame-level VAD output is otherwise too fragmented."""
    joined = []
    for start, end in intervals:
        if joined and start - joined[-1][1] <= config.bridge_gap_sec + 1e-9:
            joined[-1] = (joined[-1][0], max(joined[-1][1], end))
        else:
            joined.append((start, end))
    return [(s, e) for s, e in joined if e - s >= config.min_speech_sec - 1e-9]


def windows(intervals, config):
    """Windows per speech interval; the last window is right-aligned so the tail is covered."""
    result = []
    for index, (start, end) in enumerate(intervals):
        length = end - start
        if length < config.min_window_sec:
            continue
        if length <= config.window_sec:
            result.append(Window(start, end, index))
            continue
        count = int(math.floor((length - config.window_sec) / config.hop_sec + 1e-9)) + 1
        starts = [start + k * config.hop_sec for k in range(count)]
        if starts[-1] + config.window_sec < end - 1e-9:
            starts.append(end - config.window_sec)
        result.extend(Window(s, s + config.window_sec, index) for s in starts)
    return result


def owned_spans(items, intervals):
    """Each window owns the part of its interval nearer its centre than its neighbours' centres."""
    spans = []
    for k, w in enumerate(items):
        lo, hi = intervals[w.interval]
        centre = (w.start_sec + w.end_sec) / 2
        if k > 0 and items[k - 1].interval == w.interval:
            lo = (centre + (items[k - 1].start_sec + items[k - 1].end_sec) / 2) / 2
        if k + 1 < len(items) and items[k + 1].interval == w.interval:
            hi = (centre + (items[k + 1].start_sec + items[k + 1].end_sec) / 2) / 2
        spans.append((lo, hi))
    return spans


def normalize(embeddings):
    embeddings = np.asarray(embeddings, dtype=np.float64)
    norms = np.linalg.norm(embeddings, axis=1, keepdims=True)
    if embeddings.ndim != 2 or not np.all(np.isfinite(embeddings)) or np.any(norms == 0):
        raise ValueError('embeddings must be finite non-zero vectors')
    return embeddings / norms


def ahc(embeddings, threshold):
    from scipy.cluster.hierarchy import fcluster, linkage
    if len(embeddings) == 1:
        return np.zeros(1, dtype=int)
    tree = linkage(embeddings, method='average', metric='cosine')
    return fcluster(tree, t=threshold, criterion='distance') - 1


def centroids(embeddings, labels):
    ids = sorted(set(labels.tolist()))
    return ids, normalize(np.stack([embeddings[labels == i].mean(0) for i in ids]))


def cluster(embeddings, durations, config):
    """Labels plus a needs-review flag per window; speaker count is the number of clusters."""
    embeddings = normalize(embeddings)
    labels = ahc(embeddings, config.threshold)
    # Absolute floor tuned on 18-33 minute meetings; the fraction keeps short uploads from collapsing.
    floor = min(config.min_speaker_sec, config.min_speaker_fraction * float(durations.sum()))
    while True:
        ids, cents = centroids(embeddings, labels)
        owned = {i: durations[labels == i].sum() for i in ids}
        small = min(ids, key=lambda i: (owned[i], i))
        if len(ids) == 1 or owned[small] >= floor:
            break
        keep = [k for k, i in enumerate(ids) if i != small]
        moved = labels == small
        labels[moved] = np.array(ids)[keep][np.argmax(embeddings[moved] @ cents[keep].T, axis=1)]
    # One centroid refinement step: final label is the most similar surviving centroid.
    sims = embeddings @ cents.T
    labels = np.array(ids)[np.argmax(sims, axis=1)]
    if len(ids) > 1:
        top = np.sort(sims, axis=1)
        uncertain = top[:, -1] - top[:, -2] < config.review_margin
    else:
        uncertain = np.zeros(len(labels), dtype=bool)
    return labels, uncertain


def timeline(intervals, items, labels, uncertain, duration_sec, config):
    """(speakers, intervals) in SpeakerTimeline field shape, ordered and merged."""
    spans = [(lo, hi, int(labels[k]), bool(uncertain[k])) for k, (lo, hi) in enumerate(owned_spans(items, intervals))]
    backed = list(spans)
    covered = {w.interval for w in items}
    for index, (start, end) in enumerate(intervals):
        if index in covered:
            continue
        near = [(min(abs(start - s[1]), abs(s[0] - end)), s[2]) for s in backed]
        near = [n for n in near if n[0] <= config.attach_gap_sec]
        spans.append((start, end, min(near)[1] if near else None, True))
    spans.sort(key=lambda s: (s[0], s[1]))
    merged = []
    for lo, hi, label, flag in spans:
        lo, hi = round(max(0.0, lo), 6), round(min(duration_sec, hi), 6)
        if hi <= lo:
            continue
        if merged and merged[-1]['label'] == label and merged[-1]['uncertain'] == flag \
                and abs(merged[-1]['end_sec'] - lo) < 1e-6:
            merged[-1]['end_sec'] = hi
            continue
        merged.append({'start_sec': lo, 'end_sec': hi, 'label': label, 'uncertain': flag})
    # Anonymous labels follow first appearance and are numbered only after merging/rounding.
    order = {}
    for m in merged:
        if m['label'] is not None and m['label'] not in order:
            order[m['label']] = len(order) + 1
    result = []
    for m in merged:
        speaker = None if m['label'] is None else f"spk-{order[m['label']]}"
        result.append({'start_sec': m['start_sec'], 'end_sec': m['end_sec'], 'speaker_id': speaker,
                       'overlap': False, 'uncertain': m['uncertain'],
                       'needs_review': m['uncertain'] or speaker is None})
    speakers = [{'speaker_id': f'spk-{n}', 'label': f'Speaker {n}'} for n in range(1, len(order) + 1)]
    return speakers, result
