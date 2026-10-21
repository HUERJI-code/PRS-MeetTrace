"""TranscriptService adapter: WordTimeline + SpeakerTimeline -> validated TranscriptResult."""
import re
from meettrace_contracts import SpeakerTimeline, TranscriptResult, WordTimeline
from ..pipeline.contracts import Context, Recording
from .merge import MergeConfig, attribute, segments

VERSION = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.+-]{0,127}$')


class TranscriptMergeService:
    """Implements pipeline TranscriptService. Keeps word identity, order, text and timing."""

    def __init__(self, config: MergeConfig = MergeConfig(), version: str = 'merge-overlap-v1'):
        if not VERSION.fullmatch(version) or version.startswith('mock-'):
            raise ValueError('invalid or reserved transcript service version')
        self.config, self.version = config, version

    def __call__(self, recording: Recording, words: WordTimeline, speakers: SpeakerTimeline,
                 transcript_revision: int, context: Context) -> TranscriptResult:
        context.check()
        for timeline in (words, speakers):
            if timeline.meeting_id != recording.meeting_id or timeline.duration_sec != recording.duration_sec:
                raise ValueError('timeline belongs to a different recording')
        if words.transcript_revision != transcript_revision:
            raise ValueError('word timeline revision differs from target transcript revision')
        attributions = attribute(words.words, speakers.intervals, self.config)
        context.check()
        return TranscriptResult.model_validate({
            'meeting_id': recording.meeting_id, 'duration_sec': recording.duration_sec,
            'model_version': self.version, 'transcript_revision': transcript_revision,
            'speakers': [s.model_dump() for s in speakers.speakers],
            'segments': segments(words.words, attributions, transcript_revision, self.config)})
