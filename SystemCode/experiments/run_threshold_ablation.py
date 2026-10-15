"""Standalone fixed-path posterior-gate comparison."""
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[2]
for part in ('SystemCode/backend','SystemCode/data','SystemCode/models/asr',
             'SystemCode/models/alignment','SystemCode/experiments'):
    sys.path.insert(0,str(ROOT/part))
if __name__=='__main__':
    from meettrace_threshold_ablation.cli import main
    raise SystemExit(main())
