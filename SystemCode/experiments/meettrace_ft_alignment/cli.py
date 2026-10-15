"""Explicit stages; no training, acquisition, test split, or HTTP integration."""
import argparse
import signal
import threading
import time
from meettrace_asr.config import dataset_path
from meettrace_backend.pipeline.contracts import Context
from meettrace_data.io import write_json
from .protocol import MEETINGS, validate


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',choices=('validate','asr','smoke','full','diagnose'))
    parser.add_argument('--output');parser.add_argument('--asr');parser.add_argument('--smoke');parser.add_argument('--full')
    args=parser.parse_args(argv); stop=threading.Event();context=Context(stop,time.monotonic()+6*3600)
    for sig in (signal.SIGINT,signal.SIGTERM):signal.signal(sig,lambda *_:stop.set())
    if args.command=='validate':validate(context);return 0
    if not args.output:parser.error('--output required')
    if args.command!='asr' and not args.asr:parser.error('--asr required')
    if args.command in ('full','diagnose') and not args.smoke:parser.error('--smoke required')
    if args.command=='diagnose' and not args.full:parser.error('--full required')
    out=dataset_path(args.output);out.mkdir(parents=True,exist_ok=False)
    try:
        from .prediction import asr,alignment
        if args.command=='asr':asr(out,context)
        elif args.command in ('smoke','full'):
            alignment(dataset_path(args.asr),out,context,MEETINGS[:1] if args.command=='smoke' else MEETINGS[1:],
                      dataset_path(args.smoke) if args.smoke else None)
        else:
            from .diagnostics import diagnose
            diagnose(dataset_path(args.asr),dataset_path(args.smoke),dataset_path(args.full),out,context)
        return 0
    except BaseException as exc:
        write_json(out/'failure.json',{'success':False,'type':type(exc).__name__,'error':str(exc)})
        raise
