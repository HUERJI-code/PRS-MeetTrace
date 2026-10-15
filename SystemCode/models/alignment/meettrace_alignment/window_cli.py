"""Separate explicit inference and post-publication diagnostic commands."""
import argparse
import datetime
import importlib.metadata
import json
import os
import platform
import signal
import subprocess
import sys
import threading
import time
from meettrace_asr.config import dataset_path,canonical_hash
from meettrace_backend.pipeline.contracts import Context,Cancelled
from meettrace_data.io import DataError,write_json
from meettrace_data.manifest import REPOSITORY
from .cli import source_hashes
from .config import POLICY,LOCK
from .dev import bind_native
from .runtime import Runtime
from .window_experiment import PROTOCOL,experiment_identity,bind_baseline,execute


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command',required=True)
    infer = sub.add_parser('infer');infer.add_argument('--output',required=True)
    diagnostic = sub.add_parser('diagnose');diagnostic.add_argument('--run',required=True);diagnostic.add_argument('--output',required=True)
    args = parser.parse_args(argv)
    stop = threading.Event();context = Context(stop,time.monotonic()+6*3600)
    handlers = {sig:signal.getsignal(sig) for sig in (signal.SIGINT,signal.SIGTERM)}
    for sig in handlers:signal.signal(sig,lambda *_:stop.set())
    out,created = None,False
    try:
        out = dataset_path(args.output)
        if out.exists():raise DataError('output exists; choose a new directory')
        out.mkdir(parents=True);created = True
        sources = source_hashes();started = time.perf_counter()
        if args.command == 'diagnose':
            # Import reference/scoring code only in this post-publication path.
            from .window_diagnostics import diagnose
            result = diagnose(dataset_path(args.run),out,context)
            marker = 'diagnostic-summary.json'
        else:
            bound,native_binding = bind_native(context)
            baseline,baseline_binding = bind_baseline(context)
            os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',
                HF_HOME=str(dataset_path('Dataset/cache/huggingface')),CUBLAS_WORKSPACE_CONFIG=':4096:8')
            loaded = time.perf_counter();runtime = Runtime(context);loaded = time.perf_counter()-loaded
            meetings = execute(runtime,bound,baseline,out,context)
            result = {'experiment':PROTOCOL['name'],'protocol':PROTOCOL,'experiment_identity_sha256':experiment_identity(),
                'v1_quality_policy':POLICY,'model_lock_sha256':canonical_hash(LOCK),
                'native_binding':native_binding,'baseline_binding':baseline_binding,'meetings':meetings,
                'reference_body_accessed':False,'all_predictions_published':True,
                'versions':{p:importlib.metadata.version(p) for p in ('torch','transformers','safetensors','numpy','rapidfuzz')},
                'loading_info':runtime.loading_info,'effective_inference_config':runtime.effective_inference_config,
                'device':runtime.torch.cuda.get_device_name(0),'cuda_runtime':runtime.torch.version.cuda,
                'load_seconds':loaded,'platform':platform.platform()}
            marker = 'prediction-summary.json'
        context.check()
        if sources != source_hashes():raise DataError('comparison source changed during run')
        result.update(code_sha=subprocess.check_output(['git','rev-parse','HEAD'],cwd=REPOSITORY,text=True).strip(),
            working_tree_dirty=bool(subprocess.check_output(['git','status','--porcelain'],cwd=REPOSITORY,text=True).strip()),
            source_sha256=sources,command=sys.argv,wall_seconds=time.perf_counter()-started,
            created_utc=datetime.datetime.now(datetime.timezone.utc).isoformat())
        write_json(out/marker,result)
        print(json.dumps({'status':'complete','phase':args.command,'meetings':len(result['meetings'])}))
        return 0
    except (Exception,KeyboardInterrupt) as exc:
        cancelled = isinstance(exc,(Cancelled,KeyboardInterrupt,InterruptedError)) or stop.is_set()
        if created:
            try:write_json(out/'failure.json',{'status':'cancelled' if cancelled else 'failed',
                'category':type(exc).__name__,'no_success_summary_published':True})
            except Exception:pass
        print('Comparison cancelled' if cancelled else 'Comparison failed: '+type(exc).__name__,file=sys.stderr)
        return 130 if cancelled else 1
    finally:
        for sig,handler in handlers.items():signal.signal(sig,handler)
