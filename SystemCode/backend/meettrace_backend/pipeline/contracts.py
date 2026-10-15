"""Internal adapter contracts. Inputs contain predictions, never reference labels."""
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal, Protocol
import threading
import time
from pydantic import Field
from meettrace_contracts import (Contract, ID, Text, SpeechIntervals,
    WordTimeline, SpeakerTimeline, TranscriptResult, SummaryResult)

Version = Annotated[str, Field(pattern=r'^[A-Za-z0-9][A-Za-z0-9_.+-]{0,127}$')]


class Versions(Contract):
    vad: Version
    asr: Version
    alignment: Version
    speaker: Version
    transcript: Version
    summary: Version


class Recording(Contract):
    meeting_id: ID
    duration_sec: Annotated[float, Field(gt=0, le=3600, allow_inf_nan=False)]
    normalized_path: Path
    normalized_sha256: Annotated[str, Field(pattern=r'^[a-f0-9]{64}$')]
    normalized_samples: Annotated[int, Field(gt=0)]
    sample_rate_hz: Literal[16000] = 16000
    channels: Literal[1] = 1
    subtype: Literal['PCM16'] = 'PCM16'
    timeline: Literal['original_recording'] = 'original_recording'
    offset_sec: Literal[0.0] = 0.0


class RecognizedWord(Contract):
    word_id: ID
    text: Text


class Recognition(Contract):
    meeting_id: ID
    duration_sec: Annotated[float, Field(gt=0, le=3600, allow_inf_nan=False)]
    model_version: Version
    words: list[RecognizedWord]


class Cancelled(RuntimeError):
    """Cooperative cancellation; adapters must regularly call context.check()."""


@dataclass(frozen=True)
class Context:
    stop: threading.Event
    deadline: float

    def check(self):
        if self.stop.is_set() or time.monotonic() >= self.deadline:
            raise Cancelled('Processing cancelled or deadline exceeded.')


class VadService(Protocol):
    def __call__(self, recording: Recording, context: Context) -> SpeechIntervals: ...


class AsrService(Protocol):
    def __call__(self, recording: Recording, speech: SpeechIntervals, context: Context) -> Recognition: ...


class AlignmentService(Protocol):
    def __call__(self, recording: Recording, speech: SpeechIntervals, recognition: Recognition,
                 transcript_revision: int, context: Context) -> WordTimeline: ...


class SpeakerService(Protocol):
    def __call__(self, recording: Recording, speech: SpeechIntervals, context: Context) -> SpeakerTimeline: ...


class TranscriptService(Protocol):
    def __call__(self, recording: Recording, words: WordTimeline, speakers: SpeakerTimeline,
                 transcript_revision: int, context: Context) -> TranscriptResult: ...


class SummaryService(Protocol):
    def __call__(self, transcript: TranscriptResult, summary_revision: int, context: Context) -> SummaryResult: ...


@dataclass(frozen=True)
class Services:
    versions: Versions
    vad: VadService
    asr: AsrService
    alignment: AlignmentService
    speaker: SpeakerService
    transcript: TranscriptService
    summary: SummaryService
    demo: bool = False

    def __post_init__(self):
        versions = Versions.model_validate_json(self.versions.model_dump_json())
        # Mock versions are reserved and cannot be passed off as production adapters.
        flags = [v.startswith('mock-') for v in versions.model_dump().values()]
        if (self.demo and not all(flags)) or (not self.demo and any(flags)):
            raise ValueError('Mock adapters require explicit demo provenance and versions.')
