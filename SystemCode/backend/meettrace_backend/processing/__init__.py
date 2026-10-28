"""Opt-in real-model HTTP processing with isolated, durable jobs."""
from pathlib import Path
import sys

# Explicit repository packages only; model imports remain lazy and offline.
_repository = Path(__file__).resolve().parents[4]
for _relative in ('SystemCode/data', 'SystemCode/models/asr', 'SystemCode/models/alignment',
                  'SystemCode/models/inference', 'SystemCode/models/vad', 'SystemCode/models/speaker'):
    _path = str(_repository / _relative)
    if _path not in sys.path:
        sys.path.insert(0, _path)
