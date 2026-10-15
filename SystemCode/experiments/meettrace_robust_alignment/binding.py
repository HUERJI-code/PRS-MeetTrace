"""Reference-free prediction inputs and immutable old-result bindings."""
from meettrace_asr.config import dataset_path,canonical_hash
from meettrace_alignment.dev import bind_native,read
from meettrace_alignment.window_experiment import bind_baseline,source_groups
from meettrace_alignment.window_diagnostics import load_predictions
from meettrace_data.io import DataError,digest
from meettrace_data.manifest import REPOSITORY
from .config import ROOT


def inputs(context):
    lock=read(ROOT/'binding.json')
    if (digest(REPOSITORY/'SystemCode/experiments/ctc-alignment-failure-audit.summary.json')!=lock['audit_report_file_sha256']
            or digest(ROOT/'fixed-cases.json')!=lock['fixed_cases_file_sha256']
            or digest(REPOSITORY/'SystemCode/experiments/ctc-source-window-comparison.summary.json')!=lock['window_comparison_report_file_sha256']):
        raise DataError('frozen diagnostic/case/base report binding differs')
    audit=dataset_path('Dataset/runs/alignment/ctc-failure-evidence-v1')
    if digest(audit/'summary.json')!=lock['audit_summary_file_sha256']:raise DataError('frozen audit summary differs')
    # Hash original sample bytes, never parse their reference/context body in inference.
    for mid,expected in lock['audit_sample_files_sha256'].items():
        if digest(audit/(mid+'.samples.json'))!=expected:raise DataError('frozen sample provenance differs')
    cases=read(ROOT/'fixed-cases.json')['cases']
    if len(cases)!=107 or len({(c['meeting_id'],c['word_id']) for c in cases})!=107:
        raise DataError('fixed 107 case identities differ')
    bound,native=bind_native(context);baseline,base_binding=bind_baseline(context)
    run=dataset_path('Dataset/runs/alignment/native-source-window-ab-v1')
    if digest(run/'prediction-summary.json')!=lock['window_prediction_summary_file_sha256']:
        raise DataError('frozen source-window base summary differs')
    published,timelines=load_predictions(run,bound,baseline,native,base_binding,context)
    source={}
    for item in bound:
        mid=item.recording.meeting_id
        groups=list(source_groups(item));by_id={w.word_id:i for i,w in enumerate(item.recognition.words)}
        original_sources=[j for j,(_,_,ws) in enumerate(groups) for _ in ws]
        for c in [c for c in cases if c['meeting_id']==mid]:
            if (set(c)!= {'meeting_id','word_id','source_index'} or c['word_id'] not in by_id
                    or type(c['source_index']) is not int or c['source_index']!=original_sources[by_id[c['word_id']]]):
                raise DataError('fixed case does not belong to native source window')
        b=read(run/(mid+'.B.diagnostics.json'))
        if canonical_hash(b)!=next(m for m in published['meetings'] if m['meeting_id']==mid)['arms']['B']['diagnostics_sha256']:
            raise DataError('frozen source-window base diagnostics differ')
        source[mid]={'groups':groups,'timeline':timelines[mid]['B'],'diagnostics':b}
    if set(c['meeting_id'] for c in cases)!={i.recording.meeting_id for i in bound}:raise DataError('fixed case dev meetings differ')
    context.check()
    return bound,native,baseline,base_binding,source,cases
