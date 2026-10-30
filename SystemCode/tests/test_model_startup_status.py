"""Startup telemetry observes real chunks without changing the frozen acquisition code."""
import io
import threading
from types import SimpleNamespace

import pytest
from meettrace_backend.processing.model_status import ModelStatus, prepare_bundle
from meettrace_inference import acquisition as hub
from meettrace_inference import bundle
from test_inference_acquisition import release


def test_measured_download_then_offline_verification(release, monkeypatch):
    root, data, transport, calls, _ = release
    monkeypatch.setattr(bundle, 'selection', hub.selection)
    observations = []
    class Chunks(io.BytesIO):
        def read(self, count):
            block = super().read(min(count, 3))
            observations.append(status.snapshot())
            return block
    monkeypatch.setattr(hub, '_open', lambda repo, revision, name: Chunks(data[name]))
    status = ModelStatus(True)
    prepare_bundle(SimpleNamespace(bundle_path=root), threading.Event(), status)
    result = status.snapshot()
    assert result == dict(state='verifying', downloaded_bytes=sum(map(len, data.values())), total_bytes=sum(map(len, data.values())))
    assert any(0 < item['downloaded_bytes'] < result['total_bytes'] for item in observations)
    monkeypatch.setattr(hub, 'release', lambda: pytest.fail('local validation read release'))
    status = ModelStatus(True)
    prepare_bundle(SimpleNamespace(bundle_path=root), threading.Event(), status)
    assert status.snapshot() == dict(state='verifying', downloaded_bytes=0, total_bytes=None)


def test_download_failure_does_not_report_ready(release, monkeypatch):
    root, _, _, _, _ = release
    monkeypatch.setattr(bundle, 'selection', hub.selection)
    monkeypatch.setattr(hub, '_open', lambda *args: io.BytesIO(b'bad'))
    status = ModelStatus(True)
    with pytest.raises(Exception):
        prepare_bundle(SimpleNamespace(bundle_path=root), threading.Event(), status)
    assert status.snapshot()['state'] != 'ready'
    assert not root.exists()


def test_snapshot_is_detached_and_disabled():
    status = ModelStatus(False)
    snapshot = status.snapshot()
    snapshot['state'] = 'ready'
    assert status.snapshot()['state'] == 'disabled'


def test_http_status_is_read_only_when_models_are_disabled(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from meettrace_backend import create_app
    from meettrace_backend.settings import RuntimeSettings
    from meettrace_backend.processing.config import ModelServiceConfig

    monkeypatch.setattr(hub, 'ensure_bundle', lambda *a, **k: pytest.fail('status must not acquire models'))
    settings = RuntimeSettings(database_path=tmp_path/'app.sqlite3', storage_path=tmp_path/'files')
    with TestClient(create_app(settings, model_config=ModelServiceConfig(enabled=False), _audio_enabled=False)) as client:
        assert client.get('/api/v1/model-status').json() == {
            'state': 'disabled', 'downloaded_bytes': 0, 'total_bytes': None,
        }
        health = client.get('/api/v1/health').json()
        assert not health['processing_ready'] and health['contract_version'] == '1.2.0'
        schema = client.get('/openapi.json').json()['components']['schemas']['ModelStartupStatus']
        assert schema['additionalProperties'] is False


@pytest.mark.parametrize('outcome', ['ready', 'download_error', 'probe_error'])
def test_http_progress_waits_for_runtime_probe_and_reports_failures(tmp_path, monkeypatch, outcome):
    import time
    from fastapi.testclient import TestClient
    from meettrace_backend import create_app
    from meettrace_backend.settings import RuntimeSettings
    from meettrace_backend.processing.config import ModelServiceConfig
    from meettrace_backend.processing import runner as module

    downloading = threading.Event()
    allow_download = threading.Event()
    loading = threading.Event()
    allow_probe = threading.Event()
    def prepare(config, stop, status):
        status.update(state='downloading', downloaded_bytes=10, total_bytes=20)
        downloading.set()
        assert allow_download.wait(5)
        if outcome == 'download_error':
            raise RuntimeError('private-path-and-provider-error')
        status.update(state='verifying', downloaded_bytes=20)
    def probe(*args):
        loading.set()
        assert allow_probe.wait(5)
        return outcome != 'probe_error'
    static = {name: True for name in ('processing_ready','asr_ready','alignment_ready','vad_ready','speaker_ready','transcript_ready')}
    static['detail'] = 'Offline fixture.'
    monkeypatch.setattr(module, 'inspect_model_readiness', lambda config: dict(static))
    monkeypatch.setattr(module, 'prepare_model_bundle', prepare)
    base = module.ModelRunner
    class FixtureRunner(base):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs, _probe=probe)
    monkeypatch.setattr(module, 'ModelRunner', FixtureRunner)
    settings = RuntimeSettings(database_path=tmp_path/'app.sqlite3', storage_path=tmp_path/'files')
    config = ModelServiceConfig(enabled=True, gpu_lease_directory=tmp_path/'leases')
    app = create_app(settings, model_config=config, _audio_enabled=False)
    with TestClient(app) as client:
        try:
            assert downloading.wait(5)
            assert client.get('/api/v1/model-status').json() == {
                'state':'downloading', 'downloaded_bytes':10, 'total_bytes':20,
            }
            assert not app.state.model_runner.available
            assert not client.get('/api/v1/health').json()['processing_ready']
            allow_download.set()
            if outcome != 'download_error':
                assert loading.wait(5)
                assert client.get('/api/v1/model-status').json()['state'] == 'loading'
                assert not app.state.model_runner.available
                allow_probe.set()
            expected = 'ready' if outcome == 'ready' else 'failed'
            deadline = time.monotonic() + 5
            while time.monotonic() < deadline:
                response = client.get('/api/v1/model-status')
                if response.json()['state'] == expected:
                    break
                time.sleep(.01)
            assert response.json()['state'] == expected
            assert app.state.model_runner.available == (outcome == 'ready')
            assert 'private-path' not in response.text
        finally:
            allow_download.set()
            allow_probe.set()
