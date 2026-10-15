"""Explicit opt-in original-source Robust-Libri alignment experiment."""
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[2]
for part in ('SystemCode/experiments','SystemCode/models/alignment','SystemCode/models/asr','SystemCode/backend','SystemCode/data'):
    sys.path.insert(0,str(ROOT/part))
if __name__=='__main__':
    from meettrace_source_alignment.cli import main
    raise SystemExit(main())
