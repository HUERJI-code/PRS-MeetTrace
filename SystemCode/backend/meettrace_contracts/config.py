"""Validate the committed configuration without creating runtime resources."""
import json
from pathlib import Path
from typing import Literal
from pydantic import Field, model_validator
from . import AudioPolicy, Contract

class Project(Contract):
    name: Literal["MeetTrace"]
    language: Literal["en"]
    mode: Literal["uploaded_recording"]

class ModelSpec(Contract):
    owner: Literal["A", "B", "C"]
    name: str
    development: Literal["fine_tuning", "training"]

class Models(Contract):
    asr: ModelSpec
    speaker: ModelSpec
    vad: ModelSpec

    @model_validator(mode="after")
    def agreed_models(self):
        expected = [(self.asr, "A", "Whisper medium", "fine_tuning"), (self.speaker, "B", "ECAPA-TDNN", "fine_tuning"), (self.vad, "C", "lightweight neural VAD", "training")]
        if any((m.owner, m.name, m.development) != (owner, name, development) for m, owner, name, development in expected):
            raise ValueError("model responsibilities differ from project agreement")
        return self

class Data(Contract):
    dataset: Literal["AMI"]
    local_root: str
    partition_manifest: str | None
    split_unit: Literal["meeting_series"]
    microphone_channel: str | None

class Summary(Contract):
    owner: Literal["C"]
    provider: Literal["external_api"]
    model: str | None
    require_source_segment_ids: Literal[True]

class PublicConfig(Contract):
    contract_version: Literal["1.0.0"]
    result_schema_version: Literal["1.0.0"]
    api_prefix: Literal["/api/v1"]
    project: Project
    models: Models
    audio: AudioPolicy
    data: Data
    summary: Summary
    clustering_threshold: float | None = Field(allow_inf_nan=False)


def load_config(path: str | Path) -> PublicConfig:
    return PublicConfig.model_validate_json(Path(path).read_text(encoding="utf-8-sig"))
