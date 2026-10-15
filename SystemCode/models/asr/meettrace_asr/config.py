"""Frozen baseline configuration and local artifact identity."""
import hashlib
import json
from pathlib import Path
from pydantic import BaseModel, ConfigDict, model_validator
from typing import Literal
from meettrace_data.io import DataError, secure_path
from meettrace_data.manifest import REPOSITORY

MODULE = Path(__file__).resolve().parents[1]
LOCK = json.loads((MODULE / 'model.lock.json').read_text(encoding='utf8'))


def canonical_hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                     allow_nan=False).encode()).hexdigest()


class Config(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, frozen=True, validate_default=True)
    model_id: Literal['openai/whisper-small'] = 'openai/whisper-small'
    revision: Literal['973afd24965f72e36ca33b3055d56a652f456b4d'] = LOCK['revision']
    device: Literal['cuda:0', 'cpu'] = 'cuda:0'
    dtype: Literal['float16', 'float32'] = 'float16'
    chunk_seconds: Literal[30] = 30
    language: Literal['english'] = 'english'
    task: Literal['transcribe'] = 'transcribe'
    num_beams: Literal[1] = 1
    do_sample: Literal[False] = False
    max_new_tokens: Literal[440] = 440
    seed: Literal[0] = 0
    normalizer: Literal['english-ascii-v1'] = 'english-ascii-v1'

    @model_validator(mode='before')
    @classmethod
    def exact_types(cls, value):
        if isinstance(value, dict):
            for key in ('chunk_seconds', 'num_beams', 'max_new_tokens', 'seed'):
                if key in value and type(value[key]) is not int:
                    raise ValueError('integer config values require exact integers')
            if 'do_sample' in value and type(value['do_sample']) is not bool:
                raise ValueError('do_sample requires boolean')
        return value

    def identity(self):
        return canonical_hash({'config': self.model_dump(), 'model_lock': LOCK})

    def checked(self):
        if self.device == 'cpu' and self.dtype != 'float32':
            raise DataError('CPU requires explicitly selected float32')
        return self


def dataset_path(relative):
    raw = Path(relative)
    if raw.is_absolute() or '..' in raw.parts:
        raise DataError('path must be repository relative inside Dataset')
    path = secure_path(REPOSITORY / raw)
    if not path.is_relative_to(secure_path(REPOSITORY / 'Dataset')):
        raise DataError('path must be inside ignored Dataset')
    return path


def model_path():
    return dataset_path('Dataset/checkpoints/asr/whisper-small/' + LOCK['revision'])
