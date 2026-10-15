"""Separate experiment identity; no legacy source directory changes."""
import json
from pathlib import Path
from meettrace_asr.config import canonical_hash,dataset_path
from meettrace_data.io import digest
from meettrace_alignment.config import POLICY as V1_POLICY
from meettrace_alignment_audit.protocol import sources as audit_sources
ROOT=Path(__file__).resolve().parent
LOCK=json.loads((ROOT/'model.lock.json').read_text(encoding='utf8'))
PROTOCOL={
 'name':'robust-libri-ctc-comparison-v1','default_change':False,
 'smoke':'same fixed 107 audited word IDs; deduplicated original native source windows; full original window targets; sample metadata only, no reference body/time as input',
 'base_smoke':'frozen B source-window results; actual base c24/d2 spotcontrols must reproduce all public/character/path outputs',
 'full':'four native dev recordings, same 26s core +/-2s acoustic windows and original global CTC/gates; 13307 original words',
 'grid':'valid convolution RF400 stride320 center199.5; no padding, stretching or time substitution',
 'processor':'official Robust-Libri layer norm processor, normalize=true, 16k, right padding side, padding=false; pass complete input attention_mask to model',
 'inference':'float32 CUDA:0 eager eval seed0 deterministic, TF32 off, no autocast/CPU fallback; use safetensors/local_files_only',
 'inference_config_overrides':{},
 'diagnostic':'reference only after fixed-case and full predictions completely published/validated; global/local lexical-equal raw/candidate times are automatic-reference consistency, not manual accuracy',
 'limitations':'Same gates across differently calibrated model posteriors are a control only. Source-window fixed-case coverage is not full-recording coverage. Greedy is the same acoustic model. No subjective listening/default replacement.',
}


def model_path():return dataset_path('Dataset/checkpoints/alignment/wav2vec2-large-robust-ft-libri-960h/'+LOCK['revision'])


def sources():
    paths=[*ROOT.glob('*.py'),*ROOT.glob('*.json'),ROOT.parent/'run_robust_alignment.py']
    return {**audit_sources(),**{str(p.relative_to(ROOT.parent)).replace('\\','/'):digest(p) for p in sorted(paths)}}


def identity():return canonical_hash({'protocol':PROTOCOL,'v1_policy':V1_POLICY,'model_lock':LOCK,'source_sha256':sources(),'reused_audit_source_sha256':audit_sources()})


def version(phase):
    if phase not in ('smoke','full'):raise ValueError('unknown comparison phase')
    return 'robust-libri-'+phase+'-'+identity()[:32]
