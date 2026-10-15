"""Explicit export/CPU preflight/portable CUDA inference; no implicit download."""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import signal
import threading
import numpy as np
from meettrace_asr.config import dataset_path
from meettrace_backend.pipeline.contracts import Recording,Cancelled
from meettrace_data.io import DataError,digest,secure_path,write_json
from meettrace_data.manifest import REPOSITORY
from .policy import POLICY,code_stamp,verify_stamp,load_json
from .lifecycle import deadline_context,Busy
from .bundle import export_bundle,validate,preflight
from .service import Assembly,recording_from_audio,ResourceLimit


def input_path(value):
    raw=Path(value)
    if '..' in raw.parts:raise DataError('input path may not contain traversal components')
    return secure_path(raw if raw.is_absolute() else REPOSITORY/raw)


def publish_result(out,result,recording,manifest,context,stamp,save_emissions=False):
    payload={'recognition.json':result.recognition.model_dump(),
             'words.json':result.timeline.model_dump(),'asr.prediction.json':result.asr_prediction,
             'alignment.diagnostics.json':result.alignment_diagnostics}
    # Match write_json's actual UTF-8/indent=2/LF representation, not compact JSON.
    encoded={name:(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n').encode('utf8')
             for name,value in payload.items()}
    context.check();binary=None
    if save_emissions and result.emissions is not None:
        stream=io.BytesIO();probs,centers=result.emissions
        np.savez(stream,log_probs=probs,centers=centers);binary=stream.getvalue()
        encoded['alignment.emissions.npz']=binary
    files={name:hashlib.sha256(value).hexdigest() for name,value in encoded.items()}
    summary={'schema':'meettrace-inference-run-v1','success':True,'recording':recording.model_dump(mode='json'),
        'bundle_identity_sha256':manifest['bundle_identity_sha256'],'asr_version':result.recognition.model_version,
        'alignment_version':result.timeline.alignment_version,'transcript_revision':result.timeline.transcript_revision,
        'words':len(result.timeline.words),'candidate_words':sum(w.alignment_status=='aligned' for w in result.timeline.words),
        'failed_words':sum(w.alignment_status=='failed' for w in result.timeline.words),
        'candidate_coverage_is_not_timing_accuracy':True,'environment':result.environments,
        'execution':stamp,'files_sha256':files,'reference_or_training_accessed':False}
    summary_bytes=(json.dumps(summary,ensure_ascii=False,indent=2,allow_nan=False)+'\n').encode('utf8')
    json_sizes=[len(value) for name,value in encoded.items() if name.endswith('.json')]+[len(summary_bytes)]
    if any(n>POLICY['max_json_bytes'] for n in json_sizes) or sum(map(len,encoded.values()))+len(summary_bytes)>POLICY['max_output_bytes']:
        raise ResourceLimit('actual serialized inference output budget exceeded')
    for name,value in payload.items():
        context.check();write_json(out/name,value)
        if (out/name).stat().st_size!=len(encoded[name]) or digest(out/name)!=files[name]:
            raise DataError('published JSON serialization differs from bounded representation')
    if binary is not None:
        context.check()
        with (out/'alignment.emissions.npz').open('xb') as stream:
            stream.write(binary);stream.flush();os.fsync(stream.fileno())
        if digest(out/'alignment.emissions.npz')!=files['alignment.emissions.npz']:
            raise DataError('published emissions differ')
    # No operation that can fail follows the success publication.
    context.check();verify_stamp(stamp)
    write_json(out/'run-summary.json',summary)


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',choices=('export','validate','preflight','infer'))
    parser.add_argument('--bundle');parser.add_argument('--output');parser.add_argument('--audio')
    parser.add_argument('--recording');parser.add_argument('--meeting-id');parser.add_argument('--revision',type=int,default=1)
    parser.add_argument('--deadline',type=float,default=1800);parser.add_argument('--lease-dir')
    parser.add_argument('--save-emissions',action='store_true')
    args=parser.parse_args(argv)
    if args.command!='export' and not args.bundle:parser.error('--bundle required')
    if args.command in ('export','infer') and not args.output:parser.error('--output required')
    if args.command=='infer':
        if bool(args.audio)==bool(args.recording):parser.error('exactly one --audio or --recording required')
        if args.audio and not args.meeting_id:parser.error('--meeting-id required with --audio')
        if args.recording and args.meeting_id:parser.error('Recording already supplies meeting identity')
    stop=threading.Event();context=deadline_context(stop,args.deadline);handlers={}
    for sig in (signal.SIGINT,signal.SIGTERM):
        handlers[sig]=signal.getsignal(sig);signal.signal(sig,lambda *_:stop.set())
    out=None;created=False
    try:
        if args.command=='export':
            out=dataset_path(args.output);export_bundle(out,context)
            print(json.dumps({'event':'bundle_exported','success':True}),flush=True);return 0
        bundle=input_path(args.bundle)
        if args.command in ('validate','preflight'):
            value=validate(bundle,context) if args.command=='validate' else preflight(bundle,context)
            result=value if args.command=='preflight' else {'bundle_identity_sha256':value['bundle_identity_sha256'],
                'asr_version':value['asr_version'],'alignment_version':value['alignment_version'],
                'asset_files':len(value['files']),'cpu_metadata_only':True}
            print(json.dumps({'success':True,**result}),flush=True);return 0
        out=dataset_path(args.output);out.mkdir(parents=True,exist_ok=False);created=True
        stamp=code_stamp()
        if args.recording:
            value=load_json(input_path(args.recording));value['normalized_path']=str(input_path(value['normalized_path']))
            recording=Recording.model_validate_json(json.dumps(value))
        else:recording=recording_from_audio(input_path(args.audio),args.meeting_id)
        assembly=Assembly(bundle,context,lease_dir=input_path(args.lease_dir) if args.lease_dir else None)
        result=assembly.infer(recording,context,revision=args.revision,
            progress=lambda n,total:print(json.dumps({'event':'model_window','window':n,'windows':total}),flush=True))
        publish_result(out,result,recording,assembly.manifest,context,stamp,args.save_emissions)
        return 0
    except BaseException as exc:
        if created and out is not None and not (out/'run-summary.json').exists():
            try:write_json(out/'failure.json',{'success':False,'type':type(exc).__name__,
                'resource_after_close':getattr(exc,'resource_after_close',{}),
                'stage':getattr(exc,'stage',None),'cause_type':getattr(exc,'cause_type',None)})
            except (OSError,ValueError):pass
        if isinstance(exc,Cancelled):return 130
        if isinstance(exc,(DataError,Busy,RuntimeError,OSError)):
            print(json.dumps({'success':False,'error_type':type(exc).__name__}),flush=True);return 1
        raise
    finally:
        for sig,handler in handlers.items():signal.signal(sig,handler)
