"""Predeclared sampling, gate ablations and component-oracle protocol."""
from pathlib import Path
from meettrace_asr.config import canonical_hash
from meettrace_data.io import digest
ROOT=Path(__file__).resolve().parent
PROTOCOL={
 'name':'ctc-failure-evidence-v1','seed':'meettrace-failure-audit-20261015-v1','per_meeting_per_stratum':3,
 'strata':['unsupported','span_blank','low_peak','geo_only_near_035','geo_only_far_035','repeated_failed','global_edit_failed','local_edit_failed','passed_control'],
 'selection':'ascending SHA256(seed|meeting|stratum|word_id), first k; deduplicate union; no manual picks; reference-assisted edit strata disclosed',
 'ablations':{'v1':{},'no_geo':{'geo':None},'geo_020':{'geo':.20},'no_peak_negative_control':{'peak':None},
              'no_duration':{'duration':False},'no_posterior_joint_stress':{'geo':None,'peak':None}},
 'no_publication':'No new WordTimeline, no public/default policy change, no ASR/model training/inference; gates are diagnosis only',
 'word_reference':'global and native-window midpoint-filtered lexical opcode labels; repeated/edit-path disagreement remains uncertain; auto reference is not manual gold',
 'greedy':'same cached acoustic model argmax CTC collapse, not independent truth; exact word interval intersects candidate interval expanded by .25s; no midpoint closeness claim',
 'greedy_wer':'frozen ASR scorer/normalizer on all cached global-emission greedy words, no LM; diagnostic decoder under this emission/window protocol, not a new ASR baseline or official benchmark',
 'stability_seconds':.20,'reference_near_seconds':.20,'greedy_near_seconds':.25,
 'oracle':{'windows_per_meeting':2,'eligible':'exclude first/last source windows; >=20 supported ASR words and >=20 reference words fully in 2s core',
  'selection':'ascending SHA256(seed|meeting|oracle|source_index), first 2',
  'target':'reference midpoint inside source window, start/agent/source-index order; unchanged normalization/gates on same cached A valid-support emissions',
  'comparison':'local lexical equal pairs whose reference interval fully inside [source+2s,end-2s]; separate unique-token + >=3-token equal-block + no positive other-speaker lexical overlap subset',
  'meaning':'reference-assisted component intervention only; never normal inference or system improvement'},
 'clips':'sample original candidate +/-2s and full native source window; show raw/greedy/reference/context/scores; no subjective listening',
 'categories':'supportive rule evidence only, not proven causes; population and stratified sample distributions reported separately',
}


def sources():
    paths=[*ROOT.glob('*.py'),*ROOT.glob('*.json'),ROOT.parent/'run_alignment_audit.py']
    return {str(p.relative_to(ROOT.parent)).replace('\\','/'):digest(p) for p in sorted(paths)}


def identity():return canonical_hash({'protocol':PROTOCOL,'sources':sources()})
