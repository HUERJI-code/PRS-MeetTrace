"""Portable candidate identity, frozen runtime policy and source fingerprints."""
import json
import subprocess
from pathlib import Path
from meettrace_asr.config import canonical_hash
from .config import Config
from .decode_control import POLICY as DECODE_POLICY
from meettrace_asr.native import POLICY as NATIVE_POLICY
from meettrace_alignment.config import POLICY as CTC_POLICY
from meettrace_data.io import DataError, digest, secure_path
from meettrace_data.manifest import REPOSITORY

ROOT = Path(__file__).parent
ASR_PREFIX = 'whisper-medium-ft-v5-'
ASR_VERSION = ASR_PREFIX + canonical_hash(json.loads((ROOT/'selection.lock.json').read_text(encoding='utf8'))['weight_identity'])[:32]
VERSIONS = {'torch':'2.10.0','transformers':'4.57.6','safetensors':'0.7.0','numpy':'2.3.4',
            'tokenizers':'0.22.2','huggingface-hub':'0.36.2'}
POLICY = {'schema':'meettrace-inference-candidate-v1','native':NATIVE_POLICY,'decode_control':DECODE_POLICY,
    'asr_config':Config().model_dump(),'ctc':CTC_POLICY,
    'robust_config_overrides':{},'robust_attention_mask':'complete all-one unpadded single-audio mask',
    'max_audio_bytes':200*1024**2,'max_words':50000,'max_text_characters':2000000,
    'max_json_bytes':64*1024**2,'max_output_bytes':256*1024**2,'max_gpu_allocated_bytes':26*1024**3,
    'default_deadline_seconds':1800,'maximum_deadline_seconds':21600,
    'device':'cuda:0','residency':'Whisper FP16 then release, Robust F32 then release',
    'candidate_warning':'aligned is a heuristic acoustic candidate; failed has two null times; uncertainty and known long tails remain',
    'deadline_warning':'cooperative checks; loading, hashing and CUDA kernels are not hard-interruptible',
    'lease_warning':'only cooperating callers sharing this deployment lease directory are coordinated'}


def load_json(path, limit=16*1024**2):
    path=secure_path(path)
    if not path.is_file() or path.stat().st_size>limit:
        raise DataError('missing or oversized JSON')
    return json.loads(path.read_text(encoding='utf8'))


def sources():
    paths=[*ROOT.glob('*.py'),*ROOT.glob('*.json'),ROOT.parent/'run.py']
    paths += list(ROOT.parent.glob('requirements-*.txt'))
    paths += list((REPOSITORY/'SystemCode/models/asr/meettrace_asr').glob('*.py'))
    paths += list((REPOSITORY/'SystemCode/models/alignment/meettrace_alignment').glob('*.py'))
    paths += [REPOSITORY/'SystemCode/models/asr/model.lock.json',REPOSITORY/'SystemCode/models/alignment/model.lock.json']
    paths += list((REPOSITORY/'SystemCode/data/meettrace_data').glob('*.py'))
    paths += list((REPOSITORY/'SystemCode/backend/meettrace_contracts').glob('*.py'))
    paths += [REPOSITORY/'SystemCode/backend/meettrace_backend/pipeline/contracts.py']
    return {p.relative_to(REPOSITORY).as_posix():digest(p) for p in sorted(set(paths))}


def source_identity():
    return canonical_hash({'policy':POLICY,'sources':sources()})


def code_stamp():
    # Git is optional provenance, never a production compatibility requirement.
    try:
        head=subprocess.check_output(['git','rev-parse','HEAD'],cwd=REPOSITORY,text=True,stderr=subprocess.DEVNULL).strip()
        dirty=bool(subprocess.check_output(['git','status','--porcelain'],cwd=REPOSITORY,text=True,stderr=subprocess.DEVNULL).strip())
    except (OSError,subprocess.CalledProcessError):head,dirty=None,None
    return {'code_sha':head,'working_tree_dirty':dirty,
            'source_identity_sha256':source_identity(),'source_sha256':sources()}


def verify_stamp(stamp):
    if source_identity()!=stamp['source_identity_sha256'] or sources()!=stamp['source_sha256']:
        raise DataError('execution source changed during inference')


def alignment_version(bundle_identity):
    return 'robust-global-candidate-v1-'+canonical_hash({'bundle':bundle_identity,
        'policy':POLICY,'source_identity':source_identity()})[:32]
