"""Explicit cache-only development diagnostic entry point."""
import argparse
import datetime
import importlib.metadata
import platform
import signal
import subprocess
import sys
import threading
import time
from meettrace_asr.config import dataset_path
from meettrace_backend.pipeline.contracts import Context,Cancelled
from meettrace_data.io import DataError,write_json
from meettrace_data.manifest import REPOSITORY
from .protocol import sources,identity
from .audit import audit


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run',default='Dataset/runs/alignment/native-source-window-ab-v1')
    parser.add_argument('--output',required=True)
    args=parser.parse_args(argv)
    stop=threading.Event();context=Context(stop,time.monotonic()+6*3600)
    handlers={sig:signal.getsignal(sig) for sig in (signal.SIGINT,signal.SIGTERM)}
    for sig in handlers:signal.signal(sig,lambda *_:stop.set())
    out,created=None,False
    try:
        out=dataset_path(args.output)
        if out.exists():raise DataError('output exists; use a new directory')
        out.mkdir(parents=True);created=True
        before=sources();version=identity();started=time.perf_counter()
        result=audit(dataset_path(args.run),out,context)
        context.check()
        if before!=sources():raise DataError('audit execution source changed during run')
        result.update(experiment_identity_sha256=version,source_sha256=before,
            python_version=platform.python_version(),platform=platform.platform(),
            package_versions={p:importlib.metadata.version(p) for p in ('numpy','rapidfuzz','pydantic')},
            code_sha=subprocess.check_output(['git','rev-parse','HEAD'],cwd=REPOSITORY,text=True).strip(),
            working_tree_dirty=bool(subprocess.check_output(['git','status','--porcelain'],cwd=REPOSITORY,text=True).strip()),
            wall_seconds=time.perf_counter()-started,created_utc=datetime.datetime.now(datetime.timezone.utc).isoformat())
        write_json(out/'summary.json',result)
        print('Audit complete; diagnostic artifacts only',flush=True);return 0
    except (Exception,KeyboardInterrupt) as exc:
        cancelled=isinstance(exc,(Cancelled,KeyboardInterrupt,InterruptedError)) or stop.is_set()
        if created:
            try:write_json(out/'failure.json',{'status':'cancelled' if cancelled else 'failed',
                'category':type(exc).__name__,'no_success_summary_published':True})
            except Exception:pass
        print('Audit cancelled' if cancelled else 'Audit failed: '+type(exc).__name__,file=sys.stderr)
        return 130 if cancelled else 1
    finally:
        for sig,handler in handlers.items():signal.signal(sig,handler)
