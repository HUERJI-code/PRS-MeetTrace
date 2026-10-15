"""Independent immutable protocol and source identity."""
from pathlib import Path
from meettrace_asr.config import canonical_hash
from meettrace_data.io import digest
from meettrace_alignment.config import POLICY
from meettrace_robust_alignment.config import sources as old_sources,LOCK
ROOT=Path(__file__).resolve().parent
PROTOCOL={
 'name':'robust-native-source-ctc-v1','default_change':False,
 'targets':'Unmodified native 30-second source text and all original word IDs, order, ASR version; no reference or coarse segment input',
 'acoustic':'Original Robust Runtime and processor, float32 CUDA eager deterministic; RF400/stride320 valid grid; 26s core +/-2s within each exact native PCM slice',
 'alignment':'Independent original standard CTC per native source; original normalization and every quality gate unchanged; exact sample offset restoration, no clamp/fallback or extra rejection gate',
 'fixed':'Union of frozen 19 source-disjoint IDs and original reference-assisted 107 IDs: 125 words/86 deduplicated windows; reproduce old 81 source windows word/char/CTC exactly excluding version',
 'full':'All 212 native source windows and 13307 original words, after complete fixed publication and review; compare against previous Robust global 7658 candidates',
 'diagnostic':'Reference bodies only after complete fixed/full validation; all 19 and 107 cases retained; global/native-local raw/candidate common/new/lost and all tails',
 'limitations':'Source containment is constructed, not accuracy. Automatic reference/editpath and same-model greedy are supporting evidence, not human truth. Boundary good candidates may be lost. No subjective listening or default replacement.',
}

def sources():
    paths=[*ROOT.glob('*.py'),*ROOT.glob('*.json'),ROOT.parent/'run_source_alignment.py']
    return {**old_sources(),**{str(p.relative_to(ROOT.parent)).replace('\\','/'):digest(p) for p in sorted(paths)}}

def identity():return canonical_hash({'protocol':PROTOCOL,'policy':POLICY,'model_lock':LOCK,'sources':sources()})
def version():return 'robust-native-source-'+identity()[:32]
