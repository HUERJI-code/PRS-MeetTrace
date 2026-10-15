"""Explicit audit, fixed prediction, full prediction and post-publication diagnosis."""
import argparse
import datetime
import os
import signal
import subprocess
import sys
import threading
import time
from meettrace_asr.config import dataset_path
from meettrace_alignment.cli import source_hashes
from meettrace_backend.pipeline.contracts import Context,Cancelled
from meettrace_data.io import DataError,digest,write_json
from meettrace_data.manifest import REPOSITORY
from meettrace_robust_alignment.runtime import Runtime
from meettrace_robust_alignment.cli import environment
from meettrace_robust_alignment.artifacts import validate
from .binding import inputs
from .config import sources
from .prediction import execute,load_run

def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__);sub=parser.add_subparsers(dest='command',required=True)
    for name in ('audit19','fixed','full','diagnose'):
        cmd=sub.add_parser(name);cmd.add_argument('--output',required=True)
        if name in ('full','diagnose'):cmd.add_argument('--fixed',required=True)
        if name=='diagnose':cmd.add_argument('--run',required=True)
    args=parser.parse_args(argv);stop=threading.Event();context=Context(stop,time.monotonic()+6*3600)
    handlers={s:signal.getsignal(s) for s in (signal.SIGINT,signal.SIGTERM)}
    for s in handlers:signal.signal(s,lambda *_:stop.set())
    out=None;created=False
    try:
        out=dataset_path(args.output)
        if out.exists():raise DataError('output exists; use a new directory')
        out.mkdir(parents=True);created=True;before=sources();legacy=source_hashes();started=time.perf_counter()
        bound,binding,source,cases,original,outliers,controls,baseline=inputs(context)
        if args.command=='audit19':
            from .audit import audit
            result=audit(bound,baseline,outliers,out,context);marker='audit-summary.json'
        elif args.command=='diagnose':
            from .diagnostics import diagnose
            result=diagnose(dataset_path(args.fixed),dataset_path(args.run),out,context);marker='diagnostic-summary.json'
        else:
            fixed_sha=None;fixed_outputs=None
            if args.command=='full':
                _,fixed_outputs,_=load_run(dataset_path(args.fixed),'fixed',bound,source,cases,baseline,controls,binding,context)
                fixed_sha=digest(dataset_path(args.fixed)/'fixed-summary.json')
            os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',HF_HOME=str(dataset_path('Dataset/cache/huggingface')))
            loaded=time.perf_counter();runtime=Runtime(context);load_seconds=time.perf_counter()-loaded
            result=execute(runtime,bound,source,cases,baseline,controls,out,context,args.command,fixed_outputs)
            result.update(environment=environment(runtime),load_seconds=load_seconds,phase=args.command,
                fixed_summary_file_sha256=fixed_sha,reference_body_accessed=False,all_predictions_published=True)
            marker=args.command+'-summary.json'
        context.check()
        if before!=sources() or legacy!=source_hashes():raise DataError('source changed during run')
        if inputs(context)[1]!=binding:raise DataError('input binding changed during run')
        validate()
        result.update(binding,code_sha=subprocess.check_output(['git','rev-parse','HEAD'],cwd=REPOSITORY,text=True).strip(),
            working_tree_dirty=bool(subprocess.check_output(['git','status','--porcelain'],cwd=REPOSITORY,text=True).strip()),
            wall_seconds=time.perf_counter()-started,created_utc=datetime.datetime.now(datetime.timezone.utc).isoformat())
        write_json(out/marker,result);print('Source alignment '+args.command+' complete',flush=True);return 0
    except (Exception,KeyboardInterrupt) as exc:
        cancelled=isinstance(exc,(Cancelled,KeyboardInterrupt,InterruptedError)) or stop.is_set()
        if created:
            try:write_json(out/'failure.json',{'status':'cancelled' if cancelled else 'failed','category':type(exc).__name__,'no_success_summary_published':True})
            except Exception:pass
        print('Source alignment cancelled' if cancelled else 'Source alignment failed: '+type(exc).__name__,file=sys.stderr)
        return 130 if cancelled else 1
    finally:
        for s,handler in handlers.items():signal.signal(s,handler)
