"""Explicit isolated CPU experiment; no service registration or model loading."""
import argparse
import json
import signal
import threading
import time
from meettrace_backend.pipeline.contracts import Context,Cancelled
from meettrace_data.io import DataError,write_json
from . import protocol as p
from .blind import blind
from .diagnostics import diagnose


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('command',choices=('validate','blind','diagnose'))
    parser.add_argument('--output');parser.add_argument('--blind');parser.add_argument('--deadline',type=float,default=3600)
    args=parser.parse_args(argv)
    if args.command!='validate' and not args.output:parser.error('--output required')
    if args.command=='diagnose' and not args.blind:parser.error('--blind required')
    if not 0<args.deadline<=21600:parser.error('deadline outside 0..21600 seconds')
    stop=threading.Event();context=Context(stop,time.monotonic()+args.deadline);out=None;created=False;handlers={}
    for sig in (signal.SIGINT,signal.SIGTERM):handlers[sig]=signal.getsignal(sig);signal.signal(sig,lambda *_:stop.set())
    try:
        if args.command=='validate':p.validate(context)
        else:
            out=p.run_path(args.output)
            if out.exists():raise DataError('output already exists')
            created=True
            if args.command=='blind':blind(out,context)
            else:diagnose(p.run_path(args.blind),out,context)
        print(json.dumps({'success':True,'stage':args.command}),flush=True);return 0
    except (DataError,OSError,ValueError,Cancelled) as exc:
        if created and out is not None and any((out/name).exists() for name in ('blind-summary.json','diagnostic-summary.json')):
            return 0  # a committed success cannot be withdrawn by stdout failure
        if created and out is not None and out.exists():write_json(out/'failure.json',{'success':False,'type':type(exc).__name__})
        print(json.dumps({'success':False,'type':type(exc).__name__}),flush=True);return 130 if isinstance(exc,Cancelled) else 1
    finally:
        for sig,handler in handlers.items():signal.signal(sig,handler)
