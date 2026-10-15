"""Explicit model acquisition, fixed-case prediction, full prediction and diagnosis."""
import argparse
import datetime
import importlib.metadata
import os
import platform
import signal
import subprocess
import sys
import threading
import time
from meettrace_asr.config import dataset_path,canonical_hash
from meettrace_alignment.config import POLICY
from meettrace_alignment.cli import source_hashes
from meettrace_backend.pipeline.contracts import Context,Cancelled
from meettrace_data.io import DataError,digest,write_json
from meettrace_data.manifest import REPOSITORY
from .config import PROTOCOL,LOCK,sources,identity
from .artifacts import acquire,validate
from .binding import inputs
from .runtime import Runtime
from .prediction import base_controls,fixed,full,load_fixed,common_binding


def environment(runtime):
    return {'loading_info':runtime.loading_info,'effective_inference_config':runtime.effective_inference_config,
        'versions':{p:importlib.metadata.version(p) for p in ('torch','transformers','safetensors','numpy','rapidfuzz','pydantic')},
        'python_version':platform.python_version(),'platform':platform.platform(),
        'cuda_runtime':runtime.torch.version.cuda,'device':runtime.torch.cuda.get_device_name(0),
        'model_training':runtime.model.training,'parameter_dtype':str(next(runtime.model.parameters()).dtype),
        'attention_implementation':runtime.model.config._attn_implementation,
        'parameter_device':str(next(runtime.model.parameters()).device),'cuda_allocated_bytes':runtime.torch.cuda.memory_allocated('cuda:0')}


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__);sub=parser.add_subparsers(dest='command',required=True)
    sub.add_parser('download');sub.add_parser('validate')
    for name in ('preflight','fixed','full','diagnose'):
        cmd=sub.add_parser(name);cmd.add_argument('--output',required=True)
        if name in ('full','diagnose'):cmd.add_argument('--fixed',required=True)
        if name=='diagnose':cmd.add_argument('--run',required=True)
    args=parser.parse_args(argv);stop=threading.Event();context=Context(stop,time.monotonic()+6*3600)
    handlers={s:signal.getsignal(s) for s in (signal.SIGINT,signal.SIGTERM)}
    for s in handlers:signal.signal(s,lambda *_:stop.set())
    out,created=None,False
    try:
        if args.command in ('download','validate'):
            acquire(stop) if args.command=='download' else validate()
            print('Pinned Robust-Libri model validated');return 0
        out=dataset_path(args.output)
        if out.exists():raise DataError('output exists; use a new directory')
        out.mkdir(parents=True);created=True
        before=sources();legacy=source_hashes();started=time.perf_counter()
        bound,native,baseline,base_binding,source,cases=inputs(context)
        common=common_binding(native,base_binding)
        if args.command=='diagnose':
            from .diagnostics import diagnose
            result=diagnose(dataset_path(args.fixed),dataset_path(args.run),out,context)
            marker='diagnostic-summary.json'
        else:
            if args.command=='full':
                load_fixed(dataset_path(args.fixed),bound,cases,source,common,context)
            control=base_controls(bound,source,out,context) if args.command=='fixed' else None
            os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',HF_HOME=str(dataset_path('Dataset/cache/huggingface')))
            loaded=time.perf_counter();runtime=Runtime(context);load_seconds=time.perf_counter()-loaded
            env=environment(runtime)
            if args.command=='preflight':result={'normal_predictions_created':False}
            elif args.command=='fixed':result={**fixed(runtime,bound,source,cases,out,context),'base_controls':control}
            else:result={**full(runtime,bound,baseline,out,context),'fixed_summary_file_sha256':digest(dataset_path(args.fixed)/'fixed-summary.json')}
            result.update(environment=env,load_seconds=load_seconds,reference_body_accessed=False,
                all_predictions_published=args.command in ('fixed','full'))
            marker=args.command+'-summary.json'
        context.check()
        if before!=sources() or legacy!=source_hashes():raise DataError('Robust comparison source changed during run')
        rebound=inputs(context)
        if common_binding(rebound[1],rebound[3])!=common:raise DataError('Robust comparison input binding changed during run')
        validate()
        result.update(common,source_sha256=before,code_sha=subprocess.check_output(['git','rev-parse','HEAD'],cwd=REPOSITORY,text=True).strip(),
            working_tree_dirty=bool(subprocess.check_output(['git','status','--porcelain'],cwd=REPOSITORY,text=True).strip()),
            wall_seconds=time.perf_counter()-started,created_utc=datetime.datetime.now(datetime.timezone.utc).isoformat())
        write_json(out/marker,result);print('Robust comparison '+args.command+' complete',flush=True);return 0
    except (Exception,KeyboardInterrupt) as exc:
        cancelled=isinstance(exc,(Cancelled,KeyboardInterrupt,InterruptedError)) or stop.is_set()
        if created:
            try:write_json(out/'failure.json',{'status':'cancelled' if cancelled else 'failed','category':type(exc).__name__,'no_success_summary_published':True})
            except Exception:pass
        print('Robust comparison cancelled' if cancelled else 'Robust comparison failed: '+type(exc).__name__,file=sys.stderr)
        return 130 if cancelled else 1
    finally:
        for s,handler in handlers.items():signal.signal(s,handler)
