import json
import os
from pathlib import Path
from typing import Literal
from pydantic import BaseModel, ConfigDict, model_validator
from meettrace_asr.config import canonical_hash, LOCK, Config as InferenceConfig
from meettrace_asr.native import POLICY
from meettrace_data.io import DataError, digest, secure_path


class TrainConfig(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, frozen=True, validate_default=True)
    schema_version: Literal['whisper-full-ft-v1'] = 'whisper-full-ft-v1'
    seed: Literal[0] = 0
    epochs: Literal[3] = 3
    batch_size: Literal[2] = 2
    accumulation: Literal[4] = 4
    learning_rate: Literal[0.00001] = 0.00001
    warmup_updates: Literal[10] = 10
    weight_decay: Literal[0.01] = 0.01
    max_grad_norm: Literal[1.0] = 1.0
    checkpoint_every: Literal[25] = 25
    wall_seconds: Literal[7200] = 7200
    patience_epochs: Literal[2] = 2
    precision: Literal['bf16-autocast-fp32-parameters'] = 'bf16-autocast-fp32-parameters'
    target_policy: Literal['english-transcribe-no-timestamps-raw-lexical-v1'] = 'english-transcribe-no-timestamps-raw-lexical-v1'
    partition_policy: Literal['integer-latest-safe-endpoint-15-30-v1'] = 'integer-latest-safe-endpoint-15-30-v1'

    @model_validator(mode='before')
    @classmethod
    def exact_numbers(cls, value):
        if isinstance(value, dict):
            defaults = cls.model_fields
            for key, item in value.items():
                if key in defaults and isinstance(defaults[key].default, (int, float)):
                    if type(item) is not type(defaults[key].default):
                        raise ValueError('exact numeric types required')
        return value

    def identity(self):
        return canonical_hash({'training': self.model_dump(), 'base_lock': LOCK,
                               'inference_config': InferenceConfig().model_dump(), 'native_policy': POLICY})


def sources():
    root = Path(__file__).parent
    result = {'meettrace_whisper_finetune/' + p.name: digest(p) for p in sorted(root.glob('*.py'))}
    result['run_whisper_finetune.py'] = digest(root.parent / 'run_whisper_finetune.py')
    return result


def configure_environment(cache):
    if os.environ.get('CUBLAS_WORKSPACE_CONFIG') not in (None, ':4096:8'):
        raise DataError('incompatible CUBLAS workspace')
    os.environ.update(HF_HOME=str(cache), HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1',
                      CUBLAS_WORKSPACE_CONFIG=':4096:8')


def load_json(path):
    path = secure_path(path)
    if not path.is_file() or path.stat().st_size > 16 * 1024**2:
        raise DataError('JSON input exceeds bound or is not a file')
    return json.loads(path.read_text(encoding='utf8'))
