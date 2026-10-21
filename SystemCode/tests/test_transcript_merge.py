"""B transcript merge: synthetic word/speaker timelines checked against the pipeline merge rules."""
import threading
import time
import pytest
from meettrace_backend.pipeline.contracts import Cancelled, Context, Recording
from meettrace_backend.pipeline.runner import Pipeline
from meettrace_backend.transcript import MergeConfig, TranscriptMergeService
from meettrace_contracts import SpeakerTimeline, TranscriptResult, WordTimeline

DURATION = 3600.0


def recording(tmp_path):
    return Recording(meeting_id='m1', duration_sec=DURATION, normalized_path=tmp_path / 'unused.wav',
                     normalized_sha256='0' * 64, normalized_samples=int(DURATION * 16000))


def words(*items, revision=1):
    """items: (text, start, end) with None times meaning failed alignment."""
    return WordTimeline(meeting_id='m1', duration_sec=DURATION, model_version='asr-test', alignment_version='align-test',
                        transcript_revision=revision, words=[
                            {'word_id': f'w{k}', 'text': text, 'start_sec': s, 'end_sec': e,
                             'alignment_status': 'failed' if s is None else 'aligned'}
                            for k, (text, s, e) in enumerate(items)])


def speakers(*items, count=2):
    """items: (speaker_id, start, end) or (speaker_id, start, end, uncertain)."""
    spans = []
    for item in items:
        sid, s, e = item[:3]
        flag = len(item) > 3 and item[3]
        spans.append({'speaker_id': sid, 'start_sec': s, 'end_sec': e, 'uncertain': flag,
                      'needs_review': flag or sid is None})
    return SpeakerTimeline(meeting_id='m1', duration_sec=DURATION, model_version='spk-test',
                           speakers=[{'speaker_id': f'spk-{n}', 'label': f'Speaker {n}'} for n in range(1, count + 1)],
                           intervals=spans)


def context(stop=False):
    event = threading.Event()
    if stop:
        event.set()
    return Context(stop=event, deadline=time.monotonic() + 60)


def merge(tmp_path, w, s, config=MergeConfig(), revision=1):
    result = TranscriptMergeService(config)(recording(tmp_path), w, s, revision, context())
    TranscriptResult.model_validate_json(result.model_dump_json())
    Pipeline._validate_merge(w, s, result)
    return result


def summary(result):
    return [(g.text, g.speaker_id, g.start_sec, g.end_sec, g.needs_review) for g in result.segments]


def test_speaker_change_splits_segments_with_word_times(tmp_path):
    w = words(('hello', 1.0, 1.4), ('there', 1.5, 1.9), ('hi', 2.2, 2.5), ('back', 2.6, 3.0))
    s = speakers(('spk-1', 0.5, 2.0), ('spk-2', 2.0, 3.5))
    result = merge(tmp_path, w, s, MergeConfig(change_review_sec=0.0))
    assert summary(result) == [('hello there', 'spk-1', 1.0, 1.9, False), ('hi back', 'spk-2', 2.2, 3.0, False)]
    assert [g.segment_id for g in result.segments] == ['seg-r1-00001', 'seg-r1-00002']
    assert result.speakers == s.speakers and result.model_version == 'merge-change-v2'


def test_words_near_a_speaker_change_need_review(tmp_path):
    # Change point at 2.0 s: 'there' ends 0.1 s before it, 'hi' starts 0.2 s after it.
    w = words(('hello', 1.0, 1.4), ('there', 1.5, 1.9), ('hi', 2.2, 2.5), ('back', 2.6, 3.0))
    s = speakers(('spk-1', 0.5, 2.0), ('spk-2', 2.0, 3.5))
    result = merge(tmp_path, w, s)
    assert summary(result) == [('hello', 'spk-1', 1.0, 1.4, False), ('there', 'spk-1', 1.5, 1.9, True),
                               ('hi', 'spk-2', 2.2, 2.5, True), ('back', 'spk-2', 2.6, 3.0, False)]
    flagged = [g for g in result.segments if g.needs_review]
    assert all(g.uncertain and not g.overlap for g in flagged)


def test_change_point_sits_midway_across_a_pause(tmp_path):
    # Speaker 1 ends at 2.0, speaker 2 starts at 2.4: the change point is 2.2 s. 'b' and 'c' are
    # 0.42 s from the other speaker's interval edge but within 0.25 s of the midpoint.
    w = words(('a', 1.0, 1.6), ('b', 1.7, 1.98), ('c', 2.42, 2.7), ('d', 3.0, 3.3))
    s = speakers(('spk-1', 0.5, 2.0), ('spk-2', 2.4, 4.5))
    result = merge(tmp_path, w, s)
    assert [(g.text, g.needs_review) for g in result.segments] == [('a', False), ('b', True), ('c', True), ('d', False)]


def test_same_speaker_boundaries_and_unknown_spans_are_not_changes(tmp_path):
    # Interval splits inside one speaker (e.g. an uncertain stretch) and unlabelled gaps are not speaker changes.
    w = words(('one', 1.8, 1.95), ('two', 2.05, 2.3), ('three', 4.0, 4.3))
    s = speakers(('spk-1', 0.5, 2.0), ('spk-1', 2.0, 3.0), (None, 3.0, 3.5), ('spk-1', 3.5, 5.0))
    result = merge(tmp_path, w, s)
    assert [(g.text, g.needs_review) for g in result.segments] == [('one two', False), ('three', False)]


def test_change_review_config_is_validated():
    with pytest.raises(ValueError):
        MergeConfig(change_review_sec=-0.1)
    with pytest.raises(ValueError):
        MergeConfig(change_review_sec=float('nan'))


def test_failed_word_is_isolated_untimed_and_inherits_agreeing_neighbours(tmp_path):
    w = words(('we', 1.0, 1.2), ('should', None, None), ('ship', 1.6, 1.9))
    s = speakers(('spk-1', 0.5, 3.0))
    result = merge(tmp_path, w, s)
    assert summary(result) == [('we', 'spk-1', 1.0, 1.2, False), ('should', 'spk-1', None, None, True),
                               ('ship', 'spk-1', 1.6, 1.9, False)]
    assert result.segments[1].alignment_status == 'failed' and result.segments[1].uncertain


def test_failed_word_between_different_speakers_is_unknown(tmp_path):
    w = words(('yes', 1.0, 1.3), ('maybe', None, None), ('no', 2.5, 2.8))
    s = speakers(('spk-1', 0.5, 2.0), ('spk-2', 2.0, 3.5))
    result = merge(tmp_path, w, s)
    assert result.segments[1].speaker_id is None and result.segments[1].needs_review


def test_overlapping_speakers_mark_overlap_and_review(tmp_path):
    w = words(('okay', 1.0, 1.4), ('right', 1.6, 2.0), ('sure', 3.0, 3.3))
    s = speakers(('spk-1', 0.5, 3.5), ('spk-2', 1.5, 2.1))
    result = merge(tmp_path, w, s)
    flagged = [g for g in result.segments if g.overlap]
    assert [g.text for g in flagged] == ['right'] and flagged[0].needs_review
    assert not result.segments[0].needs_review and not result.segments[-1].needs_review


def test_words_outside_speech_inherit_nearby_speaker_or_stay_unknown(tmp_path):
    w = words(('near', 2.2, 2.4), ('far', 10.0, 10.3))
    s = speakers(('spk-1', 0.5, 2.0), count=1)
    result = merge(tmp_path, w, s)
    assert (result.segments[0].speaker_id, result.segments[0].uncertain) == ('spk-1', True)
    assert result.segments[1].speaker_id is None and result.segments[1].needs_review


def test_uncertain_speaker_interval_splits_reviewed_part(tmp_path):
    w = words(('clear', 1.0, 1.4), ('unclear', 2.1, 2.5), ('clear', 3.1, 3.4))
    s = speakers(('spk-1', 0.5, 2.0), ('spk-1', 2.0, 3.0, True), ('spk-1', 3.0, 4.0), count=1)
    result = merge(tmp_path, w, s)
    assert [g.needs_review for g in result.segments] == [False, True, False]


def test_pause_and_length_caps_split_same_speaker(tmp_path):
    w = words(('a', 1.0, 1.2), ('b', 3.0, 3.2), ('c', 3.3, 3.5), ('d', 3.6, 3.8))
    s = speakers(('spk-1', 0.5, 5.0), count=1)
    assert [g.text for g in merge(tmp_path, w, s).segments] == ['a', 'b c d']
    capped = merge(tmp_path, w, s, MergeConfig(max_segment_words=2))
    assert [g.text for g in capped.segments] == ['a', 'b c', 'd']


def test_long_silence_offset_and_revision_ids(tmp_path):
    w = words(('late', 150.0, 150.4), ('start', 150.5, 151.0), revision=3)
    s = speakers(('spk-1', 149.0, 152.0), count=1)
    result = merge(tmp_path, w, s, revision=3)
    assert summary(result) == [('late start', 'spk-1', 150.0, 151.0, False)]
    assert result.segments[0].segment_id == 'seg-r3-00001' and result.transcript_revision == 3


def test_empty_words_keep_speakers_and_return_no_segments(tmp_path):
    s = speakers(('spk-1', 0.5, 2.0), count=1)
    result = merge(tmp_path, words(), s)
    assert result.segments == [] and result.speakers == s.speakers


def test_all_failed_words_never_get_times(tmp_path):
    w = words(('lost', None, None), ('words', None, None))
    result = merge(tmp_path, w, speakers(count=0))
    assert summary(result) == [('lost words', None, None, None, True)]


def test_large_meeting_is_linear_enough(tmp_path):
    items = [(f'w{k}', k * 0.07, k * 0.07 + 0.05) for k in range(40000)]
    w = words(*items)
    s = speakers(*[(f'spk-{1 + (k % 2)}', k * 10.0, k * 10.0 + 10.0) for k in range(280)])
    start = time.monotonic()
    result = merge(tmp_path, w, s)
    assert time.monotonic() - start < 30
    assert sum(len(g.text.split()) for g in result.segments) == 40000


def test_rejects_mismatches_versions_and_cancellation(tmp_path):
    w = words(('x', 1.0, 1.2))
    s = speakers(('spk-1', 0.5, 2.0), count=1)
    svc = TranscriptMergeService()
    with pytest.raises(ValueError, match='revision'):
        svc(recording(tmp_path), w, s, 2, context())
    other = SpeakerTimeline(meeting_id='m2', duration_sec=DURATION, model_version='spk', speakers=[], intervals=[])
    with pytest.raises(ValueError, match='different recording'):
        svc(recording(tmp_path), w, other, 1, context())
    with pytest.raises(Cancelled):
        svc(recording(tmp_path), w, s, 1, context(stop=True))
    with pytest.raises(ValueError):
        TranscriptMergeService(version='mock-merge')
    with pytest.raises(ValueError):
        MergeConfig(overlap_ratio=0)
