"""Word-level speaker attribution and segment building: WordTimeline + SpeakerTimeline -> TranscriptResult.

Each aligned word takes the speaker whose intervals overlap it most. Words close to a speaker change
are marked uncertain: on dev, words within 0.25 s of a change were 15% of words but 47% of attribution
errors. Failed words keep text and order with null times and only inherit a speaker when both aligned
neighbours agree. Segments never
split a word or rewrite text; an aligned segment's times are its first/last word times, and failed
words form their own untimed segments so neighbouring speech stays seekable.
"""
from dataclasses import dataclass
import bisect
import math


@dataclass(frozen=True)
class MergeConfig:
    max_gap_sec: float = 1.0        # a longer pause between aligned words starts a new segment
    max_segment_sec: float = 30.0
    max_segment_words: int = 60
    overlap_ratio: float = 0.3      # another speaker covering this share of a word marks overlap
    attach_gap_sec: float = 0.5     # unlabelled word this close to a speaker interval inherits it (uncertain)
    change_review_sec: float = 0.25  # word this close to a speaker change point is uncertain (dev-selected)

    def __post_init__(self):
        values = (self.max_gap_sec, self.max_segment_sec, self.overlap_ratio, self.attach_gap_sec,
                  self.change_review_sec)
        if not all(isinstance(v, (int, float)) and math.isfinite(v) for v in values):
            raise ValueError('merge configuration must be finite numbers')
        if not (self.max_gap_sec > 0 and self.max_segment_sec > 0 and isinstance(self.max_segment_words, int)
                and self.max_segment_words >= 1 and 0 < self.overlap_ratio <= 1 and self.attach_gap_sec >= 0
                and self.change_review_sec >= 0):
            raise ValueError('invalid merge configuration')


@dataclass
class Attribution:
    speaker_id: str | None
    uncertain: bool = False
    overlap: bool = False


def attribute_aligned(word, intervals, config):
    covered = {}
    review = {}
    for i in intervals:
        amount = min(word.end_sec, i.end_sec) - max(word.start_sec, i.start_sec)
        if amount > 0:
            covered[i.speaker_id] = covered.get(i.speaker_id, 0.0) + amount
            review[i.speaker_id] = review.get(i.speaker_id, False) or i.needs_review
    if not covered:
        near = [(max(i.start_sec - word.end_sec, word.start_sec - i.end_sec), i) for i in intervals]
        near = [(gap, i) for gap, i in near if gap <= config.attach_gap_sec]
        if not near:
            return Attribution(None)
        return Attribution(min(near, key=lambda n: n[0])[1].speaker_id, uncertain=True)
    ranked = sorted(covered.items(), key=lambda kv: (-kv[1], kv[0] is None, kv[0] or ''))
    best = ranked[0][0]
    length = word.end_sec - word.start_sec
    overlap = any(sid is not None and sid != best and amount >= config.overlap_ratio * length
                  for sid, amount in ranked[1:])
    return Attribution(best, uncertain=review[best], overlap=overlap)


class IntervalIndex:
    """Intervals sorted by start; candidates are found by bisect within the longest interval span."""

    def __init__(self, intervals, reach):
        self.intervals = sorted(intervals, key=lambda i: (i.start_sec, i.end_sec))
        self.starts = [i.start_sec for i in self.intervals]
        self.span = max((i.end_sec - i.start_sec for i in self.intervals), default=0.0) + reach
        self.reach = reach

    def near(self, start, end):
        lo = bisect.bisect_left(self.starts, start - self.span)
        hi = bisect.bisect_right(self.starts, end + self.reach)
        return self.intervals[lo:hi]


def change_points(intervals):
    """Sorted midpoints between consecutive labelled intervals of different speakers."""
    labelled = sorted((i for i in intervals if i.speaker_id is not None), key=lambda i: (i.start_sec, i.end_sec))
    return [(a.end_sec + b.start_sec) / 2 for a, b in zip(labelled, labelled[1:]) if a.speaker_id != b.speaker_id]


def near_change(word, points, reach):
    """True when a change point lies inside the word or within `reach` seconds of it."""
    k = bisect.bisect_left(points, word.start_sec - reach)
    return k < len(points) and points[k] <= word.end_sec + reach


def attribute(words, intervals, config):
    index = IntervalIndex(intervals, config.attach_gap_sec)
    points = change_points(intervals)
    result = [attribute_aligned(w, index.near(w.start_sec, w.end_sec), config)
              if w.alignment_status == 'aligned' else None for w in words]
    for word, attr in zip(words, result):
        if attr is not None and attr.speaker_id is not None and near_change(word, points, config.change_review_sec):
            attr.uncertain = True
    before, after, last = [None] * len(words), [None] * len(words), None
    for k in range(len(words)):
        before[k] = last
        if result[k] is not None:
            last = k
    last = None
    for k in reversed(range(len(words))):
        after[k] = last
        if result[k] is not None:
            last = k
    for k in range(len(words)):
        if result[k] is not None:
            continue
        sides = [result[a].speaker_id for a in (before[k], after[k]) if a is not None]
        same = len(sides) == 2 and sides[0] == sides[1] and sides[0] is not None
        result[k] = Attribution(sides[0] if same else None, uncertain=True)
    return result


def review_of(attr, word):
    return attr.speaker_id is None or attr.uncertain or attr.overlap or word.alignment_status == 'failed'


def segments(words, attributions, transcript_revision, config):
    groups = []
    for word, attr in zip(words, attributions):
        if groups:
            last_word, last_attr = groups[-1][-1]
            current = groups[-1]
            timed = [w for w, _ in current if w.alignment_status == 'aligned']
            split = (attr.speaker_id != last_attr.speaker_id
                     or word.alignment_status != last_word.alignment_status
                     or review_of(attr, word) != review_of(last_attr, last_word)
                     or len(current) >= config.max_segment_words)
            if not split and word.alignment_status == 'aligned' and timed:
                split = (word.start_sec - timed[-1].end_sec > config.max_gap_sec
                         or word.end_sec - timed[0].start_sec > config.max_segment_sec)
            if not split:
                current.append((word, attr))
                continue
        groups.append([(word, attr)])
    result = []
    for index, group in enumerate(groups, start=1):
        first, last = group[0][0], group[-1][0]
        failed = first.alignment_status == 'failed'
        speaker = group[0][1].speaker_id
        overlap = any(a.overlap for _, a in group)
        uncertain = any(a.uncertain for _, a in group)
        result.append({'segment_id': f'seg-r{transcript_revision}-{index:05d}',
                       'text': ' '.join(w.text for w, _ in group),
                       'start_sec': None if failed else first.start_sec,
                       'end_sec': None if failed else last.end_sec,
                       'alignment_status': 'failed' if failed else 'aligned',
                       'speaker_id': speaker, 'overlap': overlap, 'uncertain': uncertain,
                       'needs_review': failed or speaker is None or overlap or uncertain})
    return result
