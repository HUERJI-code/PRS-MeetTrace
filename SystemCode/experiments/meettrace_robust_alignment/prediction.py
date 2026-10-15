"""Normal predictions: original PCM/native targets only, never reference bodies."""
import gc
import time
import wave
from meettrace_asr.config import canonical_hash
from meettrace_alignment.cli import speech_for,statistics,source_hashes,source_window_review
from meettrace_alignment.runtime import Runtime as BaseRuntime,CtcAlignmentService,preflight
from meettrace_alignment.ctc import targets,budget
from meettrace_alignment.config import POLICY
from meettrace_alignment.window_experiment import FixedEmissions,restore_window,save_emissions,compare_predictions
from meettrace_alignment.dev import read
from meettrace_contracts import WordTimeline
from meettrace_backend.pipeline.contracts import Recording,Recognition
from meettrace_data.io import DataError,digest,write_json
from .config import ROOT,PROTOCOL,LOCK,identity,version,sources
from .binding import inputs


def crop(item,index,out):
    chunk=item.chunks[index];start,end=chunk['start_sample'],chunk['end_sample']
    name=item.recording.meeting_id+f'.source-{index:03d}.wav';path=out/name
    with wave.open(str(item.recording.normalized_path),'rb') as audio:
        audio.setpos(start);raw=audio.readframes(end-start)
    if len(raw)!=(end-start)*2:raise DataError('Robust comparison source crop truncated')
    if path.exists():
        with wave.open(str(path),'rb') as audio:
            if (audio.getnchannels()!=1 or audio.getsampwidth()!=2 or audio.getframerate()!=16000
                    or audio.getnframes()!=end-start or audio.readframes(end-start)!=raw):
                raise DataError('existing comparison source crop differs')
    else:
        with wave.open(str(path),'wb') as audio:
            audio.setparams((1,2,16000,0,'NONE','not compressed'));audio.writeframes(raw)
    return Recording(meeting_id=item.recording.meeting_id,duration_sec=(end-start)/16000,normalized_path=path,
        normalized_sha256=digest(path),normalized_samples=end-start)


def source_prediction(runtime,item,index,source,out,context,phase):
    start,end,words=source['groups'][index];rec=crop(item,index,out)
    hyp=Recognition(meeting_id=rec.meeting_id,duration_sec=rec.duration_sec,model_version=item.recognition.model_version,words=words)
    service=CtcAlignmentService(runtime,hyp.model_version)
    if phase is not None:service.version=version(phase)
    local,diagnostic=service.align(rec,speech_for(rec),hyp,1,context)
    public,details=restore_window(local,diagnostic,start,end,item.recording.duration_sec)
    result=WordTimeline(meeting_id=rec.meeting_id,duration_sec=item.recording.duration_sec,model_version=hyp.model_version,
        alignment_version=service.version,transcript_revision=1,words=public)
    if [(w.word_id,w.text) for w in result.words]!=[(w.word_id,w.text) for w in words]:raise DataError('source word identity changed')
    diagnostic['words']=details;diagnostic['candidate_time_axis']='original_recording'
    diagnostic.update(source_start_sample=start,source_end_sample=end)
    return result,diagnostic


def base_controls(bound,source,out,context):
    runtime=BaseRuntime(context);results=[]
    for case in read(ROOT/'binding.json')['base_spotcontrols']:
        mid,index=case['meeting_id'],case['source_index'];item=next(i for i in bound if i.recording.meeting_id==mid)
        timeline,diagnostic=source_prediction(runtime,item,index,source[mid],out,context,None)
        old=source[mid];window=old['diagnostics']['windows'][index];offset,count=window['word_offset'],window['word_count']
        if (timeline.words!=old['timeline'].words[offset:offset+count]
                or diagnostic['words']!=old['diagnostics']['words'][offset:offset+count] or diagnostic['ctc']!=window['ctc']):
            raise DataError('actual base spotcontrol differs from frozen B')
        name=mid+f'.base-control-{index:03d}.json'
        write_json(out/name,{'timeline':timeline.model_dump(),'diagnostics':diagnostic})
        results.append({**case,'exact_frozen_B_reproduction':True,'artifact_file_sha256':digest(out/name),'words':len(timeline.words)})
    proof={'cases':results,'loading_info':runtime.loading_info,'effective_inference_config':runtime.effective_inference_config}
    torch=runtime.torch;del runtime;gc.collect();torch.cuda.empty_cache();context.check()
    return proof


def fixed(runtime,bound,source,cases,out,context):
    windows=[];selected=[]
    for item in bound:
        mid=item.recording.meeting_id
        for index in sorted({c['source_index'] for c in cases if c['meeting_id']==mid}):
            context.check();started=time.perf_counter()
            timeline,diagnostic=source_prediction(runtime,item,index,source[mid],out,context,'smoke')
            name=mid+f'.source-{index:03d}'
            write_json(out/(name+'.words.json'),timeline.model_dump());write_json(out/(name+'.diagnostics.json'),diagnostic)
            windows.append({'meeting_id':mid,'source_index':index,'timeline_sha256':canonical_hash(timeline.model_dump()),
                'diagnostics_sha256':canonical_hash(diagnostic),'clip_file_sha256':digest(out/(name+'.wav')),
                'words':len(timeline.words),'candidate_words':sum(w.alignment_status=='aligned' for w in timeline.words),
                'wall_seconds':time.perf_counter()-started,'cuda_peak_allocated_bytes':diagnostic['cuda_peak_allocated_bytes'],
                'cuda_peak_reserved_bytes':diagnostic['cuda_peak_reserved_bytes']})
            new={w.word_id:w for w in timeline.words};old={w.word_id:w for w in source[mid]['timeline'].words}
            for case in [c for c in cases if c['meeting_id']==mid and c['source_index']==index]:
                def value(w):return {'alignment_status':w.alignment_status,'start_sec':w.start_sec,'end_sec':w.end_sec}
                selected.append({**case,'base_B':value(old[case['word_id']]),'robust_source':value(new[case['word_id']])})
            print(__import__('json').dumps({'phase':'fixed','meeting_id':mid,'source_index':index,'published_windows':len(windows)}),flush=True)
        if digest(item.recording.normalized_path)!=item.recording.normalized_sha256:raise DataError('original source audio changed during fixed prediction')
    if len(selected)!=107 or len(windows)!=81:raise DataError('fixed case/source coverage differs')
    return {'windows':windows,'selected_cases':sorted(selected,key=lambda r:(r['meeting_id'],r['word_id'])),'case_count':len(selected),'unique_source_windows':len(windows),
        'comparison_protocol':'source-window robust vs frozen B; not full-recording coverage'}


def common_binding(native,baseline):
    from meettrace_alignment.config import POLICY
    return {'protocol':PROTOCOL,'experiment_identity_sha256':identity(),'legacy_source_sha256':source_hashes(),
        'native_binding':native,'baseline_binding':baseline,'model_lock_sha256':canonical_hash(LOCK),'v1_quality_policy':POLICY}


def check_run_binding(summary,expected):
    if (any(summary.get(k)!=v for k,v in expected.items()) or summary.get('source_sha256')!=sources()
            or summary.get('working_tree_dirty') is not False or summary.get('all_predictions_published') is not True
            or summary.get('reference_body_accessed') is not False):
        raise DataError('normal prediction source/native/model/run binding differs')


def check_controls(controls):
    expected=read(ROOT/'binding.json')['base_spotcontrols']
    actual=[{'meeting_id':c['meeting_id'],'source_index':c['source_index']} for c in controls]
    if actual!=expected or not all(c.get('exact_frozen_B_reproduction') is True for c in controls):
        raise DataError('actual base controls must be exactly the frozen c24/d2 cases')


def selected_records(cases,outputs,source):
    records=[]
    for case in cases:
        mid,index=case['meeting_id'],case['source_index']
        original={w.word_id:w for w in source[mid]['timeline'].words}
        current={w.word_id:w for w in outputs[(mid,index)][0].words}
        def value(w):return {'alignment_status':w.alignment_status,'start_sec':w.start_sec,'end_sec':w.end_sec}
        records.append({**case,'base_B':value(original[case['word_id']]),'robust_source':value(current[case['word_id']])})
    return sorted(records,key=lambda r:(r['meeting_id'],r['word_id']))


def check_selected(records,cases,outputs,source):
    if records!=selected_records(cases,outputs,source):raise DataError('fixed selected-case summary is not derived from validated predictions')


def load_fixed(path,bound,cases,source,expected_binding,context):
    summary=read(path/'fixed-summary.json')
    check_run_binding(summary,expected_binding)
    check_controls(summary['base_controls']['cases'])
    if summary['case_count']!=107 or summary['unique_source_windows']!=81:
        raise DataError('complete frozen fixed-case prediction required')
    expected={(c['meeting_id'],c['source_index']) for c in cases};seen=set();outputs={}
    for w in summary['windows']:
        context.check();mid,index=w['meeting_id'],w['source_index'];seen.add((mid,index))
        item=next(i for i in bound if i.recording.meeting_id==mid);chunk=item.chunks[index]
        name=mid+f'.source-{index:03d}'
        timeline=WordTimeline.model_validate_json((path/(name+'.words.json')).read_text(encoding='utf8'))
        diagnostic=read(path/(name+'.diagnostics.json'))
        words=item.recognition.words[sum(len(c['text'].split()) for c in item.chunks[:index]):sum(len(c['text'].split()) for c in item.chunks[:index+1])]
        if (canonical_hash(timeline.model_dump())!=w['timeline_sha256'] or canonical_hash(diagnostic)!=w['diagnostics_sha256']
                or digest(path/(name+'.wav'))!=w['clip_file_sha256'] or timeline.alignment_version!=version('smoke')
                or timeline.model_version!=item.recognition.model_version or timeline.transcript_revision!=1
                or timeline.meeting_id!=mid or timeline.duration_sec!=item.recording.duration_sec
                or [(x.word_id,x.text) for x in timeline.words]!=[(x.word_id,x.text) for x in words]
                or diagnostic['source_start_sample']!=chunk['start_sample'] or diagnostic['source_end_sample']!=chunk['end_sample']):
            raise DataError('fixed source prediction hash/identity differs')
        outputs[(mid,index)]=(timeline,diagnostic)
    if seen!=expected or len(summary['windows'])!=81 or len(summary['selected_cases'])!=107:raise DataError('fixed source set differs')
    for control in summary['base_controls']['cases']:
        name=control['meeting_id']+f".base-control-{control['source_index']:03d}.json"
        if digest(path/name)!=control['artifact_file_sha256']:raise DataError('actual base control proof changed')
        proof=read(path/name);mid,index=control['meeting_id'],control['source_index'];old=source[mid]
        window=old['diagnostics']['windows'][index];offset,count=window['word_offset'],window['word_count']
        timeline=WordTimeline.model_validate(proof['timeline'])
        if (timeline.words!=old['timeline'].words[offset:offset+count] or proof['diagnostics']['ctc']!=window['ctc']
                or proof['diagnostics']['words']!=old['diagnostics']['words'][offset:offset+count]):
            raise DataError('actual base control content differs from frozen B')
    check_selected(summary['selected_cases'],cases,outputs,source)
    return summary,outputs


def full(runtime,bound,baseline,out,context):
    meetings=[]
    for item in bound:
        context.check();mid=item.recording.meeting_id;rec=item.recording
        preflight(rec,speech_for(rec),item.recognition,1,item.recognition.model_version,context)
        labels,_,_=targets(item.recognition.words,runtime.vocab)
        budget(max(0,(rec.normalized_samples-400)//320+1),2*len(labels)+1,POLICY['checkpoint_frames'])
        p,centers,meta=runtime.emissions(rec.normalized_path,rec.normalized_samples,context,
            lambda n,total:print(__import__('json').dumps({'phase':'full','meeting_id':mid,'acoustic_window':n,'windows':total}),flush=True))
        save_emissions(out/(mid+'.global-emissions.npz'),p,centers)
        service=CtcAlignmentService(FixedEmissions(runtime.vocab,p,centers,meta),item.recognition.model_version);service.version=version('full')
        timeline,diagnostic=service.align(rec,speech_for(rec),item.recognition,1,context)
        diagnostic['native_source_window_review']=source_window_review(timeline,item.chunks)
        write_json(out/(mid+'.words.json'),timeline.model_dump());write_json(out/(mid+'.diagnostics.json'),diagnostic)
        stats=statistics(timeline,diagnostic);stats.update(versus_base_v1=compare_predictions(baseline[mid]['timeline'],timeline),
            global_emissions_file_sha256=digest(out/(mid+'.global-emissions.npz')),
            source_disjoint=diagnostic['native_source_window_review']['aligned_candidates_disjoint_from_native_source_window'],
            maximum_source_disjoint_seconds=diagnostic['native_source_window_review']['maximum_disjoint_distance_seconds'],
            acoustic_seconds=meta['acoustic_seconds'],cuda_peak_allocated_bytes=meta['cuda_peak_allocated_bytes'],
            cuda_peak_reserved_bytes=meta['cuda_peak_reserved_bytes'])
        meetings.append(stats)
    return {'meetings':meetings,'comparison_protocol':'full-recording robust global CTC vs frozen v1 global CTC'}


def load_full(path,bound,expected_binding,fixed_sha,context):
    summary=read(path/'full-summary.json');outputs={}
    check_run_binding(summary,expected_binding)
    if (summary['fixed_summary_file_sha256']!=fixed_sha
            or [m['meeting_id'] for m in summary['meetings']]!=[i.recording.meeting_id for i in bound]):
        raise DataError('complete frozen full prediction required')
    for item,expected in zip(bound,summary['meetings'],strict=True):
        context.check();mid=item.recording.meeting_id
        timeline=WordTimeline.model_validate_json((path/(mid+'.words.json')).read_text(encoding='utf8'))
        diagnostic=read(path/(mid+'.diagnostics.json'))
        if (canonical_hash(timeline.model_dump())!=expected['timeline_sha256'] or canonical_hash(diagnostic)!=expected['diagnostics_sha256']
                or digest(path/(mid+'.global-emissions.npz'))!=expected['global_emissions_file_sha256']
                or timeline.alignment_version!=version('full') or timeline.model_version!=item.recognition.model_version
                or timeline.transcript_revision!=1 or timeline.meeting_id!=mid or timeline.duration_sec!=item.recording.duration_sec
                or [(w.word_id,w.text) for w in timeline.words]!=[(w.word_id,w.text) for w in item.recognition.words]):
            raise DataError('full prediction hash/word/version differs')
        outputs[mid]=(timeline,diagnostic)
    return summary,outputs
