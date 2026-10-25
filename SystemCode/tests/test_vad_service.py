"""Offline adapter behavior with synthetic weights/audio, no model download."""
import hashlib
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path
import numpy as np
import pytest
from meettrace_backend.pipeline.contracts import Recording, Context, Cancelled
from meettrace_vad.runtime import SHAPES, NumpyVadService, load_weights, build_service, features, probabilities


def context():
    return Context(threading.Event(), time.monotonic() + 120)


def weights():
    result = {k: np.zeros(shape, dtype=np.float32) for k, shape in SHAPES.items()}
    result['std'][:] = 1
    result['net.4.bias'][:] = 10
    return result


def recording(tmp_path, samples):
    path = tmp_path / 'audio.wav'
    with wave.open(str(path), 'wb') as wav:
        wav.setparams((1, 2, 16000, 0, 'NONE', 'not compressed'))
        wav.writeframes(np.array(samples, dtype='<i2').tobytes())
    return Recording(meeting_id='synthetic', duration_sec=len(samples) / 16000,
                     normalized_path=path, normalized_samples=len(samples),
                     normalized_sha256=hashlib.sha256(path.read_bytes()).hexdigest())


def test_original_time_short_reply_tail_and_silence(tmp_path):
    service = NumpyVadService(weights(), 'synthetic-test-vad', .15)
    rec = recording(tmp_path, [0] * 3200 + [1] * 321)
    value = service(rec, context())
    assert value.meeting_id == rec.meeting_id and value.model_version == service.version
    assert [(v.start_sec, v.end_sec) for v in value.intervals] == [(.2, 3521 / 16000)]
    rec = recording(tmp_path, [0] * 16000)
    assert service(rec, context()).intervals == []


def test_cancel_and_deadline_before_and_during_work(tmp_path):
    rec = recording(tmp_path, [1] * 320)
    service = NumpyVadService(weights(), 'synthetic-test-vad', .15)
    ctx = context(); ctx.stop.set()
    with pytest.raises(Cancelled):
        service(rec, ctx)
    with pytest.raises(Cancelled):
        service(rec, Context(threading.Event(), time.monotonic() - 1))
    class CancelDuring:
        checks = 0
        def check(self):
            self.checks += 1
            if self.checks == 6:
                raise Cancelled()
    with pytest.raises(Cancelled):
        service(rec, CancelDuring())


def test_reject_wrong_hash_samples_and_truncation(tmp_path):
    rec = recording(tmp_path, [1] * 640)
    service = NumpyVadService(weights(), 'synthetic-test-vad', .15)
    with pytest.raises(ValueError, match='checksum'):
        service(rec.model_copy(update={'normalized_sha256': '0' * 64}), context())
    with pytest.raises(ValueError, match='duration'):
        service(rec.model_copy(update={'normalized_samples': 641}), context())
    path = rec.normalized_path
    path.write_bytes(path.read_bytes()[:-2])
    rec.normalized_sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
    with pytest.raises(ValueError, match='Truncated'):
        service(rec, context())


def test_bundle_validation_and_factory_no_fallback(tmp_path):
    path = tmp_path / 'weights.npz'
    np.savez(path, **weights())
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    loaded = load_weights(path, digest)
    assert not loaded['mean'].flags.writeable
    with pytest.raises(ValueError):
        load_weights(path, '0' * 64)
    with pytest.raises(ValueError):
        build_service(path)
    invalid = weights(); invalid['std'][0] = 0
    np.savez(path, **invalid)
    with pytest.raises(ValueError, match='normalization'):
        load_weights(path, hashlib.sha256(path.read_bytes()).hexdigest())


def test_block_halo_matches_full_recording(tmp_path):
    rng = np.random.default_rng(3)
    samples = rng.integers(-1000, 1000, size=4101 * 320 + 7, dtype=np.int16)
    w = {k: rng.normal(0, .05, size=shape).astype(np.float32) for k, shape in SHAPES.items()}
    w['std'] = np.ones(40, dtype=np.float32)
    rec = recording(tmp_path, samples)
    x, zero = features(samples)
    expected = probabilities(x, w, context()) >= .5
    expected[zero] = False
    value = NumpyVadService(w, 'synthetic-test-vad', .5)(rec, context())
    from meettrace_vad.core import intervals_from_frames
    assert [v.model_dump() for v in value.intervals] == intervals_from_frames(expected, len(samples))


def test_cli_missing_model_is_explicit_failure(tmp_path):
    rec = recording(tmp_path, [0] * 320)
    script = Path(__file__).resolve().parents[1] / 'models/vad/run_inference.py'
    result = subprocess.run([sys.executable, str(script), '--audio', str(rec.normalized_path),
                             '--model', str(tmp_path / 'missing.npz'), '--meeting-id', 'synthetic'],
                            cwd=tmp_path, text=True, capture_output=True)
    assert result.returncode == 2 and not result.stdout
    assert 'Traceback' not in result.stderr
