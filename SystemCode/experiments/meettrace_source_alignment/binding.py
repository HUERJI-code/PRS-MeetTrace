"""Validate historical publications without parsing reference/context bodies."""
from meettrace_asr.config import canonical_hash,dataset_path
from meettrace_alignment.dev import read
from meettrace_alignment.cli import source_hashes
from meettrace_data.io import DataError,digest
from meettrace_data.manifest import REPOSITORY
from meettrace_robust_alignment.binding import inputs as old_inputs
from meettrace_robust_alignment.prediction import common_binding as old_common,load_fixed,load_full
from meettrace_robust_alignment.config import sources as old_sources,identity as old_identity,ROOT as OLD_ROOT
from .config import ROOT,PROTOCOL,sources,identity

OLD_FIXED=dataset_path('Dataset/runs/alignment/robust-libri-fixed-v1')
OLD_FULL=dataset_path('Dataset/runs/alignment/robust-libri-full-dev-v1')

def union_cases(original,outliers,bound):
    by_id={}
    for case in original+outliers:
        key=(case['meeting_id'],case['word_id'])
        if key in by_id and by_id[key]!=case:raise DataError('conflicting source case identity')
        by_id[key]=case
    result=sorted(by_id.values(),key=lambda c:(c['meeting_id'],c['word_id']))
    valid={}
    for item in bound:
        offset=0
        for index,chunk in enumerate(item.chunks):
            words=item.recognition.words[offset:offset+len(chunk['text'].split())];offset+=len(words)
            valid.update({(item.recording.meeting_id,w.word_id):index for w in words})
    for c in result:
        if set(c)!={'meeting_id','word_id','source_index'} or type(c['source_index']) is not int or valid.get((c['meeting_id'],c['word_id']))!=c['source_index']:
            raise DataError('source case identity differs from native')
    return result

def inputs(context):
    lock=read(ROOT/'binding.json');hashes=lock['previous_summary_file_sha256']
    paths={'robust_report':REPOSITORY/'SystemCode/experiments/ctc-robust-libri-comparison.summary.json',
        'robust_fixed':OLD_FIXED/'fixed-summary.json','robust_full':OLD_FULL/'full-summary.json',
        'robust_diagnostic':dataset_path('Dataset/runs/alignment/robust-libri-diagnostic-v1/diagnostic-summary.json'),
        'original_107_ids':OLD_ROOT/'fixed-cases.json'}
    if (any(digest(paths[k])!=v for k,v in hashes.items()) or digest(ROOT/'outlier-cases.json')!=lock['outlier_cases_file_sha256']
            or old_sources()!=lock['previous_source_sha256'] or source_hashes()!=lock['previous_legacy_source_sha256']
            or old_identity()!=lock['previous_experiment_identity_sha256']):raise DataError('historical source/publication binding changed')
    # Preserve exploration provenance without parsing its reference or audio content.
    if any(digest(REPOSITORY/p)!=v for p,v in lock['initial_readonly_exploration_artifact_sha256'].items()):
        raise DataError('initial exploration provenance changed')
    bound,native,baseline,base_binding,source,original=old_inputs(context)
    common=old_common(native,base_binding)
    fixed_summary,fixed_outputs=load_fixed(OLD_FIXED,bound,original,source,common,context)
    full_summary,full_outputs=load_full(OLD_FULL,bound,common,digest(OLD_FIXED/'fixed-summary.json'),context)
    outliers=read(ROOT/'outlier-cases.json')['cases'];cases=union_cases(original,outliers,bound)
    if (read(ROOT/'fixed-cases.json')['cases']!=cases or len(outliers)!=19 or len(cases)!=125
            or len({(c['meeting_id'],c['source_index']) for c in cases})!=86):
        raise DataError('fixed source case coverage differs')
    selected={(c['meeting_id'],c['word_id']) for c in outliers}
    actual={(mid,w['word_id']) for mid,(_,d) in full_outputs.items() for w in d['native_source_window_review']['disjoint_words']}
    if selected!=actual:raise DataError('frozen nineteen no longer match original publication')
    binding={'protocol':PROTOCOL,'experiment_identity_sha256':identity(),'source_sha256':sources(),
        'native_binding':native,'baseline_binding':base_binding,'historical_bindings':lock}
    return bound,binding,source,cases,original,outliers,fixed_outputs,full_outputs
