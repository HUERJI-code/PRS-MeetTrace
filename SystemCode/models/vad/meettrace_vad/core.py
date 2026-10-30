"""Non-overlapping 20 ms frames; no reference labels enter prediction."""
import math
import wave
import numpy as np

RATE = 16000
FRAME_SAMPLES = 320
POLICY = 'vad-frame-v1: 20ms non-overlap; midpoint reference; partial tail retained; micro frame counts'


def energies(path):
    """Read bounded blocks of PCM16 mono; digital silence is -infinity dBFS."""
    with wave.open(str(path), 'rb') as stream:
        if (stream.getframerate(), stream.getnchannels(), stream.getsampwidth(), stream.getcomptype()) != (RATE, 1, 2, 'NONE'):
            raise ValueError('Expected 16kHz mono PCM16 WAV')
        total = stream.getnframes()
        if not 0 < total <= RATE * 3600:
            raise ValueError('Audio duration outside project limits')
        result = []
        consumed = 0
        while consumed < total:
            count = min(FRAME_SAMPLES * 4096, total - consumed)
            raw = stream.readframes(count)
            if len(raw) != count * 2:
                raise ValueError('Truncated PCM audio')
            samples = np.frombuffer(raw, dtype='<i2').astype(np.float64) / 32768.0
            complete = count // FRAME_SAMPLES * FRAME_SAMPLES
            powers = np.mean(samples[:complete].reshape(-1, FRAME_SAMPLES) ** 2, axis=1)
            if complete < count:
                powers = np.append(powers, np.mean(samples[complete:] ** 2))
            with np.errstate(divide='ignore'):
                result.extend((10 * np.log10(powers)).tolist())
            consumed += count
    return total, np.array(result)


def frame_labels(total, intervals):
    """Half-open source intervals, sampled at each actual frame's midpoint."""
    if not isinstance(total, int) or total <= 0:
        raise ValueError('Positive integer sample count required')
    duration = total / RATE
    previous = 0.0
    checked = []
    for interval in intervals:
        start, end = interval['start_sec'], interval['end_sec']
        if not (math.isfinite(start) and math.isfinite(end) and previous <= start < end <= duration):
            raise ValueError('Reference intervals must be ordered, disjoint and within audio')
        checked.append((start, end))
        previous = end
    starts = np.arange(0, total, FRAME_SAMPLES)
    centers = (starts + np.minimum(starts + FRAME_SAMPLES, total)) / (2 * RATE)
    labels = np.zeros(len(starts), dtype=bool)
    for start, end in checked:
        labels |= (centers >= start) & (centers < end)
    return labels


def predict(dbfs, threshold):
    if not math.isfinite(threshold) or not -120 <= threshold <= 0:
        raise ValueError('Threshold must be finite and in [-120, 0] dBFS')
    values = np.asarray(dbfs, dtype=float)
    if values.ndim != 1 or np.isnan(values).any() or np.isposinf(values).any():
        raise ValueError('Invalid energy frames')
    return values >= threshold


def matches_duration(total, duration):
    """Normalized length agrees with the original-rate duration up to resampling rounding."""
    return abs(total / RATE - duration) <= 0.5 / RATE + 1e-12


def intervals_from_frames(labels, total, duration=None):
    # The rounded 16 kHz length may end up to half a sample after the
    # original-rate duration; public times never exceed that duration.
    values = np.asarray(labels)
    if values.dtype != bool or values.ndim != 1 or len(values) != (total + FRAME_SAMPLES - 1) // FRAME_SAMPLES:
        raise ValueError('Frame labels do not match sample count')
    result, start = [], None
    for index, active in enumerate([*values, False]):
        if active and start is None:
            start = index
        elif not active and start is not None:
            end = min(index * FRAME_SAMPLES, total) / RATE
            result.append({'start_sec': start * FRAME_SAMPLES / RATE,
                           'end_sec': end if duration is None else min(end, duration)})
            start = None
    return result


def score(reference, predicted):
    ref, pred = np.asarray(reference), np.asarray(predicted)
    if ref.ndim != 1 or ref.shape != pred.shape or ref.dtype != bool or pred.dtype != bool:
        raise ValueError('Expected equal-length boolean frame arrays')
    return metrics({'tp': int(np.sum(ref & pred)), 'fp': int(np.sum(~ref & pred)),
                    'fn': int(np.sum(ref & ~pred)), 'tn': int(np.sum(~ref & ~pred))})


def metrics(counts):
    tp, fp, fn = (counts[k] for k in ('tp', 'fp', 'fn'))
    return {**counts, 'precision': tp / (tp + fp) if tp + fp else None,
            'recall': tp / (tp + fn) if tp + fn else None,
            'f1': 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else None}


def aggregate(rows):
    return metrics({key: sum(row[key] for row in rows) for key in ('tp', 'fp', 'fn', 'tn')})
