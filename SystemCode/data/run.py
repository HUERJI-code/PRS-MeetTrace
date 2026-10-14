"""Run shared data preparation from any cwd without an installation."""
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / 'backend')]

from meettrace_data.cli import main

if __name__ == '__main__':
    raise SystemExit(main())
