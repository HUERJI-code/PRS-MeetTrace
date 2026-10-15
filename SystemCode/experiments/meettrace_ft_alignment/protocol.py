"""Reference-free identities and strict, independently versioned experiment binding."""
import json
import subprocess
from pathlib import Path
from meettrace_asr.config import canonical_hash
from meettrace_data.io import DataError, digest
from meettrace_data.manifest import REPOSITORY

ROOT = Path(__file__).parent
MEETINGS = tuple('ES2011' + c for c in 'abcd')
TRAIN = 'Dataset/runs/whisper-finetune/first-v2'
CHECKPOINT = TRAIN + '/checkpoints/step-000066-6c0b0be4668148cfa72364b880ec18e6'
EPOCH = TRAIN + '/evaluations/epoch-1-b1b606c346994c7bbc87b9e3051e7f20'
BASELINE = 'Dataset/runs/alignment/robust-libri-full-dev-v1'
MODEL_VERSION = 'whisper-small-ft-native-e7c728a8c927b99fae919b488c4bd926'
PROTOCOL = {
    'name': 'best-ft-native-robust-global-v1',
    'intervention': 'Only Whisper weights and resulting native text change',
    'decode': 'original FP16 eager timestamp-seek native 212 nonoverlapping windows',
    'alignment': 'original Robust F32 fullaudio emissions and standard global CTC; all gates unchanged',
    'control': 'fresh emissions array equality, then all original native words/characters/CTC/resources equality',
    'reference_barrier': 'all four ASR and both-arm global predictions published and revalidated before references',
    'matching': 'each arm lexical edit path independently; compare stable reference token indices, never hypothesis IDs',
    'limits': 'candidate coverage is not timing accuracy; automatic reference and repeated-word edit ambiguity retained',
    'stages': ['asr', 'smoke-ES2011a', 'full-ES2011bcd', 'diagnose'],
}


def read(path):
    return json.loads(Path(path).read_text(encoding='utf8'))


def sources():
    paths = [*ROOT.glob('*.py'), *ROOT.glob('*.json'), ROOT.parent / 'run_ft_alignment.py']
    return {p.relative_to(ROOT.parent).as_posix(): digest(p) for p in sorted(paths)}


def identity():
    return canonical_hash({'protocol': PROTOCOL, 'sources': sources()})


def frozen_tree():
    head = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=REPOSITORY, text=True).strip()
    dirty = subprocess.check_output(['git', 'status', '--porcelain'], cwd=REPOSITORY, text=True)
    if dirty.strip():
        raise DataError('formal experiment requires clean committed source')
    return {'code_sha': head, 'source_sha256': sources(), 'identity_sha256': identity()}


def verify_files(root, expected, context=None):
    for relative, sha in expected.items():
        if context is not None:
            context.check()
        path = root / relative
        if not path.is_file() or digest(path) != sha:
            raise DataError('bound file absent or changed: ' + relative)


def validate(context):
    """Hash-only reference provenance; no reference body parsing here."""
    context.check()
    lock = read(ROOT / 'binding.json')
    verify_files(REPOSITORY, lock['files'], context)
    checkpoint = REPOSITORY / CHECKPOINT
    if sorted(p.name for p in checkpoint.iterdir()) != sorted(lock['checkpoint_files']):
        raise DataError('checkpoint file set changed')
    manifest = read(checkpoint / 'manifest.json')
    run = read(REPOSITORY / TRAIN / 'run.json')
    from meettrace_whisper_finetune.config import sources as training_sources
    if training_sources() != run['binding']['source_sha256']:
        raise DataError('original training source differs')
    from meettrace_whisper_finetune.evaluation import verify_model_configs, weight_identity
    verify_model_configs(checkpoint)
    weight = weight_identity(checkpoint, run['binding'])
    if 'whisper-small-ft-native-' + canonical_hash(weight)[:32] != MODEL_VERSION:
        raise DataError('selected fine-tuned model identity changed')
    context.check()
    return run['binding'], manifest
