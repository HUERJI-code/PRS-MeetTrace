"""Independent alignment acquisition, offline inference and bound dev run."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
for part in ('SystemCode/models/alignment', 'SystemCode/models/asr', 'SystemCode/backend', 'SystemCode/data'):
    sys.path.insert(0, str(ROOT / part))

if __name__ == '__main__':
    from meettrace_alignment.cli import main
    raise SystemExit(main())
