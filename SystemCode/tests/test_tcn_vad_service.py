"""TCN integration parity, validation and cooperative cancellation."""
import hashlib
import importlib.util
import threading
import time
from pathlib import Path

import numpy as np
import pytest

torch = pytest.importorskip('torch')
from meettrace_vad.tcn_runtime import build_service, load_weights
from meettrace_vad.runtime import features
from meettrace_vad.postprocessing import Postprocessing, postprocess
from meettrace_vad.core import intervals_from_frames
from meettrace_backend.pipeline.contracts import Context, Cancelled
from test_vad_service import recording, context

ROOT = Path(__file__).resolve().parents[1] / 'models/vad'


@pytest.fixture(scope='module')
def service():
    return build_service()


def test_version_and_candidate_parity_across_block_and_partial_tail(tmp_path, service):
    spec = importlib.util.spec_from_file_location('candidate_parity', ROOT / 'candidates/inference.py')
    candidate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(candidate)
    model, mean, std, meta = candidate.load_candidate('tcn')
    samples = np.random.default_rng(7).integers(-1000, 1000, 4100*320+7, dtype=np.int16)
    rec = recording(tmp_path, samples)
    x, _ = features(samples)
    p = candidate.predict(model, ((x-mean)/std).astype(np.float32), 'tcn')
    labels = postprocess(p >= meta['threshold'], len(samples), Postprocessing(min_speech_sec=.5))
    result = service(rec, context())
    assert result.model_version == service.version == 'vad-tcn-e6-88f1e1f91e5f-pp-18a250677939'
    assert result.meeting_id == rec.meeting_id and result.duration_sec == rec.duration_sec
    assert [i.model_dump() for i in result.intervals] == intervals_from_frames(labels, len(samples))
    assert all(i.end_sec-i.start_sec >= .5-1e-9 for i in result.intervals)


def test_internal_short_filter_silence_and_exact_boundary(tmp_path, service, monkeypatch):
    rec = recording(tmp_path, np.zeros(16000, dtype=np.int16))
    assert service(rec, context()).intervals == []
    # Deterministic frame predictions isolate the fixed service policy.
    mask = np.r_[np.ones(24, bool), False, np.ones(25, bool)]
    monkeypatch.setattr(service.base, 'predict_frames', lambda values, zero, ctx: mask)
    result = service(rec, context())
    assert [(i.start_sec, i.end_sec) for i in result.intervals] == [(.5, 1.0)]


@pytest.mark.parametrize('original', [44099, 44101])
def test_resampled_length_within_half_sample_keeps_original_duration(tmp_path, service, monkeypatch, original):
    # 44.1 kHz uploads keep the original-rate duration; the rounded 16 kHz
    # length (16000 samples here) ends just after or just before it.
    rec = recording(tmp_path, np.ones(16000, dtype=np.int16))
    rec = rec.model_copy(update={'duration_sec': original / 44100})
    monkeypatch.setattr(service.base, 'predict_frames', lambda values, zero, ctx: np.ones(len(values), bool))
    result = service(rec, context())
    assert result.duration_sec == rec.duration_sec
    assert [(i.start_sec, i.end_sec) for i in result.intervals] == [(0.0, min(1.0, rec.duration_sec))]
    with pytest.raises(ValueError, match='duration'):
        service(rec.model_copy(update={'duration_sec': 16001 / 16000}), context())


def test_cancel_timeout_and_cancel_after_model(tmp_path, service, monkeypatch):
    rec = recording(tmp_path, [1]*16000)
    stop = threading.Event(); stop.set()
    for ctx in (Context(stop, time.monotonic()+120), Context(threading.Event(), time.monotonic()-1)):
        with pytest.raises(Cancelled):
            service(rec, ctx)
    ctx = context()
    original = service.base.model.forward
    def cancel_forward(x):
        out = original(x)
        ctx.stop.set()
        return out
    monkeypatch.setattr(service.base.model, 'forward', cancel_forward)
    with pytest.raises(Cancelled):
        service(rec, ctx)


def test_bad_audio_and_missing_or_corrupt_weights(tmp_path, service):
    rec = recording(tmp_path, [1]*640)
    with pytest.raises(ValueError, match='checksum'):
        service(rec.model_copy(update={'normalized_sha256':'0'*64}), context())
    with pytest.raises(ValueError, match='duration'):
        service(rec.model_copy(update={'normalized_samples':641}), context())
    rec.normalized_path.write_bytes(rec.normalized_path.read_bytes()[:-2])
    rec.normalized_sha256 = hashlib.sha256(rec.normalized_path.read_bytes()).hexdigest()
    with pytest.raises(ValueError, match='Truncated'):
        service(rec, context())
    with pytest.raises(FileNotFoundError):
        build_service(tmp_path/'missing.npz')
    bad = tmp_path/'bad.npz'; bad.write_bytes(b'bad')
    with pytest.raises(ValueError, match='checksum'):
        build_service(bad)
    with np.load(ROOT/'candidates/tcn.npz', allow_pickle=False) as bundle:
        arrays = {k:bundle[k].copy() for k in bundle.files}
    arrays['std'][0] = 0
    np.savez(bad, **arrays)
    with pytest.raises(ValueError, match='normalization'):
        load_weights(bad, hashlib.sha256(bad.read_bytes()).hexdigest())
    arrays['std'] = np.ones(39, np.float32)
    np.savez(bad, **arrays)
    with pytest.raises(ValueError, match='array'):
        load_weights(bad, hashlib.sha256(bad.read_bytes()).hexdigest())
