"""Copy to SystemCode/experiments; all experiment paths anchor to repository."""
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
for part in ('SystemCode/backend', 'SystemCode/data', 'SystemCode/models/asr', 'SystemCode/experiments'):
    sys.path.insert(0, str(ROOT / part))

if __name__ == '__main__':
    from meettrace_whisper_finetune.cli import main
    raise SystemExit(main())
