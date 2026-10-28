"""Immutable, serializable configuration for explicitly enabled model workers."""
from dataclasses import dataclass, fields
import math
import os
from pathlib import Path

from ..settings import StartupConfigurationError


REPOSITORY = Path(__file__).resolve().parents[4]


@dataclass(frozen=True)
class ModelServiceConfig:
    enabled: bool = False
    job_timeout: float = 1800.0
    bundle_path: Path = REPOSITORY / 'Dataset/bundles/medium-hf-v1'
    vad_model_path: Path = REPOSITORY / 'SystemCode/models/vad/candidates/tcn.npz'
    speaker_repository: Path = REPOSITORY
    gpu_lease_directory: Path = REPOSITORY / 'Dataset/runtime/inference-gpu-leases'

    def __post_init__(self):
        if (type(self.enabled) is not bool or type(self.job_timeout) not in (int, float)
                or not math.isfinite(self.job_timeout) or not 0 < self.job_timeout <= 21600):
            raise StartupConfigurationError('Invalid model worker enablement or deadline settings.')
        for name in ('bundle_path', 'vad_model_path', 'speaker_repository', 'gpu_lease_directory'):
            raw = getattr(self, name)
            if not isinstance(raw, (str, Path)) or not str(raw).strip():
                raise StartupConfigurationError('Invalid model runtime asset configuration.')
            value = Path(raw)
            if '..' in value.parts:
                raise StartupConfigurationError('Invalid model runtime asset configuration.')
            if name == 'gpu_lease_directory' and not value.is_absolute():
                raise StartupConfigurationError('Shared GPU lease directory must be absolute.')
            object.__setattr__(self, name, value if value.is_absolute() else REPOSITORY / value)

    @classmethod
    def from_environment(cls, environ=None, *, enabled=None):
        values = os.environ if environ is None else environ
        try:
            raw = values.get('MEETTRACE_MODEL_SERVICES', 'false').lower()
            if raw not in ('true', 'false', '1', '0'):
                raise ValueError('invalid enablement')
            kwargs = {'enabled': raw in ('true', '1') if enabled is None else enabled,
                      'job_timeout': float(values.get('MEETTRACE_MODEL_TIMEOUT_SECONDS', '1800'))}
            variables = {'bundle_path': 'MEETTRACE_MODEL_BUNDLE_PATH',
                         'vad_model_path': 'MEETTRACE_VAD_MODEL_PATH',
                         'speaker_repository': 'MEETTRACE_SPEAKER_REPOSITORY',
                         'gpu_lease_directory': 'MEETTRACE_GPU_LEASE_DIRECTORY'}
            for name, variable in variables.items():
                if variable in values:
                    if not values[variable].strip():
                        raise ValueError('blank asset path')
                    kwargs[name] = Path(values[variable])
            return cls(**kwargs)
        except (TypeError, ValueError, OSError):
            raise StartupConfigurationError('Invalid model runtime environment settings.') from None

    def to_dict(self):
        return {field.name: str(value) if isinstance(value, Path) else value
                for field in fields(self) for value in (getattr(self, field.name),)}

    @classmethod
    def from_dict(cls, data):
        if type(data) is not dict or set(data) != {field.name for field in fields(cls)}:
            raise StartupConfigurationError('Invalid serialized model runtime settings.')
        return cls(**data)


ProcessingConfig = ModelServiceConfig
