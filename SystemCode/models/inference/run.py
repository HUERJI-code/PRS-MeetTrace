"""Standalone pre-integration candidate; ordinary HTTP/default services stay unchanged."""
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[3]
for part in ('SystemCode/backend','SystemCode/data','SystemCode/models',
             'SystemCode/models/asr','SystemCode/models/alignment','SystemCode/models/inference'):
    sys.path.insert(0,str(ROOT/part))

if __name__=='__main__':
    from meettrace_inference.cli import main
    raise SystemExit(main())
