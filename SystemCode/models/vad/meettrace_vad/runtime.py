"""CPU NumPy adapter for the selected tiny CNN; no training/reference dependency."""
import hashlib
import io
import json
from pathlib import Path
import wave
import numpy as np
from meettrace_backend.pipeline.contracts import Recording
from meettrace_contracts import SpeechIntervals
from .core import FRAME_SAMPLES, RATE, intervals_from_frames, matches_duration

LOCK = Path(__file__).resolve().parents[1] / 'model.lock.json'
SHAPES = {'net.0.weight': (32, 40, 5), 'net.0.bias': (32,),
          'net.2.weight': (16, 32, 5), 'net.2.bias': (16,),
          'net.4.weight': (1, 16, 1), 'net.4.bias': (1,), 'mean': (40,), 'std': (40,)}


def load_weights(path, expected_sha256):
    """Load a bounded, hash-identified array bundle without pickle."""
    with Path(path).open('rb') as stream:
        raw = stream.read(1024 * 1024 + 1)
    if len(raw) > 1024 * 1024 or hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise ValueError('VAD model checksum or size mismatch')
    with np.load(io.BytesIO(raw), allow_pickle=False) as data:
        if set(data.files) != set(SHAPES):
            raise ValueError('VAD model arrays mismatch')
        weights = {k: data[k].copy() for k in SHAPES}
    for key, value in weights.items():
        if value.shape != SHAPES[key] or value.dtype != np.float32 or not np.isfinite(value).all():
            raise ValueError('Invalid VAD model array')
        value.flags.writeable = False
    if (weights['std'] < 1e-5).any():
        raise ValueError('Invalid VAD normalization scale')
    return weights


def features(samples):
    """One row per original 320-sample frame; only the final frame is padded."""
    padded = np.pad(samples, (0, (-len(samples)) % FRAME_SAMPLES)).reshape(-1, FRAME_SAMPLES)
    zero = ~np.any(padded != 0, axis=1)
    normalized = padded.astype(np.float32) / 32768
    window = np.hanning(321)[:-1].astype(np.float32)
    hz = np.linspace(0, 8000, 257)
    edges = 700 * (10 ** (np.linspace(0, 2595 * np.log10(1 + 8000 / 700), 42) / 2595) - 1)
    bank = np.array([np.maximum(0, np.minimum((hz - a) / (b - a), (c - hz) / (c - b)))
                     for a, b, c in zip(edges[:-2], edges[1:-1], edges[2:])], dtype=np.float32)
    spectrum = np.fft.rfft(normalized * window, n=512)
    values = np.log(np.maximum((np.abs(spectrum) ** 2 / 512) @ bank.T, 1e-10)).astype(np.float32)
    return values, zero


def probabilities(values, weights, context):
    x = (values - weights['mean']) / weights['std']
    for layer in (0, 2):
        context.check()
        windows = np.lib.stride_tricks.sliding_window_view(np.pad(x, ((2, 2), (0, 0))), 5, axis=0)
        kernel = weights[f'net.{layer}.weight']
        x = windows.reshape(len(x), -1) @ kernel.reshape(len(kernel), -1).T
        x = np.maximum(x + weights[f'net.{layer}.bias'], 0)
    logits = (x @ weights['net.4.weight'][:, :, 0].T + weights['net.4.bias'])[:, 0]
    context.check()
    return 1 / (1 + np.exp(-np.clip(logits, -80, 80)))


class NumpyVadService:
    """Construct through build_service for the pinned production candidate."""
    def __init__(self, weights, version, threshold):
        if not np.isfinite(threshold) or not 0 < threshold < 1:
            raise ValueError('Invalid VAD probability threshold')
        self.weights, self.version, self.threshold = weights, version, threshold

    halo = 4

    def predict_frames(self, values, zero, context):
        prediction = probabilities(values, self.weights, context) >= self.threshold
        prediction[zero] = False
        return prediction

    def __call__(self, recording, context):
        context.check()
        recording = Recording.model_validate_json(recording.model_dump_json())
        total = recording.normalized_samples
        if not 0 < total <= RATE * 3600 or not matches_duration(total, recording.duration_sec):
            raise ValueError('VAD recording duration/sample mismatch')
        # Hash and decode the same open file, not two path lookups.
        with recording.normalized_path.open('rb') as stream:
            digest = hashlib.sha256()
            size = 0
            while True:
                context.check()
                block = stream.read(1024 * 1024)
                if not block:
                    break
                size += len(block)
                if size > 115200044:
                    raise ValueError('VAD audio size exceeded')
                digest.update(block)
            if digest.hexdigest() != recording.normalized_sha256:
                raise ValueError('VAD audio checksum mismatch')
            stream.seek(0)
            with wave.open(stream, 'rb') as wav:
                if (wav.getframerate(), wav.getnchannels(), wav.getsampwidth(), wav.getnframes(), wav.getcomptype()) != (RATE, 1, 2, total, 'NONE'):
                    raise ValueError('VAD requires verified mono PCM16 audio')
                frames = (total + FRAME_SAMPLES - 1) // FRAME_SAMPLES
                labels = np.zeros(frames, dtype=bool)
                for start in range(0, frames, 4096):
                    context.check()
                    end = min(start + 4096, frames)
                    lo, hi = max(0, start - self.halo), min(frames, end + self.halo)
                    count = min(hi * FRAME_SAMPLES, total) - lo * FRAME_SAMPLES
                    wav.setpos(lo * FRAME_SAMPLES)
                    raw = wav.readframes(count)
                    if len(raw) != count * 2:
                        raise ValueError('Truncated VAD audio')
                    values, zero = features(np.frombuffer(raw, dtype='<i2'))
                    prediction = self.predict_frames(values, zero, context)
                    labels[start:end] = prediction[start - lo:end - lo]
        context.check()
        return SpeechIntervals(meeting_id=recording.meeting_id, duration_sec=recording.duration_sec,
                               model_version=self.version,
                               intervals=intervals_from_frames(labels, total, recording.duration_sec))


def build_service(model_path):
    """No download or fallback: missing/wrong bundle fails explicitly."""
    lock = json.loads(LOCK.read_text(encoding='utf-8'))
    return NumpyVadService(load_weights(model_path, lock['sha256']), lock['model_version'], lock['threshold'])
