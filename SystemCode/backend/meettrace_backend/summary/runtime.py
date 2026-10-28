"""Application assembly of C's grounded service, without startup network probes."""
import os
import time
import traceback

from ..pipeline.contracts import Cancelled, Context
from ..settings import StartupConfigurationError
from .config import SummaryServiceConfig
from .provider import ChatCompletion
from .service import GroundedSummaryService, SummaryFailure, safe_failure_reason


def inspect_summary_readiness(config, environ=None):
    """Local configuration readiness only; no reachability or quality claim."""
    values = os.environ if environ is None else environ
    if not config.enabled:
        return {'ready': False, 'detail': 'Real summaries are disabled.'}
    key = values.get('MEETTRACE_SUMMARY_API_KEY', '')
    if (not isinstance(key, str) or not key.strip() or key != key.strip()
            or any(ord(char) < 33 or ord(char) > 126 for char in key)):
        return {'ready': False, 'detail': 'Real summary credentials are unavailable.'}
    return {'ready': True, 'detail': 'Real summary configuration is ready; provider reachability has not been tested.'}


def _safe_failure(exc):
    if isinstance(exc, Cancelled):
        failure = Cancelled('Summary cancelled or deadline exceeded.')
    else:
        code = safe_failure_reason(exc) or 'summary_failed'
        failure = SummaryFailure(code)
    if exc.__traceback__ is not None:
        traceback.clear_frames(exc.__traceback__)
    exc.__traceback__ = exc.__cause__ = exc.__context__ = None
    return failure


class BoundedSummaryService:
    def __init__(self, service, config):
        self._service = service
        self.version = service.version = config.version
        self.timeout_seconds = config.timeout_seconds
        self.budgets = config.budget_manifest()

    def __call__(self, transcript, summary_revision, context):
        failure = None
        result = None
        try:
            context.check()
            bounded = Context(context.stop, min(context.deadline, time.monotonic() + self.timeout_seconds))
            result = self._service(transcript, summary_revision, bounded)
            bounded.check()
        except Exception as exc:
            failure = _safe_failure(exc)
        if failure is not None:
            raise failure from None
        return result


def create_summary_service(config, *, environ=None, _transport=None):
    """Read only the key at runtime; endpoint/model/budgets stay frozen in config.

    Secrets are neither accepted by serialization nor included in versions,
    representations, job metadata or startup diagnostics. No call occurs here.
    """
    values = os.environ if environ is None else environ
    if not config.enabled or not inspect_summary_readiness(config, values)['ready']:
        raise StartupConfigurationError('Real summary configuration or credentials are unavailable.')
    failure = None
    result = None
    try:
        completion = ChatCompletion(endpoint=config.endpoint, model=config.model,
                                    api_key=values['MEETTRACE_SUMMARY_API_KEY'], attempts=config.attempts,
                                    max_completion_tokens=config.max_completion_tokens,
                                    reasoning_effort=config.reasoning_effort, transport=_transport)
        grounded = GroundedSummaryService(completion, chunk_bytes=config.chunk_bytes, max_chunks=config.max_chunks)
        result = BoundedSummaryService(grounded, config)
    except Exception as exc:
        failure = _safe_failure(exc)
    if failure is not None:
        raise StartupConfigurationError('Real summary provider could not be configured.') from None
    return result


class DeferredSummaryService:
    """Configure credentials only when the pipeline reaches its summary stage.

    A missing/rotated credential after startup must fail the summary stage after
    the transcript has been published, rather than failing VAD initialization.
    """
    def __init__(self, config):
        self.config = config
        self.version = config.version
        self.timeout_seconds = config.timeout_seconds
        self.budgets = config.budget_manifest()

    def __call__(self, transcript, summary_revision, context):
        failure = None
        result = None
        try:
            context.check()
            service = create_summary_service(self.config)
            result = service(transcript, summary_revision, context)
        except Exception as exc:
            failure = _safe_failure(exc)
        if failure is not None:
            raise failure from None
        return result


def create_deferred_summary_service(config):
    return DeferredSummaryService(config)
