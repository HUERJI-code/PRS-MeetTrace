"""Summary application configuration and bounded C assembly, entirely offline."""
from dataclasses import FrozenInstanceError, replace
import json
import threading
import time

import httpx
import pytest

from meettrace_backend.pipeline.contracts import Cancelled, Context
from meettrace_backend.settings import StartupConfigurationError
from meettrace_backend.summary.config import SummaryServiceConfig
from meettrace_backend.summary.runtime import (BoundedSummaryService, create_summary_service,
                                               create_deferred_summary_service, inspect_summary_readiness)
from meettrace_backend.summary.service import SummaryFailure
from test_summary_service import envelope, item, output, transcript


ENDPOINT = 'https://example.invalid/v1/chat/completions'
KEY = 'not-a-real-runtime-key'


def config(**changes):
    return SummaryServiceConfig(enabled=True, endpoint=ENDPOINT, model='configured-model-v1', **changes)


def context(seconds=120):
    return Context(threading.Event(), time.monotonic() + seconds)


def test_frozen_serialization_excludes_secret_and_rejects_secret_field():
    cfg = config()
    assert SummaryServiceConfig.from_dict(json.loads(json.dumps(cfg.to_dict()))) == cfg
    with pytest.raises(FrozenInstanceError):
        cfg.model = 'different'
    data = cfg.to_dict()
    assert KEY not in json.dumps(data) and 'api_key' not in data
    with pytest.raises(StartupConfigurationError):
        SummaryServiceConfig.from_dict({**data, 'api_key': KEY})


def test_existing_c_budgets_preserved_and_manifest_explicit():
    cfg = config()
    assert (cfg.timeout_seconds, cfg.attempts, cfg.max_completion_tokens, cfg.chunk_bytes, cfg.max_chunks) == (120, 2, 2500, 12000, 32)
    manifest = cfg.budget_manifest()
    assert manifest['max_http_attempts'] == 64
    assert manifest['max_requested_completion_tokens'] == 160000
    assert not manifest['is_cost_guarantee']


@pytest.mark.parametrize('changes', [
    {'enabled': 1}, {'endpoint': ''}, {'model': ''}, {'endpoint': 'http://example.invalid/path'},
    {'endpoint': 'https://user:password@example.invalid/path'}, {'endpoint': ENDPOINT + '?key=private'},
    {'endpoint': ENDPOINT + '#private'}, {'endpoint': 'https://example.invalid:bad/path'},
    {'endpoint': ENDPOINT + '\n'}, {'model': ' configured-model'}, {'model': 'x' * 201},
    {'attempts': 0}, {'attempts': 4}, {'attempts': True}, {'max_completion_tokens': 127},
    {'max_completion_tokens': 8001}, {'chunk_bytes': 511}, {'chunk_bytes': 48001},
    {'max_chunks': 0}, {'max_chunks': 65}, {'timeout_seconds': 0},
    {'timeout_seconds': float('nan')}, {'timeout_seconds': 21601}, {'timeout_seconds': True},
    {'reasoning_effort': 'unsupported'}, {'reasoning_effort': ''}, {'reasoning_effort': True},
])
def test_bad_configuration_is_safe(changes):
    values = config().to_dict()
    values.update(changes)
    with pytest.raises(StartupConfigurationError) as error:
        SummaryServiceConfig(**values)
    assert 'private' not in str(error.value) and 'password' not in str(error.value)


def test_enablement_is_independent_and_environment_is_nonsecret():
    assert not SummaryServiceConfig.from_environment({}).enabled
    values = {'MEETTRACE_SUMMARY_SERVICES': 'true', 'MEETTRACE_SUMMARY_ENDPOINT': ENDPOINT,
              'MEETTRACE_SUMMARY_MODEL': 'model-from-env', 'MEETTRACE_SUMMARY_API_KEY': KEY,
              'MEETTRACE_SUMMARY_TIMEOUT_SECONDS': '300', 'MEETTRACE_SUMMARY_ATTEMPTS': '3',
              'MEETTRACE_SUMMARY_MAX_COMPLETION_TOKENS': '8000', 'MEETTRACE_SUMMARY_CHUNK_BYTES': '48000',
              'MEETTRACE_SUMMARY_MAX_CHUNKS': '64'}
    cfg = SummaryServiceConfig.from_environment(values)
    assert cfg.enabled and cfg.timeout_seconds == 300 and cfg.attempts == 3
    assert KEY not in repr(cfg) + json.dumps(cfg.to_dict())
    assert not SummaryServiceConfig.from_environment(values, enabled=False).enabled
    with pytest.raises(StartupConfigurationError):
        SummaryServiceConfig.from_environment({'MEETTRACE_SUMMARY_SERVICES': 'true'})


@pytest.mark.parametrize('field,value', [('model', 'other-model'), ('endpoint', ENDPOINT + '/other'),
                                       ('timeout_seconds', 121), ('attempts', 3), ('max_completion_tokens', 2600),
                                       ('chunk_bytes', 13000), ('max_chunks', 33), ('reasoning_effort', 'none')])
def test_semantic_configuration_changes_version(field, value):
    assert replace(config(), **{field: value}).version != config().version
    assert SummaryServiceConfig().version == 'unconfigured'


def test_key_rotation_does_not_change_identity_or_serialization():
    cfg = config()
    before = cfg.version
    first = create_summary_service(cfg, environ={'MEETTRACE_SUMMARY_API_KEY': KEY})
    second = create_summary_service(cfg, environ={'MEETTRACE_SUMMARY_API_KEY': KEY + '-rotated'})
    assert first.version == second.version == before
    assert KEY not in json.dumps(cfg.to_dict()) + repr(cfg) + repr(first)


def test_reasoning_effort_is_explicit_frozen_and_forwarded():
    values = {'MEETTRACE_SUMMARY_SERVICES': 'true', 'MEETTRACE_SUMMARY_ENDPOINT': ENDPOINT,
              'MEETTRACE_SUMMARY_MODEL': 'gpt-6-luna', 'MEETTRACE_SUMMARY_REASONING_EFFORT': 'none'}
    cfg = SummaryServiceConfig.from_environment(values)
    assert cfg.reasoning_effort == 'none' and cfg.budget_manifest()['reasoning_effort'] == 'none'
    frozen = SummaryServiceConfig.from_dict(cfg.to_dict())
    seen = []
    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json=envelope())
    service = create_summary_service(frozen, environ={'MEETTRACE_SUMMARY_API_KEY': KEY,
        'MEETTRACE_SUMMARY_REASONING_EFFORT': 'high'}, _transport=httpx.MockTransport(handler))
    service(transcript(), 1, context())
    assert seen[0]['reasoning_effort'] == 'none' and seen[0]['max_completion_tokens'] == 2500


def test_readiness_and_construction_never_make_network_requests(monkeypatch):
    monkeypatch.setattr(httpx, 'Client', lambda *args, **kwargs: pytest.fail('unexpected startup network call'))
    cfg = config()
    ready = inspect_summary_readiness(cfg, {'MEETTRACE_SUMMARY_API_KEY': KEY})
    assert ready['ready'] and 'not been tested' in ready['detail']
    assert create_summary_service(cfg, environ={'MEETTRACE_SUMMARY_API_KEY': KEY}).version == cfg.version
    assert not inspect_summary_readiness(SummaryServiceConfig(), {})['ready']
    for key in ('', '   ', KEY + '\n', 'invalid\rheader'):
        ready = inspect_summary_readiness(cfg, {'MEETTRACE_SUMMARY_API_KEY': key})
        assert not ready['ready']
        if key.strip():
            assert key not in ready['detail']
        with pytest.raises(StartupConfigurationError):
            create_summary_service(cfg, environ={'MEETTRACE_SUMMARY_API_KEY': key})


def test_deferred_summary_builds_without_credentials_and_fails_only_when_called(monkeypatch):
    monkeypatch.delenv('MEETTRACE_SUMMARY_API_KEY', raising=False)
    service = create_deferred_summary_service(config())
    assert service.version == config().version
    with pytest.raises(SummaryFailure, match='summary_failed') as error:
        service(transcript(), 1, context())
    assert error.value.__context__ is None


def test_serialized_endpoint_model_remain_frozen_when_environment_changes():
    cfg = config()
    seen = []
    def handler(request):
        data = json.loads(request.content)
        seen.append((str(request.url), data['model'], request.headers['Authorization']))
        return httpx.Response(200, json=envelope())
    env = {'MEETTRACE_SUMMARY_API_KEY': KEY, 'MEETTRACE_SUMMARY_ENDPOINT': 'https://other.invalid/path',
           'MEETTRACE_SUMMARY_MODEL': 'different-model', 'MEETTRACE_SUMMARY_MAX_COMPLETION_TOKENS': '8000'}
    service = create_summary_service(SummaryServiceConfig.from_dict(cfg.to_dict()), environ=env,
                                     _transport=httpx.MockTransport(handler))
    original = transcript().model_dump_json()
    result = service(transcript(), 3, context())
    assert seen == [(ENDPOINT, cfg.model, 'Bearer ' + KEY)]
    assert result.model_version == cfg.version and result.transcript_revision == 2 and result.summary_revision == 3
    assert transcript().model_dump_json() == original


def test_wrapper_preserves_or_shortens_deadline_and_stop_event():
    seen = []
    class Service:
        def __call__(self, text, revision, ctx):
            seen.append(ctx)
            return 'result'
    bounded = BoundedSummaryService(Service(), config(timeout_seconds=.25))
    parent = context(10)
    start = time.monotonic()
    assert bounded('text', 1, parent) == 'result'
    assert seen[0].stop is parent.stop and seen[0].deadline <= start + .26
    short_parent = context(.1)
    bounded('text', 1, short_parent)
    assert seen[1].deadline == short_parent.deadline


def test_cancellation_before_or_after_call_is_never_success():
    calls = []
    ctx = context()
    def handler(request):
        calls.append(request)
        ctx.stop.set()
        return httpx.Response(200, json=envelope())
    service = create_summary_service(config(), environ={'MEETTRACE_SUMMARY_API_KEY': KEY},
                                     _transport=httpx.MockTransport(handler))
    ctx.stop.set()
    with pytest.raises(Cancelled):
        service(transcript(), 1, ctx)
    assert calls == []
    ctx.stop.clear()
    with pytest.raises(Cancelled) as error:
        service(transcript(), 1, ctx)
    assert len(calls) == 1 and error.value.__context__ is None


def test_all_chunks_preflight_before_provider_and_later_failure_has_no_partial_result():
    calls = []
    texts = ['Alice will send the draft by Friday.' + ' context' * 20 + '.'] * 2
    def handler(request):
        calls.append(request)
        content = output(item('seg0')) if len(calls) == 1 else 'private invalid result'
        return httpx.Response(200, json=envelope(content))
    transport = httpx.MockTransport(handler)
    limited = create_summary_service(config(chunk_bytes=512, max_chunks=1),
        environ={'MEETTRACE_SUMMARY_API_KEY': KEY}, _transport=transport)
    with pytest.raises(SummaryFailure, match='summary_input_budget_exceeded'):
        limited(transcript(texts), 1, context())
    assert calls == []
    service = create_summary_service(config(chunk_bytes=512), environ={'MEETTRACE_SUMMARY_API_KEY': KEY}, _transport=transport)
    with pytest.raises(SummaryFailure, match='summary_output_invalid') as error:
        service(transcript(texts), 1, context())
    assert len(calls) == 2 and error.value.__context__ is None and 'private' not in str(error.value)


def test_http_failures_are_bounded_and_credentials_never_reach_diagnostics():
    calls = []
    def handler(request):
        calls.append(request)
        return httpx.Response(401, text=KEY + ' private provider payload')
    service = create_summary_service(config(attempts=3), environ={'MEETTRACE_SUMMARY_API_KEY': KEY},
                                     _transport=httpx.MockTransport(handler))
    with pytest.raises(SummaryFailure) as error:
        service(transcript(), 1, context())
    assert str(error.value) == 'summary_provider_rejected' and len(calls) == 1
    assert error.value.__cause__ is None and error.value.__context__ is None


def test_original_chunk_byte_budget_preserves_safe_error_without_provider_call():
    calls = []
    def handler(request):
        calls.append(request)
        return httpx.Response(200,json=envelope())
    service = create_summary_service(config(),environ={'MEETTRACE_SUMMARY_API_KEY': KEY},
                                     _transport=httpx.MockTransport(handler))
    with pytest.raises(SummaryFailure,match='^summary_segment_too_large$'):
        service(transcript(['x' * 13000]),1,context())
    assert not calls


@pytest.mark.parametrize('reason', ['summary_output_invalid_shape', 'summary_output_invalid_refs',
                                  'summary_output_invalid_quote', 'summary_output_invalid_fields',
                                  'summary_output_invalid_shape_missing', 'summary_output_invalid_shape_extra',
                                  'summary_output_invalid_shape_too_long', 'summary_output_invalid_shape_too_short',
                                  'summary_output_invalid_shape_schema', 'summary_output_invalid_shape_json'])
def test_safe_output_diagnostics_survive_runtime_sanitization(reason):
    from meettrace_backend.summary.runtime import _safe_failure
    assert str(_safe_failure(SummaryFailure(reason))) == reason
    assert str(_safe_failure(SummaryFailure(reason + ' SECRET'))) == 'summary_failed'
    assert str(_safe_failure(RuntimeError(reason))) == 'summary_failed'
