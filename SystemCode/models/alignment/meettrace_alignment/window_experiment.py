"""Frozen source-window A/B experiment. No reference-body or scoring imports."""
import json
import os
from pathlib import Path
import tempfile
import time
import wave
import numpy as np
from meettrace_asr.config import canonical_hash,dataset_path
from meettrace_backend.pipeline.contracts import Recognition,Recording
from meettrace_contracts import WordTimeline,Word
from meettrace_data.io import DataError,digest,publish,secure_path,write_json
from meettrace_data.manifest import REPOSITORY
from .cli import source_hashes,speech_for,statistics,source_window_review
from .config import MODULE,POLICY,identity as v1_identity
from .ctc import candidates
from .dev import read
from .runtime import CtcAlignmentService,preflight

PROTOCOL = {
    'name':'native-source-window-ab-v1',
    'arm_a':'same whole-recording v1 emissions; independent source-window CTC on complete valid-convolution supports only',
    'arm_b':'exact native source-window PCM crop; unchanged v1 Runtime/service locally; restore integer sample offset',
    'grid':'start + 199.5 + j*320 for j < max(0,(end-start-400)//320+1); no padding/stretch/clamp/source quality gate',
    'cross_support':'discard global frames whose 400-sample RF crosses a native boundary; record every discarded frame',
    'quality':'unchanged v1 normalization and all posterior/duration heuristics',
    'global_control':'recomputed global WordTimeline and character diagnostics must exactly equal frozen v1',
    'reference':'no reference body read by inference; separate post-publication diagnose command',
    'word_identity':'native chunk.text.split counts slice original Recognition; retain original IDs/text/order/asr version/revision',
}


def experiment_identity():
    return canonical_hash({'protocol':PROTOCOL,'v1_identity':v1_identity(),'source_sha256':source_hashes()})


def arm_version(arm):
    if arm not in ('A','B'):
        raise DataError('unknown comparison arm')
    return 'source-window-'+arm.lower()+'-'+experiment_identity()[:32]


def bind_baseline(context):
    context.check()
    binding = read(MODULE/'window.binding.json')
    report_path = REPOSITORY/'SystemCode/experiments/ctc-word-alignment-dev.summary.json'
    if digest(report_path) != binding['baseline_report_file_sha256']:
        raise DataError('frozen v1 committed report changed')
    report = read(report_path)
    root = dataset_path(report['full_dev_evidence_directory'])
    if (digest(root/'summary.json') != binding['baseline_summary_file_sha256']
            or read(root/'summary.json') != report['full_dev']
            or report['full_dev']['alignment_identity_sha256'] != v1_identity()):
        raise DataError('v1 baseline summary/identity changed')
    for relative,expected in binding['v1_source_sha256'].items():
        if digest(MODULE/relative) != expected:
            raise DataError('frozen v1 execution source changed')
    result = {}
    for expected in report['full_dev']['meetings']:
        context.check()
        mid = expected['meeting_id']
        timeline = WordTimeline.model_validate_json((root/(mid+'.words.json')).read_text(encoding='utf8'))
        diagnostic = read(root/(mid+'.diagnostics.json'))
        if (canonical_hash(timeline.model_dump()) != expected['timeline_sha256']
                or canonical_hash(diagnostic) != expected['diagnostics_sha256']):
            raise DataError('v1 baseline prediction/diagnostics changed')
        result[mid] = {'timeline':timeline,'diagnostics':diagnostic,'statistics':expected}
    return result,{'baseline_summary_file_sha256':binding['baseline_summary_file_sha256'],
                   'baseline_report_file_sha256':binding['baseline_report_file_sha256'],
                   'v1_source_sha256':binding['v1_source_sha256']}


def source_groups(item):
    """Reject corrupt window/word metadata before acoustic or DP allocations."""
    cursor,previous = 0,0
    for chunk in item.chunks:
        start,end = chunk['start_sample'],chunk['end_sample']
        if (type(start) is not int or type(end) is not int or start != previous
                or start%320 or not start < end <= item.recording.normalized_samples
                or end-start > 480000 or not isinstance(chunk['text'],str)):
            raise DataError('invalid native source window')
        text = chunk['text'].split()
        words = item.recognition.words[cursor:cursor+len(text)]
        if [w.text for w in words] != text:
            raise DataError('native source-window word slice differs')
        yield start,end,words
        previous,cursor = end,cursor+len(text)
    if previous != item.recording.normalized_samples or cursor != len(item.recognition.words):
        raise DataError('native source windows do not cover all PCM/words')


def select_global_frames(probs,centers,start,end):
    if start%320 or end <= start:
        raise DataError('source crop is not stride-phase aligned')
    count = max(0,(end-start-400)//320+1)
    index = start//320
    selected = np.asarray(centers[index:index+count])
    expected = start+199.5+np.arange(count)*320
    if len(probs) != len(centers) or not np.array_equal(selected,expected):
        raise DataError('global emissions do not contain the exact local valid-convolution grid')
    return probs[index:index+count],selected


def cross_support_frames(centers,groups):
    used = np.zeros(len(centers),dtype=bool)
    for start,end,_ in groups:
        count = max(0,(end-start-400)//320+1)
        used[start//320:start//320+count] = True
    dropped = []
    boundaries = [end for _,end,_ in groups[:-1]]
    for index in np.flatnonzero(~used):
        center = float(centers[index])
        start,end = center-199.5,center-199.5+400
        crossed = [b for b in boundaries if start < b < end]
        if len(crossed) != 1:
            raise DataError('discarded global frame is not a native boundary crossing')
        dropped.append({'global_frame_index':int(index),'center_sample':center,
                        'support_start_sample':start,'support_end_sample':end,'boundary_sample':crossed[0]})
    return dropped


def timeline_for(item,words,version):
    timeline = WordTimeline(meeting_id=item.recording.meeting_id,duration_sec=item.recording.duration_sec,
        model_version=item.recognition.model_version,alignment_version=version,transcript_revision=1,words=words)
    if [(w.word_id,w.text) for w in timeline.words] != [(w.word_id,w.text) for w in item.recognition.words]:
        raise DataError('window alignment changed recognized words')
    return WordTimeline.model_validate_json(timeline.model_dump_json())


def public_words(details):
    return [Word(word_id=d['word_id'],text=d['text'],alignment_status='failed' if d['reasons'] else 'aligned',
                 start_sec=None if d['reasons'] else d['candidate_start_sec'],
                 end_sec=None if d['reasons'] else d['candidate_end_sec']) for d in details]


def restore_window(local,diagnostics,start,end,original_duration):
    """Exact sample offset; invalid output is rejected, never silently clamped."""
    value = local.model_dump()
    value['duration_sec'] = original_duration
    details = json.loads(json.dumps(diagnostics['words']))
    for word in value['words']:
        if word['alignment_status'] == 'aligned':
            if not 0 <= word['start_sec'] < word['end_sec'] <= (end-start)/16000:
                raise DataError('local word crossed source-window boundary')
            word['start_sec'] += start/16000
            word['end_sec'] += start/16000
    for word in details:
        for field in ('candidate_start_sec','candidate_end_sec'):
            if word[field] is not None:
                word[field] += start/16000
    timeline = WordTimeline.model_validate(value)
    return timeline.words,details


def save_emissions(path,probs,centers):
    fd,name = tempfile.mkstemp(prefix='.emissions-',dir=path.parent)
    temp = Path(name)
    try:
        with os.fdopen(fd,'wb') as stream:
            np.savez(stream,log_probs=probs,centers=centers)
            stream.flush();os.fsync(stream.fileno())
        publish(temp,path)
    finally:
        temp.unlink(missing_ok=True)


def compare_predictions(old,new):
    if [(w.word_id,w.text) for w in old.words] != [(w.word_id,w.text) for w in new.words]:
        raise DataError('comparison word identities differ')
    common,new_count,lost = [],0,0
    for a,b in zip(old.words,new.words):
        was,now = a.alignment_status == 'aligned',b.alignment_status == 'aligned'
        new_count += now and not was
        lost += was and not now
        if was and now:
            common.append({'start':abs(b.start_sec-a.start_sec),'end':abs(b.end_sec-a.end_sec),
                'midpoint':abs((b.start_sec+b.end_sec-a.start_sec-a.end_sec)/2)})
    result = {'common_candidates':len(common),'new_candidates':int(new_count),'lost_candidates':int(lost),
              'unchanged_candidate_times':sum(v['start'] == v['end'] == 0 for v in common)}
    for key in ('start','end','midpoint'):
        values = [v[key] for v in common]
        result[key+'_absolute_change_seconds'] = distribution(values)
    return result


def distribution(values):
    return {'count':len(values),'median':float(np.median(values)) if values else None,
        'p90':float(np.quantile(values,.9)) if values else None,'max':max(values) if values else None,
        'over_1_second':sum(v>1 for v in values),'over_2_seconds':sum(v>2 for v in values)}


class FixedEmissions:
    def __init__(self,vocab,probs,centers,meta):
        self.vocab,self.probs,self.centers,self.meta = vocab,probs,centers,meta
    def emissions(self,path,samples,context,progress=None):
        context.check()
        return self.probs,self.centers,self.meta


def execute(runtime,bound,baseline,out,context):
    """All A/B outputs are published before any reference diagnostic is allowed."""
    results = []
    for item in bound:
        context.check()
        groups = list(source_groups(item))
        rec,_,_,audio = preflight(item.recording,speech_for(item.recording),item.recognition,1,item.recognition.model_version,context)
        mid = rec.meeting_id
        started = time.perf_counter()
        probs,centers,meta = runtime.emissions(rec.normalized_path,audio['samples'],context,
            lambda n,total:print(json.dumps({'meeting_id':mid,'global_acoustic_window':n,'windows':total}),flush=True))
        fixed = CtcAlignmentService(FixedEmissions(runtime.vocab,probs,centers,meta),item.recognition.model_version)
        control,control_diag = fixed.align(rec,speech_for(rec),item.recognition,1,context)
        previous = baseline[mid]
        if (control != previous['timeline'] or control_diag['words'] != previous['diagnostics']['words']
                or control_diag['ctc'] != previous['diagnostics']['ctc']):
            raise DataError('global control did not exactly reproduce frozen v1')
        save_emissions(out/(mid+'.global-emissions.npz'),probs,centers)
        dropped = cross_support_frames(centers,groups)
        arms = {}
        for arm in ('A','B'):
            arm_start = time.perf_counter()
            all_words,all_details,windows = [],[],[]
            for index,(start,end,words) in enumerate(groups):
                context.check()
                if arm == 'A':
                    local_probs,local_centers = select_global_frames(probs,centers,start,end)
                    details,ctc = candidates(words,runtime.vocab,local_probs,local_centers,rec.duration_sec,
                        context,block=POLICY['checkpoint_frames'])
                    output = public_words(details)
                    window = {'ctc':ctc,'selected_frames':len(local_centers)}
                else:
                    clip = out/(mid+f'.source-{index:03d}.wav')
                    with wave.open(str(rec.normalized_path),'rb') as wav:
                        wav.setpos(start);raw = wav.readframes(end-start)
                    if len(raw) != (end-start)*2:
                        raise DataError('source PCM crop truncated')
                    with wave.open(str(clip),'wb') as wav:
                        wav.setparams((1,2,16000,0,'NONE','not compressed'));wav.writeframes(raw)
                    local_rec = Recording(meeting_id=mid,duration_sec=(end-start)/16000,normalized_path=clip,
                        normalized_sha256=digest(clip),normalized_samples=end-start)
                    local_hyp = Recognition(meeting_id=mid,duration_sec=local_rec.duration_sec,
                        model_version=item.recognition.model_version,words=words)
                    service = CtcAlignmentService(runtime,item.recognition.model_version)
                    local,diagnostics = service.align(local_rec,speech_for(local_rec),local_hyp,1,context)
                    output,details = restore_window(local,diagnostics,start,end,rec.duration_sec)
                    window = {'ctc':diagnostics['ctc'],'acoustic_windows':diagnostics['windows'],
                        'clip_sha256':digest(clip),'clip_pcm_sha256':__import__('hashlib').sha256(raw).hexdigest()}
                for word in output:
                    if word.alignment_status == 'aligned' and not start/16000 <= word.start_sec < word.end_sec <= end/16000:
                        raise DataError('candidate crossed valid source-window support')
                all_words.extend(output);all_details.extend(details)
                windows.append({'index':index,'start_sample':start,'end_sample':end,'word_offset':len(all_words)-len(words),
                                'word_count':len(words),**window})
                print(json.dumps({'meeting_id':mid,'arm':arm,'source_window':index+1,'windows':len(groups)}),flush=True)
            timeline = timeline_for(item,all_words,arm_version(arm))
            diagnostic = {'words':all_details,'windows':windows,'ctc':{'source_window_paths':len(groups)},
                'alignment_seconds':time.perf_counter()-arm_start,'candidate_time_axis':'original_recording',
                'native_source_window_review':source_window_review(timeline,item.chunks)}
            context.check()
            write_json(out/(mid+'.'+arm+'.words.json'),timeline.model_dump())
            write_json(out/(mid+'.'+arm+'.diagnostics.json'),diagnostic)
            stats = statistics(timeline,diagnostic)
            stats['source_windows'] = stats.pop('acoustic_windows')
            stats['new_acoustic_windows'] = sum(len(w.get('acoustic_windows',[])) for w in windows)
            stats['versus_v1'] = compare_predictions(previous['timeline'],timeline)
            stats['source_disjoint'] = diagnostic['native_source_window_review']['aligned_candidates_disjoint_from_native_source_window']
            arms[arm] = stats
        if digest(rec.normalized_path) != rec.normalized_sha256:
            raise DataError('source audio changed during comparison')
        results.append({'meeting_id':mid,'arms':arms,'global_control_exact':True,
            'global_emissions_file_sha256':digest(out/(mid+'.global-emissions.npz')),
            'shared_global_acoustic_windows':len(meta['windows']),
            'global_frames':len(centers),'selected_local_frames':sum(max(0,(b-a-400)//320+1) for a,b,_ in groups),
            'discarded_cross_support_frames':dropped,'meeting_seconds':time.perf_counter()-started})
    context.check()
    return results
