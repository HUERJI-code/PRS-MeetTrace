"""Explicit acquisition, offline alignment, diagnostic smoke, full frozen dev."""
import argparse
from collections import Counter
import datetime
import html
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import signal
import subprocess
import sys
import threading
import time
import wave
from meettrace_asr.config import canonical_hash, dataset_path
from meettrace_backend.pipeline.contracts import Cancelled, Context, Recording, Recognition
from meettrace_contracts import SpeechIntervals, WordTimeline
from meettrace_data.io import DataError, digest, write_json
from meettrace_data.manifest import REPOSITORY
from .artifacts import acquire, validate
from .config import LOCK, POLICY, MODULE, identity
from .runtime import CtcAlignmentService, Runtime, preflight


def source_hashes():
    return {str(p.relative_to(MODULE)).replace('\\', '/'): digest(p)
            for p in sorted(MODULE.rglob('*')) if p.is_file() and p.suffix in ('.py', '.json')}


def statistics(timeline, diagnostics):
    reasons = Counter(r for w in diagnostics['words'] for r in w['reasons'])
    return {'meeting_id': timeline.meeting_id, 'duration_sec': timeline.duration_sec,
            'recognition_words': len(timeline.words),
            'aligned_candidate_words': sum(w.alignment_status == 'aligned' for w in timeline.words),
            'failed_words': sum(w.alignment_status == 'failed' for w in timeline.words),
            'failure_reasons_nonexclusive': dict(sorted(reasons.items())),
            'word_identity_sha256': canonical_hash([(w.word_id,w.text) for w in timeline.words]),
            'timeline_sha256': canonical_hash(timeline.model_dump()),
            'diagnostics_sha256': canonical_hash(diagnostics),
            'ctc': diagnostics['ctc'], 'acoustic_windows': len(diagnostics['windows']),
            'alignment_seconds': diagnostics['alignment_seconds']}


def publish_result(out, name, timeline, diagnostics, context):
    # Validate a fresh public instance before publication, including empty/failed.
    timeline = WordTimeline.model_validate_json(timeline.model_dump_json())
    context.check()
    write_json(out/(name+'.words.json'), timeline.model_dump())
    write_json(out/(name+'.diagnostics.json'), diagnostics)
    return statistics(timeline, diagnostics)


def speech_for(recording):
    return SpeechIntervals(meeting_id=recording.meeting_id, duration_sec=recording.duration_sec,
                           model_version='unused-predicted-speech', intervals=[])


def execute_dev(service, bound, out, context):
    results = []
    for item in bound:
        mid = item.recording.meeting_id
        timeline, diagnostics = service.align(item.recording, speech_for(item.recording), item.recognition, 1, context,
            progress=lambda n,total: print(json.dumps({'meeting_id':mid,'acoustic_window':n,'windows':total}),flush=True))
        if [(w.word_id,w.text) for w in timeline.words] != [(w.word_id,w.text) for w in item.recognition.words]:
            raise DataError('alignment changed native recognition')
        review = source_window_review(timeline,item.chunks)
        diagnostics['native_source_window_review'] = review
        result = publish_result(out, mid, timeline, diagnostics, context)
        result['native_source_window_review'] = {k:v for k,v in review.items() if k != 'disjoint_words'}
        results.append(result)
    return results


def source_window_review(timeline,chunks):
    """Post-alignment audit only: native text's known input window, no ref times."""
    spans = [(c['start_sample']/16000,c['end_sample']/16000) for c in chunks for _ in c['text'].split()]
    if len(spans) != len(timeline.words):
        raise DataError('source-window word count differs')
    disjoint = []
    for word,(start,end) in zip(timeline.words,spans):
        if word.alignment_status == 'aligned' and (word.end_sec <= start or word.start_sec >= end):
            disjoint.append({'word_id':word.word_id,'native_start_sec':start,'native_end_sec':end,
                'candidate_start_sec':word.start_sec,'candidate_end_sec':word.end_sec,
                'distance_seconds':max(start-word.end_sec,word.start_sec-end,0.0)})
    return {'policy':'diagnostic only; does not gate or relocate candidates',
        'aligned_candidates_disjoint_from_native_source_window':len(disjoint),
        'maximum_disjoint_distance_seconds':max((w['distance_seconds'] for w in disjoint),default=0.0),
        'disjoint_words':disjoint}


def execute_smoke(service, bound, out, context):
    """Reference-assisted selection, audio/native-text-only execution.

    Each diagnostic uses its frozen ASR 30s input, not reference crops/times.
    Crop-relative candidate times are explicitly translated to original seconds.
    This diagnostic is not the whole-recording adapter or a corpus benchmark.
    """
    binding = json.loads((MODULE/'dev.binding.json').read_text(encoding='utf8'))
    by_mid = {i.recording.meeting_id:i for i in bound}
    results, rows = [], []
    for case in binding['smoke_cases']:
        context.check()
        name = case['case_id']
        item = by_mid[name.split('-')[0]]
        chunk = item.chunks[case['chunk']]
        start, end = chunk['start_sample'], chunk['end_sample']
        offset = sum(len(c['text'].split()) for c in item.chunks[:case['chunk']])
        words = item.recognition.words[offset:offset+len(chunk['text'].split())]
        clip = out/(name+'.wav')
        with wave.open(str(item.recording.normalized_path),'rb') as audio:
            audio.setpos(start)
            raw = audio.readframes(end-start)
        if len(raw) != (end-start)*2:
            raise DataError('smoke crop truncated')
        with wave.open(str(clip),'wb') as audio:
            audio.setparams((1,2,16000,0,'NONE','not compressed'))
            audio.writeframes(raw)
        rec = Recording(meeting_id=item.recording.meeting_id, duration_sec=(end-start)/16000,
            normalized_path=clip, normalized_sha256=digest(clip), normalized_samples=end-start)
        recognition = Recognition(meeting_id=rec.meeting_id, duration_sec=rec.duration_sec,
                                  model_version=item.recognition.model_version, words=words)
        local, diagnostics = service.align(rec, speech_for(rec), recognition, 1, context)
        value = local.model_dump()
        value['duration_sec'] = item.recording.duration_sec
        for word in value['words']:
            if word['alignment_status'] == 'aligned':
                word['start_sec'] += start/16000
                word['end_sec'] += start/16000
        timeline = WordTimeline.model_validate(value)
        diagnostics.update({'original_start_sample':start,'original_end_sample':end,
            'diagnostic_candidate_time_axis':'crop-relative; public WordTimeline restored to original recording seconds',
            'selection':case['reasons'], 'clip_sha256':digest(clip)})
        summary = publish_result(out,name,timeline,diagnostics,context)
        summary.update(case_id=name, start_sample=start,end_sample=end,selection=case['reasons'],clip_sha256=digest(clip))
        results.append(summary)
        escaped = ' '.join(html.escape(w.text) for w in words)
        rows.append(f'<section><h2>{html.escape(name)}</h2><p>{start/16000:g}–{end/16000:g}s; {summary["aligned_candidate_words"]} candidates, {summary["failed_words"]} failed</p><audio controls src="{html.escape(clip.name)}"></audio><p>{escaped}</p></section>')
    context.check()
    (out/'index.html').write_text('<!doctype html><meta charset="utf-8"><title>CTC alignment diagnostic clips</title><h1>Audio/native ASR text diagnostic</h1><p>Reference-assisted window selection only. Candidate aligned times pass heuristics; no subjective listening performed.</p>'+''.join(rows),encoding='utf8')
    return results


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command',required=True)
    sub.add_parser('download')
    sub.add_parser('validate')
    for command in ('dev','smoke','align'):
        task = sub.add_parser(command)
        task.add_argument('--output',required=True)
        if command == 'align':
            task.add_argument('--recording',required=True,help='ignored Dataset JSON conforming to internal Recording')
            task.add_argument('--recognition',required=True,help='ignored Dataset Recognition JSON; no reference hints')
            task.add_argument('--asr-version',required=True)
            task.add_argument('--revision',type=int,required=True)
    args = parser.parse_args(argv)
    stop = threading.Event()
    context = Context(stop,time.monotonic()+6*3600)
    handlers = {sig:signal.getsignal(sig) for sig in (signal.SIGINT,signal.SIGTERM)}
    for sig in handlers:
        signal.signal(sig,lambda *_:stop.set())
    out, created = None, False
    try:
        if args.command == 'download':
            acquire(stop)
            print('Alignment model acquired and verified')
            return 0
        if args.command == 'validate':
            validate()
            print('Alignment model verified')
            return 0
        out = dataset_path(args.output)
        if out.exists():
            raise DataError('output exists; choose a new directory')
        out.mkdir(parents=True)
        created = True
        sources = source_hashes()
        started = time.perf_counter()
        context.check()
        binding = None
        if args.command in ('dev','smoke'):
            from .dev import bind_native, ASR_VERSION
            bound, binding = bind_native(context)
            asr_version = ASR_VERSION
        else:
            recording = Recording.model_validate_json(dataset_path(args.recording).read_text(encoding='utf8'))
            path = secure_recording_path(recording.normalized_path)
            recording = recording.model_copy(update={'normalized_path':path})
            recognition = Recognition.model_validate_json(dataset_path(args.recognition).read_text(encoding='utf8'))
            asr_version = args.asr_version
            recording,speech,recognition,_ = preflight(recording,speech_for(recording),recognition,
                args.revision,asr_version,context)
        os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1',
            HF_HOME=str(dataset_path('Dataset/cache/huggingface')), CUBLAS_WORKSPACE_CONFIG=':4096:8')
        load_start = time.perf_counter()
        runtime = Runtime(context)
        loaded = time.perf_counter()-load_start
        service = CtcAlignmentService(runtime,asr_version)
        if args.command == 'dev':
            results = execute_dev(service,bound,out,context)
        elif args.command == 'smoke':
            results = execute_smoke(service,bound,out,context)
        else:
            timeline, diagnostics = service.align(recording,speech_for(recording),recognition,args.revision,context)
            results = [publish_result(out,recording.meeting_id,timeline,diagnostics,context)]
        summary = {'experiment':'wav2vec2-ctc-candidate-v1-'+args.command,
            'created_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),
            'code_sha':subprocess.check_output(['git','rev-parse','HEAD'],cwd=REPOSITORY,text=True).strip(),
            'working_tree_dirty':bool(subprocess.check_output(['git','status','--porcelain'],cwd=REPOSITORY,text=True).strip()),
            'command':sys.argv,'source_sha256':sources, 'alignment_version':service.version,
            'alignment_identity_sha256':identity(),'model_lock_sha256':canonical_hash(LOCK),
            'policy':POLICY,'baseline_binding':binding,'meetings':results,
            'versions':{p:importlib.metadata.version(p) for p in ('torch','transformers','safetensors','numpy')},
            'platform':platform.platform(),'python':platform.python_version(),
            'device':runtime.torch.cuda.get_device_name(0),'cuda_runtime':runtime.torch.version.cuda,
            'loading_info':runtime.loading_info,'load_seconds':loaded,'wall_seconds':time.perf_counter()-started,
            'effective_inference_config':runtime.effective_inference_config,
            'limitations':'CTC forces supplied ASR text; candidates passing posterior/duration heuristics may still be wrong. No manual boundary ground truth or subjective listening. Omitted ASR words cannot be recovered. WER unchanged. No reference body accessed.'}
        context.check()
        if sources != source_hashes():
            raise DataError('alignment source changed during run')
        write_json(out/'summary.json',summary)
        print(json.dumps({'status':'complete','results':len(results),'recognition_words':sum(r['recognition_words'] for r in results)}))
        return 0
    except (Exception,KeyboardInterrupt) as exc:
        cancelled = isinstance(exc,(Cancelled,KeyboardInterrupt,InterruptedError)) or stop.is_set()
        if created:
            try:
                write_json(out/'failure.json',{'status':'cancelled' if cancelled else 'failed',
                    'category':type(exc).__name__,'no_summary_published':True})
            except Exception:
                pass
        print('Alignment cancelled' if cancelled else 'Alignment failed: '+type(exc).__name__,file=sys.stderr)
        return 130 if cancelled else 1
    finally:
        for sig,handler in handlers.items():
            signal.signal(sig,handler)


def secure_recording_path(path):
    from meettrace_data.io import secure_path
    path = Path(path)
    path = secure_path(path if path.is_absolute() else REPOSITORY/path)
    if not path.is_relative_to(dataset_path('Dataset')):
        raise DataError('CLI recording must be inside ignored Dataset')
    return path
