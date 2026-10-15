"""Explicit experiment entry point; never imported by HTTP."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
for part in ('SystemCode/backend', 'SystemCode/data', 'SystemCode/models/asr',
             'SystemCode/models/alignment', 'SystemCode/experiments'):
    sys.path.insert(0, str(ROOT / part))

if __name__ == '__main__':
    from meettrace_ft_alignment.cli import main
    raise SystemExit(main())
