"""Additive health contract; existing result DTOs remain at version 1.0.0."""
from typing import Literal
from . import Contract, Text

class CapabilityStatus(Contract):
    state: Literal["ready", "not_ready", "not_implemented"]
    detail: Text

class HealthCapabilities(Contract):
    database: CapabilityStatus
    audio: CapabilityStatus
    vad: CapabilityStatus
    asr: CapabilityStatus
    speaker: CapabilityStatus
    summary: CapabilityStatus

class HealthResponse(Contract):
    contract_version: Literal["1.2.0"] = "1.2.0"
    result_schema_version: Literal["1.2.0"] = "1.2.0"
    service: Literal["MeetTrace"] = "MeetTrace"
    status: Literal["ok"] = "ok"
    backend: Literal["ready"] = "ready"
    # Transcription readiness; summary availability is reported separately.
    processing_ready: bool = False
    capabilities: HealthCapabilities
