import argparse
import signal
import sys
import threading
import time
import uuid
from meettrace_backend.pipeline.contracts import Context, Cancelled
from meettrace_asr.config import dataset_path
from meettrace_data.io import write_json
from .runner import prepare, train


def main(argv=None):
    parser = argparse.ArgumentParser(description='Explicit one-run Whisper full fine-tune; no HTTP integration')
    parser.add_argument('command', choices=['prepare', 'smoke', 'train'])
    parser.add_argument('--run', required=True, help='new/existing repository-relative ignored Dataset run')
    parser.add_argument('--resume', help='checkpoint relative to the same run, never arbitrary pickle')
    args = parser.parse_args(argv)
    stop = threading.Event()
    handlers = {s: signal.getsignal(s) for s in (signal.SIGINT, signal.SIGTERM)}
    for s in handlers:
        signal.signal(s, lambda *_: stop.set())
    run = None
    attempt_id = uuid.uuid4().hex
    try:
        run = dataset_path(args.run)
        context = Context(stop, time.monotonic() + 7200)
        if args.command == 'prepare' and args.resume:
            raise ValueError('prepare cannot resume or overwrite existing data')
        result = (prepare(run, context, attempt_id) if args.command == 'prepare'
                  else train(run, context, args.resume, smoke=args.command == 'smoke', attempt_id=attempt_id))
        print(__import__('json').dumps(result))
        return 0
    except (Exception, KeyboardInterrupt) as exc:
        cancelled = isinstance(exc, (Cancelled, KeyboardInterrupt)) or stop.is_set()
        if run is not None and (run / ('attempt-' + attempt_id + '.json')).is_file():
            try:
                failure = run / ('failure-' + attempt_id + '.json')
                write_json(failure, {'status': 'cancelled_or_budget_exhausted' if cancelled else 'failed',
                    'category': type(exc).__name__, 'command': args.command,
                    'completed_three_epochs': False, 'no_success_summary_for_this_attempt': True})
            except Exception:
                pass
        print('Fine-tune stopped: ' + type(exc).__name__, file=sys.stderr)
        return 130 if cancelled else 1
    finally:
        for s, handler in handlers.items():
            signal.signal(s, handler)
