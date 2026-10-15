"""Exact native PCM slices and unchanged CTC; no reference access."""
import json
import time
from meettrace_asr.config import canonical_hash
from meettrace_alignment.cli import speech_for,statistics,source_window_review
from meettrace_alignment.runtime import CtcAlignmentService,preflight
from meettrace_alignment.ctc import targets,budget
from meettrace_alignment.config import POLICY
from meettrace_alignment.window_experiment import FixedEmissions,restore_window,save_emissions,timeline_for,compare_predictions
from meettrace_alignment.dev import read
from meettrace_backend.pipeline.contracts import Recognition
from meettrace_contracts import WordTimeline
from meettrace_data.io import DataError,digest,write_json
from meettrace_robust_alignment.prediction import crop
from .config import version

def same_prediction(a,b):
    """Versions/timing metadata may differ; all public words, char paths and CTC must not."""
    return a[0].words==b[0].words and a[1]['words']==b[1]['words'] and a[1]['ctc']==b[1]['ctc']

def source_prediction(runtime,item,index,source,out,context):
    context.check();start,end,words=source['groups'][index];chunk=item.chunks[index]
    if ((start,end)!=(chunk['start_sample'],chunk['end_sample']) or [w.text for w in words]!=chunk['text'].split()):
        raise DataError('source group differs from native crop/targets')
    offset=sum(len(c['text'].split()) for c in item.chunks[:index])
    if [(w.word_id,w.text) for w in words]!=[(w.word_id,w.text) for w in item.recognition.words[offset:offset+len(words)]]:
        raise DataError('source word identity differs from native recognition')
    rec=crop(item,index,out)
    hyp=Recognition(meeting_id=rec.meeting_id,duration_sec=rec.duration_sec,model_version=item.recognition.model_version,words=words)
    preflight(rec,speech_for(rec),hyp,1,hyp.model_version,context)
    labels,_,_=targets(words,runtime.vocab)
    budget(max(0,(rec.normalized_samples-400)//320+1),2*len(labels)+1,POLICY['checkpoint_frames'])
    p,centers,meta=runtime.emissions(rec.normalized_path,rec.normalized_samples,context)
    name=rec.meeting_id+f'.source-{index:03d}'
    save_emissions(out/(name+'.emissions.npz'),p,centers)
    service=CtcAlignmentService(FixedEmissions(runtime.vocab,p,centers,meta),hyp.model_version);service.version=version()
    local,diagnostic=service.align(rec,speech_for(rec),hyp,1,context)
    public,details=restore_window(local,diagnostic,start,end,item.recording.duration_sec)
    timeline=WordTimeline(meeting_id=rec.meeting_id,duration_sec=item.recording.duration_sec,model_version=hyp.model_version,
        alignment_version=version(),transcript_revision=1,words=public)
    if [(w.word_id,w.text) for w in timeline.words]!=[(w.word_id,w.text) for w in words]:raise DataError('source word identity changed')
    # Empty targets still retain actual acoustic/cache provenance; no invented word times.
    for key in ('cuda_peak_allocated_bytes','cuda_peak_reserved_bytes','windows'):
        diagnostic[key]=meta[key]
    diagnostic['cached_emission_frames']=len(centers)
    diagnostic.update(words=details,candidate_time_axis='original_recording',source_start_sample=start,source_end_sample=end)
    return timeline,diagnostic

def selected_records(cases,outputs,baseline):
    result=[]
    for case in cases:
        mid,index=case['meeting_id'],case['source_index'];old={w.word_id:w for w in baseline[mid][0].words}
        new={w.word_id:w for w in outputs[(mid,index)][0].words}
        result.append({**case,'robust_global':old[case['word_id']].model_dump(exclude={'text'}),
            'robust_source':new[case['word_id']].model_dump(exclude={'text'})})
    return result

def execute(runtime,bound,source,cases,baseline,controls,out,context,phase,fixed_outputs=None):
    windows=[];outputs={};meetings=[];control_keys=set(controls);checked=set()
    expected={(c['meeting_id'],c['source_index']) for c in cases}
    for item in bound:
        mid=item.recording.meeting_id;all_words=[];all_details=[];owned=[];meeting_started=time.perf_counter()
        for index,(start,end,words) in enumerate(source[mid]['groups']):
            if phase=='fixed' and (mid,index) not in expected:continue
            context.check();started=time.perf_counter()
            timeline,diagnostic=source_prediction(runtime,item,index,source[mid],out,context)
            current=(timeline,diagnostic);outputs[(mid,index)]=current
            if (mid,index) in controls:
                if not same_prediction(current,controls[(mid,index)]):raise DataError('old Robust source control differs')
                checked.add((mid,index))
            if fixed_outputs is not None and (mid,index) in fixed_outputs and not same_prediction(current,fixed_outputs[(mid,index)]):
                raise DataError('full source prediction differs from published fixed stage')
            name=mid+f'.source-{index:03d}'
            write_json(out/(name+'.words.json'),timeline.model_dump());write_json(out/(name+'.diagnostics.json'),diagnostic)
            windows.append({'meeting_id':mid,'source_index':index,'start_sample':start,'end_sample':end,
                'timeline_sha256':canonical_hash(timeline.model_dump()),'diagnostics_sha256':canonical_hash(diagnostic),
                'clip_file_sha256':digest(out/(name+'.wav')),'emissions_file_sha256':digest(out/(name+'.emissions.npz')),
                'words':len(words),'candidate_words':sum(w.alignment_status=='aligned' for w in timeline.words),
                'old_robust_source_control_exact':(mid,index) in checked,'wall_seconds':time.perf_counter()-started,
                'cuda_peak_allocated_bytes':diagnostic['cuda_peak_allocated_bytes'],'cuda_peak_reserved_bytes':diagnostic['cuda_peak_reserved_bytes']})
            owned.append({'index':index,'start_sample':start,'end_sample':end,'word_offset':len(all_words),
                'word_count':len(words),'ctc':diagnostic['ctc'],'acoustic_windows':diagnostic['windows']})
            all_words.extend(timeline.words);all_details.extend(diagnostic['words'])
            print(json.dumps({'phase':phase,'meeting_id':mid,'source_index':index,'published_windows':len(windows)}),flush=True)
        if phase=='full':
            timeline=timeline_for(item,all_words,version())
            diagnostic={'words':all_details,'windows':owned,'ctc':{'source_window_paths':len(owned)},
                'alignment_seconds':time.perf_counter()-meeting_started,
                'candidate_time_axis':'original_recording','native_source_window_review':source_window_review(timeline,item.chunks)}
            write_json(out/(mid+'.words.json'),timeline.model_dump());write_json(out/(mid+'.diagnostics.json'),diagnostic)
            stats=statistics(timeline,diagnostic);stats['versus_robust_global']=compare_predictions(baseline[mid][0],timeline)
            stats['source_disjoint']=diagnostic['native_source_window_review']['aligned_candidates_disjoint_from_native_source_window']
            meetings.append(stats)
        if digest(item.recording.normalized_path)!=item.recording.normalized_sha256:raise DataError('original audio changed')
    if checked!=control_keys:raise DataError('old Robust source controls incomplete')
    if phase=='fixed' and set(outputs)!=expected:raise DataError('fixed source coverage incomplete')
    if phase=='full' and fixed_outputs is not None and not set(fixed_outputs)<=set(outputs):raise DataError('full omitted fixed windows')
    return {'windows':windows,'meetings':meetings,'selected_cases':selected_records(cases,outputs,baseline),
        'case_count':len(cases),'unique_source_windows':len(windows),'old_81_source_controls_exact':len(checked),
        'source_containment_is_constructed_not_accuracy':True}

def load_run(path,phase,bound,source,cases,baseline,controls,binding,context,fixed_sha=None):
    summary=read(path/(phase+'-summary.json'))
    if (any(summary.get(k)!=v for k,v in binding.items()) or summary.get('working_tree_dirty') is not False
            or summary.get('reference_body_accessed') is not False or summary.get('all_predictions_published') is not True
            or summary.get('phase')!=phase or summary.get('fixed_summary_file_sha256')!=fixed_sha):
        raise DataError('source prediction publication/binding differs')
    expected={(c['meeting_id'],c['source_index']) for c in cases} if phase=='fixed' else {(i.recording.meeting_id,j) for i in bound for j in range(len(i.chunks))}
    outputs={};seen=set();checked=set()
    by_mid={i.recording.meeting_id:i for i in bound}
    for record in summary['windows']:
        context.check();mid,index=record['meeting_id'],record['source_index'];key=(mid,index)
        if key not in expected or key in seen:raise DataError('source window set differs')
        seen.add(key);item=by_mid[mid];start,end,words=source[mid]['groups'][index];name=mid+f'.source-{index:03d}'
        timeline=WordTimeline.model_validate_json((path/(name+'.words.json')).read_text(encoding='utf8'));diagnostic=read(path/(name+'.diagnostics.json'))
        if (canonical_hash(timeline.model_dump())!=record['timeline_sha256'] or canonical_hash(diagnostic)!=record['diagnostics_sha256']
                or digest(path/(name+'.wav'))!=record['clip_file_sha256'] or digest(path/(name+'.emissions.npz'))!=record['emissions_file_sha256']
                or timeline.alignment_version!=version() or timeline.model_version!=item.recognition.model_version or timeline.transcript_revision!=1
                or timeline.duration_sec!=item.recording.duration_sec or timeline.meeting_id!=mid
                or [(w.word_id,w.text) for w in timeline.words]!=[(w.word_id,w.text) for w in words]
                or diagnostic['source_start_sample']!=start or diagnostic['source_end_sample']!=end
                or record['start_sample']!=start or record['end_sample']!=end or record['words']!=len(words)
                or record['candidate_words']!=sum(w.alignment_status=='aligned' for w in timeline.words)):
            raise DataError('source window hash/identity/summary differs')
        for w in timeline.words:
            if w.alignment_status=='aligned' and not start/16000<=w.start_sec<w.end_sec<=end/16000:raise DataError('source candidate escaped valid support')
        if key in controls:
            if not same_prediction((timeline,diagnostic),controls[key]):raise DataError('old Robust source control differs')
            checked.add(key)
        if record['old_robust_source_control_exact']!=(key in checked):raise DataError('source control flag differs')
        outputs[key]=(timeline,diagnostic)
    if (seen!=expected or checked!=set(controls) or summary['unique_source_windows']!=len(expected)
            or summary['case_count']!=len(cases) or summary['old_81_source_controls_exact']!=len(checked)
            or summary['selected_cases']!=selected_records(cases,outputs,baseline)):
        raise DataError('complete source publication required')
    full_outputs={}
    if phase=='full':
        if len(summary['meetings'])!=len(bound):raise DataError('complete source meetings required')
        for item,record in zip(bound,summary['meetings'],strict=True):
            mid=item.recording.meeting_id;t=WordTimeline.model_validate_json((path/(mid+'.words.json')).read_text(encoding='utf8'));d=read(path/(mid+'.diagnostics.json'))
            words=[w for j in range(len(item.chunks)) for w in outputs[(mid,j)][0].words]
            details=[w for j in range(len(item.chunks)) for w in outputs[(mid,j)][1]['words']]
            expected_windows=[];offset=0
            for j,chunk in enumerate(item.chunks):
                local,local_diag=outputs[(mid,j)];count=len(local.words)
                expected_windows.append({'index':j,'start_sample':chunk['start_sample'],'end_sample':chunk['end_sample'],
                    'word_offset':offset,'word_count':count,'ctc':local_diag['ctc'],'acoustic_windows':local_diag['windows']})
                offset+=count
            if (t!=timeline_for(item,words,version()) or d['words']!=details or statistics(t,d)!= {k:v for k,v in record.items() if k not in ('versus_robust_global','source_disjoint')}
                    or d['windows']!=expected_windows or d['ctc']!={'source_window_paths':len(expected_windows)}
                    or record['versus_robust_global']!=compare_predictions(baseline[mid][0],t)
                    or d['native_source_window_review']!=source_window_review(t,item.chunks) or record['source_disjoint']!=0):
                raise DataError('joined source timeline/summary differs')
            full_outputs[mid]=(t,d)
    elif summary['meetings']:raise DataError('fixed stage cannot claim full meeting predictions')
    return summary,outputs,full_outputs
