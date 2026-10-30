"""Opt-in frame postprocessing; original model versions and defaults stay frozen."""
from dataclasses import dataclass
import hashlib
import json
import math
import numpy as np
from meettrace_contracts import SpeechIntervals
from .core import FRAME_SAMPLES, RATE, intervals_from_frames, matches_duration


@dataclass(frozen=True)
class Postprocessing:
    median_frames: int = 1
    max_gap_sec: float = 0.0
    min_speech_sec: float = 0.0

    def __post_init__(self):
        if type(self.median_frames) is not int or not 1 <= self.median_frames <= 101 or self.median_frames % 2 != 1:
            raise ValueError('Median window must be odd and within 1..101 frames')
        for value, limit in ((self.max_gap_sec, 1.0), (self.min_speech_sec, 2.0)):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= limit:
                raise ValueError('Invalid postprocessing duration')

    @property
    def enabled(self):
        return self.median_frames > 1 or self.max_gap_sec > 0 or self.min_speech_sec > 0

    def version(self, base):
        if not self.enabled:
            return base
        policy = {'policy': 'median-nearest-fill-internal-drop-v1', 'median_frames': self.median_frames,
                  'max_gap_sec': max(0.0, float(self.max_gap_sec)),
                  'min_speech_sec': max(0.0, float(self.min_speech_sec))}
        digest = hashlib.sha256(json.dumps(policy, sort_keys=True).encode()).hexdigest()[:12]
        return base + '-pp-' + digest


def runs(mask, value=True):
    changes = np.diff(np.r_[False, mask == value, False].astype(np.int8))
    return zip(np.flatnonzero(changes == 1), np.flatnonzero(changes == -1))


def postprocess(labels, total_samples, config):
    """Median with nearest-edge padding, then fill bounded gaps, then drop short runs.

    Gaps <= max_gap_sec are filled only between speech runs. Speech duration uses
    the true last sample; runs strictly shorter than min_speech_sec are removed.
    No extension outside the recording and no in-place mutation of inputs.
    """
    if type(total_samples) is not int or total_samples <= 0:
        raise ValueError('Positive integer sample count required')
    labels = np.asarray(labels)
    if labels.dtype != np.bool_ or labels.ndim != 1 or len(labels) != (total_samples + FRAME_SAMPLES - 1) // FRAME_SAMPLES:
        raise ValueError('Labels must match the original audio frame count')
    out = labels.copy()
    if config.median_frames > 1:
        radius = config.median_frames // 2
        padded = np.pad(out.astype(np.int64), (radius, radius), mode='edge')
        sums = np.r_[0, np.cumsum(padded)]
        out = (sums[config.median_frames:] - sums[:-config.median_frames]) > radius
    if config.max_gap_sec:
        for start, end in runs(out, False):
            if start > 0 and end < len(out) and (end-start)*FRAME_SAMPLES/RATE <= config.max_gap_sec+1e-9:
                out[start:end] = True
    if config.min_speech_sec:
        for start, end in runs(out):
            duration = (min(end*FRAME_SAMPLES, total_samples)-start*FRAME_SAMPLES)/RATE
            if duration < config.min_speech_sec-1e-9:
                out[start:end] = False
    return out


class PostprocessedVadService:
    """Compose with a frame-aligned VAD service; metadata records the new policy."""
    def __init__(self, base, config):
        self.base, self.config = base, config
        self.version = config.version(base.version)

    def __call__(self, recording, context):
        context.check()
        source = self.base(recording, context)
        context.check()
        if not self.config.enabled:
            return source
        total = recording.normalized_samples
        if (source.meeting_id != recording.meeting_id or source.duration_sec != recording.duration_sec
                or not matches_duration(total, source.duration_sec) or source.model_version != self.base.version):
            raise ValueError('VAD source identity mismatch')
        labels = np.zeros((total+FRAME_SAMPLES-1)//FRAME_SAMPLES, dtype=bool)
        for interval in source.intervals:
            start = round(interval.start_sec*RATE)
            # A final interval clamped to the original duration ends at the last sample.
            clamped = interval.end_sec == source.duration_sec
            end = total if clamped else round(interval.end_sec*RATE)
            if (abs(start/RATE-interval.start_sec)>1e-9 or (not clamped and abs(end/RATE-interval.end_sec)>1e-9)
                    or not 0 <= start < end <= total or start % FRAME_SAMPLES
                    or (end != total and end % FRAME_SAMPLES)):
                raise ValueError('Postprocessing requires original frame-aligned intervals')
            labels[start//FRAME_SAMPLES:(end+FRAME_SAMPLES-1)//FRAME_SAMPLES] = True
        result = postprocess(labels, total, self.config)
        context.check()
        return SpeechIntervals(meeting_id=source.meeting_id, duration_sec=source.duration_sec,
            model_version=self.version, intervals=intervals_from_frames(result, total, source.duration_sec))
