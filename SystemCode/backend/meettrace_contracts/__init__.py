"""Public wire contracts only: no HTTP server, storage or inference."""
from typing import Annotated, Literal, get_args, get_origin
from pydantic import BaseModel, ConfigDict, Field, model_validator, field_validator

ID = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")]
Text = Annotated[str, Field(min_length=1, max_length=100000)]
Sec = Annotated[float, Field(ge=0, allow_inf_nan=False)]
Revision = Annotated[int, Field(ge=1)]
URL = Annotated[str, Field(pattern=r"^/api/v1/[A-Za-z0-9_/-]+$")]

class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, validate_assignment=True)

    @field_validator("*", mode="before")
    @classmethod
    def reject_blank_text(cls, value, info):
        # Literal compares values (True == 1 == 1.0); enforce actual wire types.
        annotation = cls.model_fields[info.field_name].annotation
        def literal_type(candidate, declared):
            origin = get_origin(declared)
            if origin is Literal:
                if type(candidate) not in {type(v) for v in get_args(declared)}:
                    raise ValueError("literal requires its exact JSON/Python type")
            elif origin is list and isinstance(candidate, list):
                for element in candidate:
                    literal_type(element, get_args(declared)[0])
        literal_type(value, annotation)
        if isinstance(value, str) and not value.strip():
            raise ValueError("text must not be blank")
        return value

class Wire(Contract):
    contract_version: Literal["1.0.0"] = "1.0.0"
    result_schema_version: Literal["1.0.0"] = "1.0.0"

class AudioPolicy(Contract):
    formats: list[Literal["wav", "mp3", "flac", "m4a"]]
    input_channels: list[Literal[1, 2]]
    min_input_sample_rate_hz: Literal[8000] = 8000
    max_input_sample_rate_hz: Literal[96000] = 96000
    sample_rate_hz: Literal[16000] = 16000
    channels: Literal[1] = 1
    channel_policy: Literal["arithmetic_mean"] = "arithmetic_mean"
    max_duration_sec: Literal[3600] = 3600
    max_upload_bytes: Literal[209715200] = 209715200
    time_unit: Literal["seconds"] = "seconds"
    timeline: Literal["original_recording"] = "original_recording"

    @model_validator(mode="after")
    def complete_sets(self):
        if sorted(self.formats) != ["flac", "m4a", "mp3", "wav"] or sorted(self.input_channels) != [1, 2]:
            raise ValueError("all supported formats and input channels must be declared exactly once")
        return self

class Interval(Contract):
    start_sec: Sec
    end_sec: Sec

    @model_validator(mode="after")
    def ordered(self):
        if self.end_sec <= self.start_sec:
            raise ValueError("interval must have end_sec > start_sec")
        return self

class AudioRecord(Wire):
    meeting_id: ID
    title: Annotated[str, Field(min_length=1, max_length=200)]
    original_filename: Annotated[str, Field(min_length=1, max_length=255)]
    format: Literal["wav", "mp3", "flac", "m4a"]
    upload_bytes: Annotated[int, Field(gt=0, le=209715200)]
    duration_sec: Annotated[float, Field(gt=0, le=3600, allow_inf_nan=False)]
    original_sample_rate_hz: Annotated[int, Field(ge=8000, le=96000)]
    original_channels: Literal[1, 2]
    sample_rate_hz: Literal[16000] = 16000
    channels: Literal[1] = 1
    audio_url: URL
    is_demo: bool = False

class Timeline(Wire):
    meeting_id: ID
    duration_sec: Annotated[float, Field(gt=0, le=3600, allow_inf_nan=False)]
    model_version: Text

    def bounds(self, intervals):
        if any(i.end_sec is not None and i.end_sec > self.duration_sec for i in intervals):
            raise ValueError("time exceeds original recording duration")

class SpeechIntervals(Timeline):
    intervals: list[Interval]

    @model_validator(mode="after")
    def validate_intervals(self):
        self.bounds(self.intervals)
        if any(a.end_sec > b.start_sec for a, b in zip(self.intervals, self.intervals[1:])):
            raise ValueError("VAD intervals must be ordered and non-overlapping")
        return self

class TimedText(Contract):
    text: Text
    start_sec: Sec | None
    end_sec: Sec | None
    alignment_status: Literal["aligned", "failed"]

    @model_validator(mode="after")
    def alignment(self):
        if self.alignment_status == "failed":
            if self.start_sec is not None or self.end_sec is not None:
                raise ValueError("failed alignment must have both times null")
        elif self.start_sec is None or self.end_sec is None or self.end_sec <= self.start_sec:
            raise ValueError("aligned word requires a positive finite interval")
        return self

class Word(TimedText):
    word_id: ID

class WordTimeline(Timeline):
    transcript_revision: Revision
    alignment_version: Text
    words: list[Word]

    @model_validator(mode="after")
    def validate_words(self):
        unique([w.word_id for w in self.words])
        self.bounds(self.words)
        ordered_times(self.words)
        return self

class Speaker(Contract):
    speaker_id: ID
    label: Annotated[str, Field(pattern=r"^Speaker [1-9][0-9]*$")]

class SpeakerInterval(Interval):
    speaker_id: ID | None
    overlap: bool = False
    uncertain: bool = False
    needs_review: bool = False

    @model_validator(mode="after")
    def review_unknown(self):
        if (self.speaker_id is None or self.uncertain or self.overlap) and not self.needs_review:
            raise ValueError("unknown, uncertain or overlapping speaker requires review")
        return self

class SpeakerTimeline(Timeline):
    speakers: list[Speaker]
    intervals: list[SpeakerInterval]

    @model_validator(mode="after")
    def validate_speakers(self):
        speaker_refs(self.speakers, self.intervals)
        self.bounds(self.intervals)
        ordered_times(self.intervals)
        return self

class Segment(TimedText):
    segment_id: ID
    speaker_id: ID | None
    overlap: bool = False
    uncertain: bool = False
    needs_review: bool = False

    @model_validator(mode="after")
    def review_unknown(self):
        if (self.speaker_id is None or self.uncertain or self.overlap or self.alignment_status == "failed") and not self.needs_review:
            raise ValueError("unknown, uncertain or overlapping speaker requires review")
        return self

class TranscriptResult(Timeline):
    transcript_revision: Revision
    language: Literal["en"] = "en"
    speakers: list[Speaker]
    segments: list[Segment]

    @model_validator(mode="after")
    def validate_segments(self):
        unique([s.segment_id for s in self.segments])
        speaker_refs(self.speakers, self.segments)
        self.bounds(self.segments)
        ordered_times(self.segments)
        return self

class SummaryItem(Contract):
    item_id: ID
    text: Text
    source_segment_ids: Annotated[list[ID], Field(min_length=1)]

    @model_validator(mode="after")
    def refs_unique(self):
        unique(self.source_segment_ids)
        return self

class ActionItem(SummaryItem):
    owner: Text | None
    due_date: Text | None

class SummaryResult(Wire):
    meeting_id: ID
    transcript_revision: Revision
    summary_revision: Revision
    model_version: Text
    status: Literal["completed"] = "completed"
    key_points: list[SummaryItem]
    decisions: list[SummaryItem]
    action_items: list[ActionItem]

    @model_validator(mode="after")
    def unique_items(self):
        unique([i.item_id for i in self.key_points + self.decisions + self.action_items])
        return self

class ErrorResponse(Wire):
    code: Literal["invalid_request", "unsupported_audio", "upload_too_large", "duration_exceeded", "audio_decode_failed", "meeting_not_found", "result_not_ready", "version_conflict", "processing_failed", "summary_failed", "range_not_satisfiable", "internal_error"]
    message: Text
    details: dict[str, str] | None = None
    request_id: ID | None = None

class ProcessingStatus(Wire):
    meeting_id: ID
    stage: Literal["upload", "audio", "vad", "asr", "alignment", "speaker", "transcript", "summary", "done"]
    status: Literal["queued", "processing", "completed", "partial_success", "failed"]
    summary_status: Literal["not_started", "queued", "processing", "completed", "failed", "stale"]
    transcript_revision: Revision | None
    summary_revision: Revision | None
    progress_percent: Annotated[float, Field(ge=0, le=100, allow_inf_nan=False)] | None = None
    error: ErrorResponse | None = None

    @model_validator(mode="after")
    def consistent(self):
        if self.status in ("failed", "partial_success") and self.error is None:
            raise ValueError("failure requires an error")
        if self.status not in ("failed", "partial_success") and self.error is not None:
            raise ValueError("non-failure must not have an error")
        if self.status == "partial_success" and (self.transcript_revision is None or self.summary_status != "failed" or self.stage != "summary" or self.error.code != "summary_failed"):
            raise ValueError("partial success preserves a transcript after summary failure")
        if self.summary_status == "completed" and (self.transcript_revision is None or self.summary_revision is None):
            raise ValueError("completed summary requires both revisions")
        if self.summary_status != "completed" and self.summary_revision is not None:
            raise ValueError("only a current completed summary exposes summary_revision")
        if self.status == "completed" and (self.stage != "done" or self.transcript_revision is None or self.summary_status != "completed"):
            raise ValueError("completed processing requires transcript and summary")
        return self

class ExportRequest(Contract):
    format: Literal["json", "txt"]
    transcript_revision: Revision
    summary_revision: Revision | None = None

class ExportResult(Wire):
    meeting_id: ID
    transcript_revision: Revision
    summary_revision: Revision | None
    format: Literal["json", "txt"]
    download_url: URL

class SummaryRetryRequest(Contract):
    transcript_revision: Revision

class UploadMetadata(Contract):
    title: Annotated[str, Field(min_length=1, max_length=200)] | None = None
    language: Literal["en"] = "en"

class AcceptedResponse(Wire):
    meeting_id: ID
    status: ProcessingStatus
    status_url: URL

    @model_validator(mode="after")
    def matching_id(self):
        if self.meeting_id != self.status.meeting_id:
            raise ValueError("meeting IDs differ")
        return self

class MeetingDetail(Wire):
    audio: AudioRecord
    processing: ProcessingStatus
    transcript: TranscriptResult | None
    summary: SummaryResult | None

    @model_validator(mode="after")
    def references(self):
        meeting_id = self.audio.meeting_id
        objects = [self.processing, self.transcript, self.summary]
        if any(o is not None and o.meeting_id != meeting_id for o in objects):
            raise ValueError("objects belong to different recordings")
        if (self.transcript is None) != (self.processing.transcript_revision is None):
            raise ValueError("transcript availability differs from status")
        if self.transcript is not None:
            if self.transcript.duration_sec != self.audio.duration_sec or self.transcript.transcript_revision != self.processing.transcript_revision:
                raise ValueError("transcript duration or revision differs")
        if (self.summary is None) != (self.processing.summary_status != "completed"):
            raise ValueError("only current completed summaries may be exposed")
        if self.summary is not None:
            validate_summary(self.transcript, self.summary)
            if self.summary.summary_revision != self.processing.summary_revision:
                raise ValueError("summary revision differs from status")
        return self

class MeetingListItem(Wire):
    meeting_id: ID
    title: Annotated[str, Field(min_length=1, max_length=200)]
    processing: ProcessingStatus

    @model_validator(mode="after")
    def matching(self):
        if self.meeting_id != self.processing.meeting_id:
            raise ValueError("meeting IDs differ")
        return self

class ListRequest(Contract):
    offset: Annotated[int, Field(ge=0)] = 0
    limit: Annotated[int, Field(ge=1, le=100)] = 20

class MeetingListResponse(Wire):
    items: list[MeetingListItem]
    total: Annotated[int, Field(ge=0)]
    offset: Annotated[int, Field(ge=0)]
    limit: Annotated[int, Field(ge=1, le=100)]

    @model_validator(mode="after")
    def page(self):
        unique([i.meeting_id for i in self.items])
        if len(self.items) > self.limit or len(self.items) > max(0, self.total - self.offset):
            raise ValueError("invalid pagination counts")
        return self

def unique(values):
    if len(values) != len(set(values)):
        raise ValueError("IDs or labels must be unique")

def ordered_times(items):
    times = [i.start_sec for i in items if i.start_sec is not None]
    if times != sorted(times):
        raise ValueError("known times must be ordered by start_sec")

def speaker_refs(speakers, items):
    unique([s.speaker_id for s in speakers])
    unique([s.label for s in speakers])
    ids = {s.speaker_id for s in speakers}
    if any(i.speaker_id is not None and i.speaker_id not in ids for i in items):
        raise ValueError("speaker reference is not in this recording")

def validate_summary(transcript: TranscriptResult, summary: SummaryResult):
    """Structural source validation; does not judge whether evidence supports prose."""
    if summary.meeting_id != transcript.meeting_id or summary.transcript_revision != transcript.transcript_revision:
        raise ValueError("summary is not for the current recording/transcript revision")
    ids = {s.segment_id for s in transcript.segments}
    if any(ref not in ids for item in summary.key_points + summary.decisions + summary.action_items for ref in item.source_segment_ids):
        raise ValueError("summary source segment does not exist")

def validate_export(transcript: TranscriptResult, summary: SummaryResult | None, result: ExportResult):
    if result.meeting_id != transcript.meeting_id or result.transcript_revision != transcript.transcript_revision:
        raise ValueError("export transcript revision differs")
    if result.summary_revision is not None:
        if summary is None or result.summary_revision != summary.summary_revision:
            raise ValueError("export summary revision differs")
        validate_summary(transcript, summary)

class ExportDocument(Wire):
    meeting_id: ID
    transcript_revision: Revision
    summary_revision: Revision | None
    is_demo: bool
    transcript: TranscriptResult
    summary: SummaryResult | None

    @model_validator(mode="after")
    def content_versions(self):
        if self.meeting_id != self.transcript.meeting_id or self.transcript_revision != self.transcript.transcript_revision:
            raise ValueError("export document transcript differs")
        if (self.summary is None) != (self.summary_revision is None):
            raise ValueError("export summary availability differs")
        if self.summary is not None:
            validate_summary(self.transcript, self.summary)
            if self.summary_revision != self.summary.summary_revision:
                raise ValueError("export document summary differs")
        return self
