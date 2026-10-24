"""Run from any directory; paths are anchored to repository."""
from pathlib import Path
import sys
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1] / 'backend'), str(HERE.parents[1] / 'data')]
from meettrace_vad.cli import main
if __name__ == '__main__':
    raise SystemExit(main())
