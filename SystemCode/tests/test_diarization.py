"""B speaker service: original synthetic tones and a spectral fake embedder; no model or AMI data."""
import hashlib
import threading
import time
import wave
import numpy as np
import pytest
from meettrace_backend.diarization import DiarizationConfig, SpeakerDiarizationService
from meettrace_backend.diarization.clustering import condition, owned_spans, windows
from meettrace_backend.pipeline.contracts import Cancelled, Context, Recording
from meettrace_contracts import SpeakerTimeline, SpeechIntervals

RATE = 16000
CONFIG = DiarizationConfig(threshold=0.5, min_speaker_sec=1.0)


def spectral(wavs):
    """Band energies: tones at different pitches give clearly separated directions."""
    spectrum = np.abs(np.fft.rfft(wavs, n=4096, axis=1))
    bands = np.stack([spectrum[:, i * 64:(i + 1) * 64].sum(1) for i in range(16)], axis=1)
    return bands + 1e-6


def recording(tmp_path, duration, tones):
    """tones: [(start, end, freq)] on the original timeline; elsewhere silence."""
    signal = np.zeros(round(duration * RATE), dtype=np.float64)
    t = np.arange(len(signal)) / RATE
    for start, end, freq in tones:
        mask = (t >= start) & (t < end)
        signal[mask] = 0.5 * np.sin(2 * np.pi * freq * t[mask])
    pcm = (signal * 32767).astype('<i2')
    path = tmp_path / 'normalized.wav'
    with wave.open(str(path), 'wb') as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(RATE)
        audio.writeframes(pcm.tobytes())
    return Recording(meeting_id='m1', duration_sec=duration, normalized_path=path,
                     normalized_sha256=hashlib.sha256(path.read_bytes()).hexdigest(), normalized_samples=len(pcm))


def speech(rec, intervals):
    return SpeechIntervals(meeting_id=rec.meeting_id, duration_sec=rec.duration_sec, model_version='vad-test',
                           intervals=[{'start_sec': s, 'end_sec': e} for s, e in intervals])


def context(stop=False, seconds=60):
    event = threading.Event()
    if stop:
        event.set()
    return Context(stop=event, deadline=time.monotonic() + seconds)


def service(config=CONFIG, embedder=spectral):
    return SpeakerDiarizationService(embedder, config, 'ecapa-test-ahc0.5')


def test_windows_cover_tail_and_skip_short_speech():
    items = windows([(0.0, 0.3), (1.0, 2.2), (10.0, 14.0)], CONFIG)
    assert all(w.interval != 0 for w in items)
    assert [(w.start_sec, w.end_sec) for w in items if w.interval == 1] == [(1.0, 2.2)]
    tail = [w for w in items if w.interval == 2]
    assert tail[0].start_sec == 10.0 and tail[-1].end_sec == pytest.approx(14.0)
    assert all(w.end_sec - w.start_sec == pytest.approx(1.5) for w in tail)


def test_owned_spans_partition_each_interval():
    intervals = [(1.0, 2.2), (10.0, 14.0)]
    items = windows(intervals, CONFIG)
    spans = owned_spans(items, intervals)
    for index, (start, end) in enumerate(intervals):
        mine = [s for s, w in zip(spans, items) if w.interval == index]
        assert mine[0][0] == start and mine[-1][1] == end
        assert all(a[1] == pytest.approx(b[0]) for a, b in zip(mine, mine[1:]))


def test_two_speakers_original_timeline_and_anonymous_labels(tmp_path):
    rec = recording(tmp_path, 30.0, [(2, 8, 300), (8, 14, 1500), (20, 26, 300)])
    result = service()(rec, speech(rec, [(2, 14), (20, 26)]), context())
    SpeakerTimeline.model_validate_json(result.model_dump_json())
    assert result.model_version == 'ecapa-test-ahc0.5'
    assert [s.label for s in result.speakers] == ['Speaker 1', 'Speaker 2']
    first = [i for i in result.intervals if i.speaker_id == 'spk-1']
    second = [i for i in result.intervals if i.speaker_id == 'spk-2']
    assert first[0].start_sec == 2 and any(i.start_sec >= 20 for i in first)
    change = min(i.start_sec for i in second)
    assert abs(change - 8) <= CONFIG.hop_sec
    assert all(i.start_sec >= 2 and i.end_sec <= 26 and not (14 < i.start_sec < 20) for i in result.intervals)
    assert all(a.end_sec <= b.start_sec for a, b in zip(result.intervals, result.intervals[1:]))


def test_speech_after_long_silence_keeps_original_offset(tmp_path):
    rec = recording(tmp_path, 110.0, [(100, 106, 600)])
    result = service()(rec, speech(rec, [(100, 106)]), context())
    assert len(result.speakers) == 1
    assert result.intervals[0].start_sec == 100 and result.intervals[-1].end_sec == 106
    assert not any(i.needs_review for i in result.intervals)


def test_no_speech_returns_empty_timeline_without_reading_audio(tmp_path):
    rec = recording(tmp_path, 5.0, [])
    rec.normalized_path.unlink()
    result = service()(rec, speech(rec, []), context())
    assert result.speakers == [] and result.intervals == []


def test_isolated_short_reply_is_unknown_and_needs_review(tmp_path):
    rec = recording(tmp_path, 10.0, [(4.0, 4.3, 300)])
    result = service()(rec, speech(rec, [(4.0, 4.3)]), context())
    assert result.speakers == []
    assert [(i.speaker_id, i.needs_review) for i in result.intervals] == [(None, True)]


def test_short_reply_near_speaker_inherits_label_with_review(tmp_path):
    rec = recording(tmp_path, 20.0, [(2, 8, 300), (8.5, 8.8, 300)])
    result = service()(rec, speech(rec, [(2, 8), (8.5, 8.8)]), context())
    reply = result.intervals[-1]
    assert (reply.start_sec, reply.end_sec) == (8.5, 8.8)
    assert reply.speaker_id == 'spk-1' and reply.uncertain and reply.needs_review


def test_condition_bridges_short_pauses_and_drops_short_leftovers():
    raw = [(1.0, 1.4), (1.6, 2.0), (2.1, 2.3), (5.0, 5.1), (8.0, 9.0)]
    assert condition(raw, CONFIG) == raw
    assert condition(raw, DiarizationConfig(threshold=0.5, bridge_gap_sec=0.2, min_speech_sec=0.3)) == [(1.0, 2.3), (8.0, 9.0)]


def test_fragmented_vad_is_bridged_into_one_speaker_span(tmp_path):
    rec = recording(tmp_path, 10.0, [(1, 7, 300)])
    pieces = [(1 + k * 0.4, 1.3 + k * 0.4) for k in range(15)]
    raw = service()(rec, speech(rec, pieces), context())
    assert raw.speakers == [] and all(i.speaker_id is None for i in raw.intervals)
    bridged = service(DiarizationConfig(threshold=0.5, min_speaker_sec=1.0, bridge_gap_sec=0.2))(rec, speech(rec, pieces), context())
    assert [(i.start_sec, i.end_sec, i.speaker_id) for i in bridged.intervals] == [(1.0, 6.9, 'spk-1')]


def test_tiny_cluster_merges_into_nearest_speaker(tmp_path):
    tones = [(0, 8, 300), (8, 16, 1500), (16, 17.5, 3000)]
    rec = recording(tmp_path, 20.0, tones)
    loose = service(DiarizationConfig(threshold=0.5, min_speaker_sec=0.0))(rec, speech(rec, [(0, 17.5)]), context())
    strict = service(DiarizationConfig(threshold=0.5, min_speaker_sec=3.0))(rec, speech(rec, [(0, 17.5)]), context())
    assert len(loose.speakers) == 3 and len(strict.speakers) == 2


def test_short_recording_keeps_speakers_below_absolute_floor(tmp_path):
    tones = [(0, 15, 300), (15, 30, 900), (30, 45, 1800), (45, 60, 3500)]
    rec = recording(tmp_path, 60.0, tones)
    relative = service(DiarizationConfig(threshold=0.5))(rec, speech(rec, [(0, 60)]), context())
    absolute = service(DiarizationConfig(threshold=0.5, min_speaker_fraction=1.0))(rec, speech(rec, [(0, 60)]), context())
    assert len(relative.speakers) == 4
    assert len(absolute.speakers) == 1


def test_cancellation_and_deadline_are_cooperative(tmp_path):
    rec = recording(tmp_path, 10.0, [(0, 6, 300)])
    with pytest.raises(Cancelled):
        service()(rec, speech(rec, [(0, 6)]), context(stop=True))
    with pytest.raises(Cancelled):
        service()(rec, speech(rec, [(0, 6)]), context(seconds=-1))


def test_rejects_bad_versions_config_embedder_and_foreign_speech(tmp_path):
    with pytest.raises(ValueError):
        SpeakerDiarizationService(spectral, CONFIG, 'mock-speaker')
    with pytest.raises(ValueError):
        DiarizationConfig(threshold=float('nan'))
    with pytest.raises(ValueError):
        DiarizationConfig(threshold=0.5, hop_sec=2.0)
    with pytest.raises(ValueError):
        DiarizationConfig(threshold=0.5, min_speaker_fraction=1.5)
    rec = recording(tmp_path, 10.0, [(0, 6, 300)])
    with pytest.raises(ValueError, match='shape'):
        service(embedder=lambda w: np.ones((1, 4)))(rec, speech(rec, [(0, 6)]), context())
    other = SpeechIntervals(meeting_id='m2', duration_sec=10.0, model_version='vad-test', intervals=[])
    with pytest.raises(ValueError, match='different recording'):
        service()(rec, other, context())


def test_truncated_or_mismatched_audio_fails(tmp_path):
    rec = recording(tmp_path, 10.0, [(0, 6, 300)])
    longer = rec.model_copy(update={'normalized_samples': rec.normalized_samples + 1})
    with pytest.raises(ValueError, match='length'):
        service()(longer, speech(rec, [(0, 6)]), context())


def test_speaker_lock_freezes_valid_selection_without_torch():
    from meettrace_speaker.embedder import load_lock, selected_config
    config, version = selected_config()
    lock = load_lock()
    assert config == DiarizationConfig(**lock['diarization'])
    assert len(lock['fine_tuned']['sha256']) == 64 and not lock['fine_tuned']['local_path'].startswith('/')
    assert lock['local_dir'].startswith('Dataset/') and lock['fine_tuned']['local_path'].startswith('Dataset/')
    SpeakerDiarizationService(spectral, config, version)
