"""Offline real-service assembly; GPU models exist only inside their own stage.

The exported inference package is used unchanged. In particular, its whole-audio
ASR/CTC adapters retain their selected policy, validation and release behavior.
"""
from contextlib import contextmanager
import gc
import importlib.metadata
import json
from pathlib import Path
import sys
import threading
import time
import traceback

from ..pipeline.contracts import Cancelled, Context, Services, Versions
from .config import ModelServiceConfig, REPOSITORY


# These selected locks freeze B/C policy as well as weights. A new selection
# requires a deliberate integration update, never an environment-only override.
SELECTED_LOCK_SHA256 = {
    'speaker': '3add0ced421dd464ff4bf601c770173bda7b04fc9b31040e938daede960c6955',
    'vad': 'a53fc7ea411010876f675ce0a86ee41254a3553ce039d510a9a2bdb5a1e4b5d1',
}


class ModelServiceError(RuntimeError):
    """Fixed public-safe category without paths, model objects or source exceptions."""


def _safe_failure(exc, stage):
    failure = (Cancelled('Model processing cancelled or deadline exceeded.')
               if isinstance(exc, Cancelled)
               else ModelServiceError('Real model service failed.'))
    failure.stage = stage
    if exc.__traceback__ is not None:
        traceback.clear_frames(exc.__traceback__)
    exc.__traceback__ = exc.__cause__ = exc.__context__ = None
    return failure


def _context(config, context):
    context = context or Context(threading.Event(), time.monotonic() + config.job_timeout)
    context.check()
    return context


def _locks(context):
    from meettrace_data.io import digest, secure_path
    paths = {'vad': REPOSITORY / 'SystemCode/models/vad/model.lock.json',
             'speaker': REPOSITORY / 'SystemCode/models/speaker/model.lock.json'}
    values, hashes = {}, {}
    for kind, path in paths.items():
        context.check()
        path = secure_path(path)
        if path.stat().st_size > 64 * 1024:
            raise ValueError('invalid model lock')
        values[kind] = json.loads(path.read_text(encoding='utf8'))
        hashes[kind] = digest(path)
        if hashes[kind] != SELECTED_LOCK_SHA256[kind]:
            raise ValueError('selected model lock changed')
    if values['speaker']['input_vad'] != values['vad']['tcn']['model_version']:
        raise ValueError('selected speaker and VAD versions differ')
    return values, hashes


def _check_locks(expected, context):
    if _locks(context)[1] != expected:
        raise ModelServiceError('Selected runtime configuration changed.')


def _speaker_assets(config, lock, context, *, hashes):
    from meettrace_data.io import digest, secure_path
    snapshot = lock['local_dir']
    selected = lock['fine_tuned']
    paths = {str(Path(snapshot) / name): expected for name, expected in lock['sha256'].items()}
    paths[selected['local_path']] = selected['sha256']
    for name, expected in paths.items():
        context.check()
        raw = Path(name)
        if raw.is_absolute() or '..' in raw.parts:
            raise ValueError('invalid selected speaker asset')
        path = secure_path(config.speaker_repository / raw)
        if not path.is_file() or (hashes and digest(path) != expected):
            raise ValueError('selected speaker assets absent or changed')


def _metadata(config, context):
    from meettrace_data.io import secure_path
    from meettrace_inference.bundle import metadata
    from ..transcript import TranscriptMergeService
    locks, lock_hashes = _locks(context)
    manifest = metadata(config.bundle_path, context)
    if not secure_path(config.vad_model_path).is_file():
        raise ValueError('selected VAD asset absent')
    _speaker_assets(config, locks['speaker'], context, hashes=False)
    merge = TranscriptMergeService()
    versions = Versions(vad=locks['vad']['tcn']['model_version'], asr=manifest['asr_version'],
                        alignment=manifest['alignment_version'], speaker=locks['speaker']['version'],
                        transcript=merge.version, summary='unconfigured')
    return versions, locks, lock_hashes


def _dependencies(context):
    from meettrace_inference.policy import VERSIONS
    for package, version in {**VERSIONS, 'speechbrain': '1.1.2', 'torchaudio': '2.10.0'}.items():
        context.check()
        if importlib.metadata.version(package).split('+')[0] != version:
            raise ValueError('unsupported model dependency')


def inspect_model_readiness(config):
    """Cheap parent-process inspection. A child runtime probe must also succeed.

    No Torch, SpeechBrain or Transformers imports and no large weight hashing.
    This result alone never proves CUDA availability or strict GPU loading.
    """
    names = ('asr_ready', 'alignment_ready', 'vad_ready', 'speaker_ready', 'transcript_ready')
    result = {name: False for name in names}
    result.update(processing_ready=False, summary_ready=False, detail='Real model processing is disabled.')
    if not config.enabled:
        return result
    failure = None
    try:
        context = Context(threading.Event(), time.monotonic() + 30)
        _metadata(config, context)
        _dependencies(context)
    except Exception as exc:
        failure = _safe_failure(exc, 'preflight')
    if failure is not None:
        result['detail'] = 'Real model assets or dependencies are unavailable or incompatible.'
        return result
    result.update({name: True for name in names})
    result.update(processing_ready=True, detail='Model assets found; runtime probe required.')
    return result


@contextmanager
def waiting_gpu_lease(context, directory):
    """Wait cooperatively for the exact lease used by the unchanged A assembly."""
    from meettrace_inference.lifecycle import Busy, gpu_lease
    owner = None
    while owner is None:
        context.check()
        candidate = gpu_lease(context, directory)
        try:
            candidate.__enter__()
        except Busy:
            context.stop.wait(min(.1, max(0, context.deadline - time.monotonic())))
        else:
            owner = candidate
    try:
        context.check()
        yield
    finally:
        owner.__exit__(None, None, None)


def _release_speaker(service):
    """Detach the owned encoder; the caller drops the service before collecting."""
    # A constructor can fail after allocating CUDA tensors but before returning
    # its service; its traceback was scrubbed before entering this cleanup.
    torch = sys.modules.get('torch')
    if service is not None:
        embedder = getattr(service, 'embedder', None)
        if embedder is not None:
            torch = getattr(embedder, 'torch', None)
            if hasattr(embedder, 'encoder'):
                embedder.encoder = None
            service.embedder = None
    return torch


def preflight(config, context):
    """Child-only full assets, tensor metadata, CPU TCN and CUDA dependency probe.

    GPU model loading remains stage-local and strict. This probe does not claim
    that every input fits CTC's frame/state budget or the available GPU memory.
    """
    failure = None
    versions = None
    try:
        context = _context(config, context)
        versions, locks, expected = _metadata(config, context)
        _dependencies(context)
        from meettrace_inference.bundle import preflight as bundle_preflight
        from meettrace_inference.runtime import prepare_torch
        from meettrace_vad.tcn_runtime import build_service as build_vad
        bundle_preflight(config.bundle_path, context)
        _speaker_assets(config, locks['speaker'], context, hashes=True)
        vad = build_vad(config.vad_model_path, device='cpu')
        if vad.version != versions.vad:
            raise ValueError('selected VAD version changed')
        del vad
        with waiting_gpu_lease(context, config.gpu_lease_directory):
            torch = prepare_torch(context)
            gc.collect()
            torch.cuda.empty_cache()
        _check_locks(expected, context)
        context.check()
    except Exception as exc:
        failure = _safe_failure(exc, 'preflight')
    if failure is not None:
        raise failure from None
    return versions


class _AssemblyStage:
    def __init__(self, adapter, config, expected, stage):
        self.adapter, self.config, self.expected, self.stage = adapter, config, expected, stage
        self.version = adapter.version

    def __call__(self, *args):
        from meettrace_inference.lifecycle import Busy
        context = args[-1]
        failure = None
        while True:
            context.check()
            try:
                _check_locks(self.expected, context)
                # Assembly itself acquires the deployment lease. Retrying only
                # Busy preserves all of its source, budget and release checks.
                result = self.adapter(*args)
                _check_locks(self.expected, context)
                return result
            except Busy:
                context.stop.wait(min(.1, max(0, context.deadline - time.monotonic())))
            except Exception as exc:
                failure = _safe_failure(exc, self.stage)
                break
        raise failure from None


class _SpeakerStage:
    def __init__(self, config, version, expected, factory):
        self.config, self.version, self.expected, self.factory = config, version, expected, factory

    def __call__(self, recording, speech, context):
        failure, result = None, None
        try:
            _check_locks(self.expected, context)
            if speech.model_version != _locks(context)[0]['speaker']['input_vad']:
                raise ValueError('speaker input VAD version differs')
            with waiting_gpu_lease(context, self.config.gpu_lease_directory):
                service = None
                try:
                    context.check()
                    service = self.factory(self.config.speaker_repository, device='cuda:0')
                    if service.version != self.version:
                        raise ValueError('selected speaker version differs')
                    result = service(recording, speech, context)
                    _check_locks(self.expected, context)
                    context.check()
                except BaseException as exc:
                    failure = _safe_failure(exc, 'speaker')
                finally:
                    try:
                        torch = _release_speaker(service)
                        service = None
                        gc.collect()
                        if torch is not None:
                            torch.cuda.empty_cache()
                    except BaseException as exc:
                        release_failure = _safe_failure(exc, 'speaker')
                        if failure is None:
                            failure = release_failure
                    service = None
        except Exception as exc:
            failure = _safe_failure(exc, 'speaker')
        if failure is not None:
            raise failure from None
        return result


def create_model_services(config, context=None, *, summary_config=None, _factories=None):
    """Build CPU VAD and lazy ASR/alignment/speaker services inside a worker.

    Factories are an internal test seam, never selected through HTTP or config.
    Real summaries are independently configured and never fabricated.
    """
    failure = None
    services = None
    try:
        context = _context(config, context)
        versions, locks, expected = _metadata(config, context)
        from meettrace_inference.service import Assembly
        from meettrace_vad.tcn_runtime import build_service as build_vad
        from meettrace_speaker.embedder import build_service as build_speaker
        from ..transcript import TranscriptMergeService
        factories = _factories or {}
        assembly = factories.get('assembly', Assembly)(config.bundle_path, context,
                                                       lease_dir=config.gpu_lease_directory)
        vad = factories.get('vad', build_vad)(config.vad_model_path, device='cpu')
        transcript = factories.get('transcript', TranscriptMergeService)()
        if (vad.version != versions.vad or transcript.version != versions.transcript
                or assembly.asr.version != versions.asr or assembly.alignment.version != versions.alignment):
            raise ValueError('selected service versions differ')
        summary = None
        if summary_config is not None and summary_config.enabled:
            from ..summary.runtime import create_deferred_summary_service
            summary = create_deferred_summary_service(summary_config)
            versions = versions.model_copy(update={'summary': summary.version})
        services = Services(versions=versions, vad=vad,
                            asr=_AssemblyStage(assembly.asr, config, expected, 'asr'),
                            alignment=_AssemblyStage(assembly.alignment, config, expected, 'alignment'),
                            speaker=_SpeakerStage(config, versions.speaker, expected,
                                                  factories.get('speaker', build_speaker)),
                            transcript=transcript, summary=summary)
        _check_locks(expected, context)
    except Exception as exc:
        failure = _safe_failure(exc, 'preflight')
    if failure is not None:
        raise failure from None
    return services


def close_model_services(services):
    """GPU stages have already released their models; child exit releases CPU VAD."""
    gc.collect()


build_services = create_model_services
