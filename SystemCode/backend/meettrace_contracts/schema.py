"""Reproducibly export JSON Schema; Python validators remain authoritative."""
import json
from pathlib import Path
from . import (AudioRecord, SpeechIntervals, WordTimeline, SpeakerTimeline,
               TranscriptResult, SummaryResult, ProcessingStatus, ExportResult,
               ExportDocument, ErrorResponse, UploadMetadata, AcceptedResponse, MeetingDetail,
               ListRequest, MeetingListResponse, SummaryRetryRequest, ExportRequest)
from .config import PublicConfig
from .health import HealthResponse

MODELS = (AudioRecord, SpeechIntervals, WordTimeline, SpeakerTimeline,
          TranscriptResult, SummaryResult, ProcessingStatus, ExportResult,
          ExportDocument, ErrorResponse, UploadMetadata, AcceptedResponse, MeetingDetail,
          ListRequest, MeetingListResponse, SummaryRetryRequest, ExportRequest, PublicConfig, HealthResponse)

def schemas():
    return {model.__name__: model.model_json_schema() for model in MODELS}

if __name__ == "__main__":
    target = Path(__file__).resolve().parents[2] / "config" / "contracts.schema.json"
    target.write_text(json.dumps(schemas(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
