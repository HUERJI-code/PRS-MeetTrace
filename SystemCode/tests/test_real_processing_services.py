"""Real assembly orchestration with tiny factories; no GPU/model/download required."""
from dataclasses import FrozenInstanceError
import json
from pathlib import Path
import subprocess
import sys
import threading
import time
from types import SimpleNamespace as NS
import weakref

import pytest

from meettrace_backend.pipeline.contracts import Cancelled, Context, Versions
from meettrace_backend.processing.config import ModelServiceConfig, REPOSITORY
from meettrace_backend.processing import services as real
from meettrace_backend.settings import StartupConfigurationError
from meettrace_inference.lifecycle import Busy, gpu_lease


def context(seconds=5):
    return Context(threading.Event(), time.monotonic() + seconds)


def versions():
    return Versions(vad='vad-selected', asr='asr-selected', alignment='alignment-selected',
                    speaker='speaker-selected', transcript='merge-change-v2', summary='unconfigured')


@pytest.fixture
def metadata(monkeypatch):
    selected = versions()
    monkeypatch.setattr(real, '_metadata', lambda config, ctx: (selected, {}, {'selected': 'identity'}))
    monkeypatch.setattr(real, '_check_locks', lambda expected, ctx: ctx.check())
    monkeypatch.setattr(real, '_locks', lambda ctx: ({'speaker': {'input_vad': selected.vad}}, {}))
    return selected


def test_config_is_frozen_serializable_and_anchored(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    config = ModelServiceConfig.from_environment({}, enabled=True)
    assert config.enabled and config.job_timeout == 1800
    assert config.bundle_path == REPOSITORY / 'Dataset/bundles/medium-hf-v1'
    assert ModelServiceConfig.from_dict(json.loads(json.dumps(config.to_dict()))) == config
    with pytest.raises(FrozenInstanceError):
        config.job_timeout = 5
    assert ModelServiceConfig(bundle_path=Path('Dataset/bundles/custom')).bundle_path.is_absolute()
    with pytest.raises(StartupConfigurationError):
        ModelServiceConfig(gpu_lease_directory=Path('relative'))


@pytest.mark.parametrize('deadline', [0, -1, 21601, float('inf'), float('nan'), True, '1800'])
def test_deadline_validation(deadline):
    with pytest.raises(StartupConfigurationError):
        ModelServiceConfig(job_timeout=deadline)


def test_environment_configuration_errors_do_not_disclose_values():
    secret = 'private-auth-token-value'
    with pytest.raises(StartupConfigurationError) as error:
        ModelServiceConfig.from_environment({'MEETTRACE_MODEL_TIMEOUT_SECONDS': secret})
    assert secret not in str(error.value)
    with pytest.raises(StartupConfigurationError):
        ModelServiceConfig.from_dict({'enabled': True})
    with pytest.raises(StartupConfigurationError):
        ModelServiceConfig(bundle_path=None)


def test_parent_inspection_requires_runtime_probe_and_no_heavy_imports(metadata, monkeypatch):
    before = {name for name in ('torch', 'transformers', 'speechbrain') if name in sys.modules}
    monkeypatch.setattr(real, '_dependencies', lambda ctx: ctx.check())
    result = real.inspect_model_readiness(ModelServiceConfig(enabled=True))
    assert result['processing_ready'] and result['speaker_ready']
    assert not result['summary_ready'] and 'probe required' in result['detail']
    assert before == {name for name in ('torch', 'transformers', 'speechbrain') if name in sys.modules}


def test_disabled_and_failed_readiness_are_safe(monkeypatch):
    assert not real.inspect_model_readiness(ModelServiceConfig())['processing_ready']
    def fail(*args):
        raise ValueError('secret local filesystem path')
    monkeypatch.setattr(real, '_metadata', fail)
    result = real.inspect_model_readiness(ModelServiceConfig(enabled=True))
    assert not result['processing_ready'] and not result['asr_ready']
    assert 'secret' not in json.dumps(result)


def test_selected_locks_and_vad_coherence_are_exact():
    locks, hashes = real._locks(context())
    assert hashes == real.SELECTED_LOCK_SHA256
    assert locks['speaker']['input_vad'] == locks['vad']['tcn']['model_version']


def test_lock_reselection_is_rejected(tmp_path, monkeypatch):
    for kind in ('vad', 'speaker'):
        source = REPOSITORY / f'SystemCode/models/{kind}/model.lock.json'
        target = tmp_path / source.relative_to(REPOSITORY)
        target.parent.mkdir(parents=True)
        target.write_bytes(source.read_bytes())
    monkeypatch.setattr(real, 'REPOSITORY', tmp_path)
    path = tmp_path / 'SystemCode/models/speaker/model.lock.json'
    value = json.loads(path.read_text())
    value['diarization']['threshold'] = .79
    path.write_text(json.dumps(value))
    with pytest.raises(ValueError, match='selected model lock changed'):
        real._locks(context())


def test_speaker_assets_require_all_selected_weights_without_references(tmp_path):
    import hashlib
    selected = tmp_path / 'selected.safetensors'
    selected.write_bytes(b'original fixture')
    digest = hashlib.sha256(selected.read_bytes()).hexdigest()
    lock = {'local_dir': 'pretrained', 'sha256': {'model.ckpt': digest},
            'fine_tuned': {'local_path': selected.name, 'sha256': digest}}
    config = ModelServiceConfig(speaker_repository=tmp_path)
    with pytest.raises(ValueError):
        real._speaker_assets(config, lock, context(), hashes=True)
    (tmp_path / 'pretrained').mkdir()
    (tmp_path / 'pretrained/model.ckpt').write_bytes(selected.read_bytes())
    real._speaker_assets(config, lock, context(), hashes=True)
    selected.write_bytes(b'changed')
    with pytest.raises(ValueError):
        real._speaker_assets(config, lock, context(), hashes=True)


def test_waiting_lease_is_cancellable_and_preserves_other_owner(tmp_path):
    ctx = context()
    with gpu_lease(ctx, tmp_path):
        identity = (tmp_path / 'cuda0.lock').read_bytes()
        waiting = context(.15)
        with pytest.raises(Cancelled):
            with real.waiting_gpu_lease(waiting, tmp_path):
                pytest.fail('lease acquired from live owner')
        assert (tmp_path / 'cuda0.lock').read_bytes() == identity
    assert not (tmp_path / 'cuda0.lock').exists()


def test_waiting_lease_acquires_after_owner_releases(tmp_path):
    acquired = threading.Event()
    errors = []
    def wait():
        try:
            with real.waiting_gpu_lease(context(), tmp_path):
                acquired.set()
        except BaseException as exc:
            errors.append(exc)
    with gpu_lease(context(), tmp_path):
        worker = threading.Thread(target=wait)
        worker.start()
        assert not acquired.wait(.15)
    worker.join(2)
    assert not worker.is_alive() and acquired.is_set() and errors == []
    assert not (tmp_path / 'cuda0.lock').exists()


def test_assembly_stage_waits_busy_then_preserves_arguments(metadata):
    seen = []
    class Adapter:
        version = 'asr-selected'
        def __call__(self, *args):
            seen.append(args)
            if len(seen) == 1:
                raise Busy('busy')
            return 'recognized'
    stage = real._AssemblyStage(Adapter(), ModelServiceConfig(), {}, 'asr')
    args = ('recording', 'predicted speech', context())
    assert stage(*args) == 'recognized'
    assert seen == [args, args]


def test_assembly_failure_is_sanitized(metadata):
    class Adapter:
        version = 'asr-selected'
        def __call__(self, *args):
            model_tensor_placeholder = object()
            raise RuntimeError('private path and sensitive transcript')
    stage = real._AssemblyStage(Adapter(), ModelServiceConfig(), {}, 'asr')
    with pytest.raises(real.ModelServiceError) as error:
        stage(None, None, context())
    assert str(error.value) == 'Real model service failed.'
    assert error.value.__context__ is None and error.value.__cause__ is None


@pytest.mark.parametrize('failing', [False, True])
def test_speaker_load_infer_release_all_hold_shared_lease(tmp_path, metadata, monkeypatch, failing):
    events, weak_models = [], []
    path = tmp_path / 'cuda0.lock'
    torch = NS(cuda=NS(empty_cache=lambda: events.append(('empty_cache', path.exists()))))
    def factory(repository, device):
        assert device == 'cuda:0'
        events.append(('load', path.exists()))
        class Model:
            pass
        model = Model()
        weak_models.append(weakref.ref(model))
        class Speaker:
            version = metadata.speaker
            def __init__(self, encoder):
                self.embedder = NS(encoder=encoder, torch=torch)
            def __call__(self, *args):
                events.append(('infer', path.exists()))
                if failing:
                    raise RuntimeError('private original inference exception')
                return 'speaker timeline'
        return Speaker(model)
    config = ModelServiceConfig(gpu_lease_directory=tmp_path)
    stage = real._SpeakerStage(config, metadata.speaker, {}, factory)
    speech = NS(model_version=metadata.vad)
    if failing:
        with pytest.raises(real.ModelServiceError) as error:
            stage(None, speech, context())
        assert error.value.__context__ is None
    else:
        assert stage(None, speech, context()) == 'speaker timeline'
    assert events == [('load', True), ('infer', True), ('empty_cache', True)]
    assert weak_models[0]() is None and not path.exists()


def test_speaker_rejects_wrong_vad_before_loading(metadata):
    def factory(*args, **kwargs):
        pytest.fail('speaker loaded for mismatched VAD')
    stage = real._SpeakerStage(ModelServiceConfig(), metadata.speaker, {}, factory)
    with pytest.raises(real.ModelServiceError):
        stage(None, NS(model_version='different-vad'), context())


def test_speaker_constructor_failure_releases_partial_model(tmp_path, metadata, monkeypatch):
    events, refs = [], []
    monkeypatch.setitem(sys.modules, 'torch', NS(cuda=NS(empty_cache=lambda: events.append('empty_cache'))))
    def factory(*args, **kwargs):
        class PartialModel:
            pass
        model = PartialModel()
        refs.append(weakref.ref(model))
        raise RuntimeError('private partial load failure')
    stage = real._SpeakerStage(ModelServiceConfig(gpu_lease_directory=tmp_path), metadata.speaker, {}, factory)
    with pytest.raises(real.ModelServiceError) as error:
        stage(None, NS(model_version=metadata.vad), context())
    assert error.value.__context__ is None and refs[0]() is None
    assert events == ['empty_cache'] and not (tmp_path / 'cuda0.lock').exists()


def test_child_preflight_checks_cpu_assets_and_cuda_without_gpu_model_load(tmp_path, metadata, monkeypatch):
    from meettrace_inference import bundle, runtime
    from meettrace_vad import tcn_runtime
    events = []
    monkeypatch.setattr(real, '_dependencies', lambda ctx: events.append('dependencies'))
    monkeypatch.setattr(real, '_metadata', lambda *args: (metadata, {'speaker': {}}, {}))
    monkeypatch.setattr(real, '_speaker_assets', lambda *args, **kwargs: events.append(('speaker assets', kwargs['hashes'])))
    monkeypatch.setattr(bundle, 'preflight', lambda *args: events.append('bundle full preflight'))
    def cpu_vad(path, device):
        events.append(('VAD', device))
        return NS(version=metadata.vad)
    monkeypatch.setattr(tcn_runtime, 'build_service', cpu_vad)
    def cuda(ctx):
        assert (tmp_path / 'cuda0.lock').exists()
        events.append('CUDA probe')
        return NS(cuda=NS(empty_cache=lambda: events.append('empty_cache')))
    monkeypatch.setattr(runtime, 'prepare_torch', cuda)
    monkeypatch.setattr(runtime, 'WhisperRuntime', lambda *args: pytest.fail('Whisper model loaded during probe'))
    monkeypatch.setattr(runtime, 'RobustRuntime', lambda *args: pytest.fail('Robust model loaded during probe'))
    assert real.preflight(ModelServiceConfig(gpu_lease_directory=tmp_path), context()) == metadata
    assert events == ['dependencies', 'bundle full preflight', ('speaker assets', True),
                      ('VAD', 'cpu'), 'CUDA probe', 'empty_cache']
    assert not (tmp_path / 'cuda0.lock').exists()


def test_preflight_cancellation_is_preserved_and_safe(metadata):
    ctx = context()
    ctx.stop.set()
    with pytest.raises(Cancelled) as error:
        real.preflight(ModelServiceConfig(), ctx)
    assert error.value.__context__ is None


def test_create_services_has_lazy_gpu_and_absent_summary(tmp_path, metadata):
    seen = []
    class Assembly:
        def __init__(self, bundle, ctx, lease_dir):
            seen.append('assembly metadata')
            self.asr = NS(version=metadata.asr)
            self.alignment = NS(version=metadata.alignment)
    def vad(path, device):
        assert device == 'cpu'
        seen.append('CPU VAD')
        return NS(version=metadata.vad)
    def speaker(*args, **kwargs):
        pytest.fail('GPU speaker must remain lazy')
    services = real.create_model_services(ModelServiceConfig(gpu_lease_directory=tmp_path), context(),
        _factories={'assembly': Assembly, 'vad': vad, 'speaker': speaker})
    assert seen == ['assembly metadata', 'CPU VAD']
    assert services.versions == metadata and services.summary is None and not services.demo
    real.close_model_services(services)


def test_create_services_can_attach_independently_configured_real_summary(tmp_path, metadata, monkeypatch):
    from meettrace_backend.summary.config import SummaryServiceConfig
    from meettrace_backend.summary import runtime
    summary = SummaryServiceConfig(enabled=True, endpoint='https://example.invalid/v1/chat/completions', model='configured-v1')
    selected = NS(version=summary.version)
    monkeypatch.setattr(runtime, 'create_deferred_summary_service', lambda cfg: selected)
    class Assembly:
        def __init__(self, *args, **kwargs):
            self.asr = NS(version=metadata.asr)
            self.alignment = NS(version=metadata.alignment)
    services = real.create_model_services(ModelServiceConfig(gpu_lease_directory=tmp_path), context(),
        summary_config=summary, _factories={'assembly': Assembly, 'vad': lambda *args, **kwargs: NS(version=metadata.vad)})
    assert services.summary is selected and services.versions.summary == summary.version
    assert services.versions.model_copy(update={'summary': 'unconfigured'}) == metadata


def test_import_config_and_readiness_never_imports_torch_in_fresh_process():
    paths = [str(REPOSITORY / 'SystemCode' / path) for path in
             ('backend', 'data', 'models/asr', 'models/alignment', 'models/inference', 'models/vad', 'models/speaker')]
    code = f'''import sys
sys.path[:0] = {paths!r}
import importlib.abc
class Guard(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in ('torch', 'transformers', 'speechbrain'):
            raise AssertionError('heavy import')
sys.meta_path.insert(0, Guard())
from meettrace_backend.processing.config import ModelServiceConfig
from meettrace_backend.processing.services import inspect_model_readiness
result = inspect_model_readiness(ModelServiceConfig(enabled=True))
assert all(name not in sys.modules for name in ('torch', 'transformers', 'speechbrain'))
'''
    result = subprocess.run([sys.executable, '-c', code], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
