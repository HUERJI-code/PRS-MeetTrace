"""Explicit configured external summary call from a saved TranscriptResult JSON."""
import argparse
from pathlib import Path
import threading
import time
from meettrace_contracts import TranscriptResult
from meettrace_backend.pipeline.contracts import Context, Cancelled
from meettrace_backend.summary import build_from_env, SummaryFailure


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--transcript', type=Path, required=True)
    parser.add_argument('--summary-revision', type=int, required=True)
    parser.add_argument('--timeout', type=float, default=120)
    args=parser.parse_args(argv)
    try:
        if not 0 < args.timeout <= 120 or args.summary_revision < 1:
            raise ValueError()
        with args.transcript.open('rb') as stream:
            raw=stream.read(5*1024*1024+1)
        if len(raw)>5*1024*1024:
            raise ValueError()
        transcript=TranscriptResult.model_validate_json(raw)
        context=Context(threading.Event(),time.monotonic()+args.timeout)
        service=build_from_env()
        result=service(transcript,args.summary_revision,context)
        print(result.model_dump_json())
        return 0
    except (ValueError,OSError,SummaryFailure,Cancelled):
        parser.exit(2,'Summary failed: check configuration, transcript, provider and budget.\n')


if __name__=='__main__':
    raise SystemExit(main())
