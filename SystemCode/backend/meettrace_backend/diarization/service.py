"""SpeakerService adapter: predicted speech intervals + embedder -> SpeakerTimeline."""
import re
import wave
from typing import Protocol
import numpy as np
from meettrace_contracts import SpeakerTimeline, SpeechIntervals
from ..pipeline.contracts import Context, Recording
from .clustering import DiarizationConfig, cluster, condition, owned_spans, timeline, windows

VERSION = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.+-]{0,127}$')
RATE = 16000


class Embedder(Protocol):
    def __call__(self, wavs: np.ndarray) -> np.ndarray:
        """float32 [batch, samples] at 16 kHz -> [batch, dim] embeddings."""


def read_pcm(recording: Recording):
    with wave.open(str(recording.normalized_path), 'rb') as audio:
        if (audio.getnchannels(), audio.getframerate(), audio.getsampwidth(), audio.getcomptype()) != (1, RATE, 2, 'NONE'):
            raise ValueError('speaker service requires normalized 16k mono PCM16 WAV')
        if audio.getnframes() != recording.normalized_samples:
            raise ValueError('normalized WAV length differs from recording')
        data = audio.readframes(recording.normalized_samples)
    if len(data) != recording.normalized_samples * 2:
        raise ValueError('truncated normalized WAV')
    return np.frombuffer(data, dtype='<i2')


class SpeakerDiarizationService:
    """Implements pipeline SpeakerService. Never receives reference labels or speaker counts."""

    def __init__(self, embedder: Embedder, config: DiarizationConfig, version: str, batch_size: int = 32):
        if not VERSION.fullmatch(version) or version.startswith('mock-'):
            raise ValueError('invalid or reserved speaker service version')
        if batch_size < 1:
            raise ValueError('batch_size must be positive')
        self.embedder, self.config, self.version, self.batch_size = embedder, config, version, batch_size

    def embed(self, pcm, items, context):
        result = [None] * len(items)
        groups = {}
        for k, w in enumerate(items):
            lo, hi = round(w.start_sec * RATE), round(w.end_sec * RATE)
            groups.setdefault(hi - lo, []).append((k, lo, hi))
        for members in groups.values():
            for b in range(0, len(members), self.batch_size):
                context.check()
                chunk = members[b:b + self.batch_size]
                wavs = np.stack([pcm[lo:hi] for _, lo, hi in chunk]).astype(np.float32) / 32768.0
                out = np.asarray(self.embedder(wavs))
                if out.ndim != 2 or len(out) != len(chunk):
                    raise ValueError('embedder returned an unexpected shape')
                for (k, _, _), vector in zip(chunk, out):
                    result[k] = vector
        return np.stack(result)

    def __call__(self, recording: Recording, speech: SpeechIntervals, context: Context) -> SpeakerTimeline:
        context.check()
        if speech.meeting_id != recording.meeting_id or speech.duration_sec != recording.duration_sec:
            raise ValueError('speech intervals belong to a different recording')
        intervals = condition([(i.start_sec, i.end_sec) for i in speech.intervals], self.config)
        common = {'meeting_id': recording.meeting_id, 'duration_sec': recording.duration_sec,
                  'model_version': self.version}
        if not intervals:
            return SpeakerTimeline(**common, speakers=[], intervals=[])
        items = windows(intervals, self.config)
        if items:
            pcm = read_pcm(recording)
            embeddings = self.embed(pcm, items, context)
            context.check()
            durations = np.array([hi - lo for lo, hi in owned_spans(items, intervals)])
            labels, uncertain = cluster(embeddings, durations, self.config)
        else:
            labels, uncertain = np.zeros(0, dtype=int), np.zeros(0, dtype=bool)
        speakers, spans = timeline(intervals, items, labels, uncertain, recording.duration_sec, self.config)
        return SpeakerTimeline.model_validate({**common, 'speakers': speakers, 'intervals': spans})
