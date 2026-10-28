"""Nonsecret, immutable configuration for explicitly enabled real summaries."""
from dataclasses import dataclass, fields
import hashlib
import json
import math
import os
from urllib.parse import urlsplit

from ..settings import StartupConfigurationError


@dataclass(frozen=True)
class SummaryServiceConfig:
    enabled: bool = False
    endpoint: str = ''
    model: str = ''
    timeout_seconds: float = 120.0
    attempts: int = 2
    max_completion_tokens: int = 2500
    chunk_bytes: int = 12000
    max_chunks: int = 32
    reasoning_effort: str | None = None

    def __post_init__(self):
        try:
            if type(self.enabled) is not bool:
                raise ValueError('invalid enablement')
            if (type(self.timeout_seconds) not in (int, float) or not math.isfinite(self.timeout_seconds)
                    or not 0 < self.timeout_seconds <= 21600):
                raise ValueError('invalid deadline')
            object.__setattr__(self, 'timeout_seconds', float(self.timeout_seconds))
            bounds = {'attempts': (1, 3), 'max_completion_tokens': (128, 8000),
                      'chunk_bytes': (512, 48000), 'max_chunks': (1, 64)}
            for name, (lower, upper) in bounds.items():
                value = getattr(self, name)
                if type(value) is not int or not lower <= value <= upper:
                    raise ValueError('invalid budget')
            if not isinstance(self.endpoint, str) or not isinstance(self.model, str):
                raise ValueError('invalid provider')
            if self.endpoint:
                url = urlsplit(self.endpoint)
                if (url.scheme != 'https' or not url.hostname or url.username or url.password
                        or url.query or url.fragment or self.endpoint != self.endpoint.strip()
                        or any(ord(char) < 33 for char in self.endpoint)):
                    raise ValueError('invalid endpoint')
                url.port  # Reject invalid ports without exposing the original value.
            if self.model and (self.model != self.model.strip() or len(self.model) > 200
                               or any(ord(char) < 32 for char in self.model)):
                raise ValueError('invalid model')
            if self.enabled and (not self.endpoint or not self.model):
                raise ValueError('missing provider')
            from .provider import REASONING_EFFORTS
            if self.reasoning_effort is not None and self.reasoning_effort not in REASONING_EFFORTS:
                raise ValueError('invalid reasoning effort')
        except (ValueError, TypeError, AttributeError):
            raise StartupConfigurationError('Invalid real summary provider or budget configuration.') from None

    @classmethod
    def from_environment(cls, environ=None, *, enabled=None):
        values = os.environ if environ is None else environ
        try:
            raw = values.get('MEETTRACE_SUMMARY_SERVICES', 'false').lower()
            if raw not in ('true', 'false', '1', '0'):
                raise ValueError('invalid enablement')
            return cls(enabled=raw in ('true', '1') if enabled is None else enabled,
                       endpoint=values.get('MEETTRACE_SUMMARY_ENDPOINT', ''),
                       model=values.get('MEETTRACE_SUMMARY_MODEL', ''),
                       timeout_seconds=float(values.get('MEETTRACE_SUMMARY_TIMEOUT_SECONDS', '120')),
                       attempts=int(values.get('MEETTRACE_SUMMARY_ATTEMPTS', '2')),
                       max_completion_tokens=int(values.get('MEETTRACE_SUMMARY_MAX_COMPLETION_TOKENS', '2500')),
                       chunk_bytes=int(values.get('MEETTRACE_SUMMARY_CHUNK_BYTES', '12000')),
                       max_chunks=int(values.get('MEETTRACE_SUMMARY_MAX_CHUNKS', '32')),
                       reasoning_effort=values.get('MEETTRACE_SUMMARY_REASONING_EFFORT'))
        except (ValueError, TypeError, AttributeError):
            raise StartupConfigurationError('Invalid real summary environment configuration.') from None

    def to_dict(self):
        """Suitable for child argv and job identity; never contains credentials."""
        return {field.name: getattr(self, field.name) for field in fields(self)}

    @classmethod
    def from_dict(cls, data):
        if type(data) is not dict or set(data) != {field.name for field in fields(cls)}:
            raise StartupConfigurationError('Invalid serialized real summary configuration.')
        return cls(**data)

    @property
    def version(self):
        if not self.enabled:
            return 'unconfigured'
        # Constructing C's adapters derives their policy identity without any
        # network request. The placeholder is never used for an actual request.
        from .provider import ChatCompletion
        from .service import GroundedSummaryService
        completion = ChatCompletion(endpoint=self.endpoint, model=self.model, api_key='identity-only-placeholder',
                                    attempts=self.attempts, max_completion_tokens=self.max_completion_tokens,
                                    reasoning_effort=self.reasoning_effort)
        base = GroundedSummaryService(completion, chunk_bytes=self.chunk_bytes, max_chunks=self.max_chunks)
        identity = json.dumps({'service': base.version, 'timeout_seconds': self.timeout_seconds,
                               'policy': 'http-summary-bounded-context-v1'}, sort_keys=True, separators=(',', ':'))
        return 'summary-http-v1-' + hashlib.sha256(identity.encode('utf8')).hexdigest()[:24]

    def budget_manifest(self):
        return {'attempts_per_chunk': self.attempts, 'max_completion_tokens_per_attempt': self.max_completion_tokens,
                'chunk_bytes': self.chunk_bytes, 'max_chunks': self.max_chunks,
                'max_http_attempts': self.attempts * self.max_chunks,
                'max_requested_completion_tokens': self.attempts * self.max_chunks * self.max_completion_tokens,
                'speaker_bytes': 8000, 'max_segment_json_bytes': self.chunk_bytes,
                'max_total_chunk_json_bytes': self.max_chunks * self.chunk_bytes,
                'timeout_seconds': self.timeout_seconds, 'response_bytes_per_attempt': 256000,
                'reasoning_effort': self.reasoning_effort,
                'request_timeout_seconds': 15, 'is_cost_guarantee': False}
