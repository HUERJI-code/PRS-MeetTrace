"""Explicit source-window comparison; does not replace the v1 service or CLI."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
for part in ('SystemCode/models/alignment','SystemCode/models/asr','SystemCode/backend','SystemCode/data'):
    sys.path.insert(0,str(ROOT/part))

if __name__ == '__main__':
    from meettrace_alignment.window_cli import main
    raise SystemExit(main())
