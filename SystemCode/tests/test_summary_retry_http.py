"""HTTP summary-only retry: claim conflicts, strict body, background run and shutdown."""
from dataclasses import replace
import importlib.util
import io
from pathlib import Path
import threading
import time
import pytest
from fastapi.testclient import TestClient
from meettrace_backend import create_app
from meettrace_backend.pipeline import Pipeline
from meettrace_backend.pipeline.demo import mock_services, synthetic_wav
from meettrace_backend.settings import RuntimeSettings
from meettrace_contracts import AcceptedResponse, ErrorResponse

ROOT = Path(__file__).resolve().parents[2]


def settings(tmp_path):
    return RuntimeSettings(database_path=tmp_path / 'demo.sqlite3', storage_path=tmp_path / 'meetings')


def wait(predicate, seconds=15):
    deadline = time.monotonic() + seconds
    while not predicate():
        assert time.monotonic() < deadline, 'condition not reached'
        time.sleep(.02)


def demo_meeting(app, scenario='summary-failure'):
    """An explicit demo meeting processed by MOCK services up to the given scenario."""
    repo, files, runner = app.state.repository, app.state.files, app.state.audio_runner
    mid, _ = files.create_uploaded('[MOCK] Retry', 'synthetic.wav', io.BytesIO(synthetic_wav()),
                                   _demo_generator='synthetic-pcm-demo-v1')
    wait(lambda: repo.get_meeting(mid)['audio'] is not None)
    Pipeline(repo, runner, mock_services(scenario)).run(mid)
    return mid


def retry(client, mid, body=b'{"transcript_revision":1}', content_type='application/json', path=''):
    return client.post(f'/api/v1/meetings/{mid}/summary/retry{path}', content=body, headers={'Content-Type': content_type})


def code(response):
    return ErrorResponse.model_validate_json(response.content).code


def status(client, mid):
    return client.get(f'/api/v1/meetings/{mid}/status').json()


def test_retry_runs_only_summary_in_background_and_then_conflicts(tmp_path):
    with TestClient(create_app(settings(tmp_path), summary_services=mock_services())) as client:
        mid = demo_meeting(client.app)
        assert status(client, mid)['summary_status'] == 'failed'
        transcript = client.get(f'/api/v1/meetings/{mid}/transcript').json()
        response = retry(client, mid)
        assert response.status_code == 202
        accepted = AcceptedResponse.model_validate_json(response.content)
        assert accepted.status_url == f'/api/v1/meetings/{mid}/status'
        assert (accepted.status.stage, accepted.status.summary_status) == ('summary', 'processing')
        wait(lambda: status(client, mid)['status'] == 'completed')
        assert status(client, mid)['summary_revision'] == 1
        summary = client.get(f'/api/v1/meetings/{mid}/summary').json()
        assert summary['model_version'].startswith('mock-') and summary['transcript_revision'] == 1
        assert client.get(f'/api/v1/meetings/{mid}/transcript').json() == transcript
        # The summary is complete now: a further retry is a version conflict, not a new run.
        response = retry(client, mid)
        assert response.status_code == 409 and code(response) == 'version_conflict'


def test_retry_conflicts_and_missing_results(tmp_path):
    with TestClient(create_app(settings(tmp_path), summary_services=mock_services())) as client:
        mid = demo_meeting(client.app)
        response = retry(client, mid, b'{"transcript_revision":2}')
        assert response.status_code == 409 and code(response) == 'version_conflict'
        assert status(client, mid)['summary_status'] == 'failed'
        boundary = client.post('/api/v1/meetings', files={'file': ('normal.wav', synthetic_wav(), 'audio/wav')})
        normal = boundary.json()['meeting_id']
        response = retry(client, normal)
        assert response.status_code == 409 and code(response) == 'result_not_ready'
        response = retry(client, 'mt_missing')
        assert response.status_code == 404 and code(response) == 'meeting_not_found'


@pytest.mark.parametrize('body,content_type', [
    (b'{"transcript_revision":"1"}', 'application/json'),
    (b'{"transcript_revision":true}', 'application/json'),
    (b'{"transcript_revision":1.0}', 'application/json'),
    (b'{"transcript_revision":0}', 'application/json'),
    (b'{"transcript_revision":1,"extra":1}', 'application/json'),
    (b'{}', 'application/json'),
    (b'not json', 'application/json'),
    (b'{"transcript_revision":1}', 'text/plain'),
    (b'{"transcript_revision":1' + b' ' * 2048 + b'}', 'application/json'),
])
def test_retry_body_is_strict(tmp_path, body, content_type):
    with TestClient(create_app(settings(tmp_path), summary_services=mock_services())) as client:
        mid = demo_meeting(client.app)
        response = retry(client, mid, body, content_type)
        assert response.status_code == 422 and code(response) == 'invalid_request'
        assert status(client, mid)['summary_status'] == 'failed'


def test_retry_rejects_query_parameters(tmp_path):
    with TestClient(create_app(settings(tmp_path), summary_services=mock_services())) as client:
        mid = demo_meeting(client.app)
        response = retry(client, mid, path='?transcript_revision=1')
        assert response.status_code == 422 and code(response) == 'invalid_request'


def test_without_summary_services_retry_is_not_ready(tmp_path):
    with TestClient(create_app(settings(tmp_path), summary_services=mock_services())) as client:
        mid = demo_meeting(client.app)
    with TestClient(create_app(settings(tmp_path))) as client:
        response = retry(client, mid)
        assert response.status_code == 409 and code(response) == 'result_not_ready'
        assert status(client, mid)['summary_status'] == 'failed'


def gated_services():
    gate = threading.Event()
    base = mock_services()

    def summary(transcript, revision, context):
        while not gate.wait(.02):
            context.check()
        return base.summary(transcript, revision, context)
    return replace(base, summary=summary), gate


def test_running_retry_conflicts_until_finished(tmp_path):
    services, gate = gated_services()
    with TestClient(create_app(settings(tmp_path), summary_services=services)) as client:
        mid = demo_meeting(client.app)
        assert retry(client, mid).status_code == 202
        response = retry(client, mid)
        assert response.status_code == 409 and code(response) == 'version_conflict'
        gate.set()
        wait(lambda: status(client, mid)['status'] == 'completed')


def test_shutdown_cancels_running_retry_and_a_later_retry_succeeds(tmp_path):
    services, _ = gated_services()
    with TestClient(create_app(settings(tmp_path), summary_services=services)) as client:
        mid = demo_meeting(client.app)
        assert retry(client, mid).status_code == 202
    # Shutdown joined the worker; the cancelled attempt left no summary and no live owner.
    with TestClient(create_app(settings(tmp_path), summary_services=mock_services())) as client:
        assert client.get(f'/api/v1/meetings/{mid}/summary').status_code == 409
        assert retry(client, mid).status_code == 202
        wait(lambda: status(client, mid)['status'] == 'completed')


def test_demo_services_flag_refuses_default_storage(monkeypatch, capsys):
    for name in ('MEETTRACE_DATABASE_PATH', 'MEETTRACE_STORAGE_PATH', 'MEETTRACE_CONFIG_PATH'):
        monkeypatch.delenv(name, raising=False)
    spec = importlib.util.spec_from_file_location('meettrace_run', ROOT / 'SystemCode/backend/run.py')
    run = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(run)
    assert run.main(['--demo-services']) == 1
    assert 'separate demo database' in capsys.readouterr().err
