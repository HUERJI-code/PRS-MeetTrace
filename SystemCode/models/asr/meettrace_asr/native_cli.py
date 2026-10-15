"""Full-dev audio-only experiment for one frozen opt-in native protocol."""
import argparse
import datetime
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import signal
import subprocess
import sys
import threading
import time
from meettrace_backend.pipeline.contracts import Context, Cancelled
from meettrace_data.io import digest, write_json
from meettrace_data.index import SharedDataset
from meettrace_data.manifest import REPOSITORY
from .cli import failure_record
from .config import Config, LOCK, canonical_hash, dataset_path
from .native import NativeRuntime, POLICY, identity
from .scoring import score, aggregate, reference_text, POLICY as NORMALIZER


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True)
    args = parser.parse_args(argv)
    stop = threading.Event()
    context = Context(stop, time.monotonic() + 6*3600)
    handlers = {sig: signal.getsignal(sig) for sig in (signal.SIGINT, signal.SIGTERM)}
    for sig in handlers:
        signal.signal(sig, lambda *_: stop.set())
    out = None
    created = False
    try:
        out = dataset_path(args.output)
        if out.exists():
            raise ValueError('output exists; choose a new directory')
        out.mkdir(parents=True)
        created = True
        context.check()
        sources = {p.name: digest(p) for p in Path(__file__).parent.glob('*.py')}
        config = Config().checked()
        os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1',
                          HF_HOME=str(dataset_path('Dataset/cache/huggingface')),
                          CUBLAS_WORKSPACE_CONFIG=':4096:8')
        started = time.perf_counter()
        runtime = NativeRuntime(config, context)
        loaded = time.perf_counter() - started
        import numpy as np
        warm = time.perf_counter()
        runtime.decode(np.zeros(16000, dtype=np.float32), context)
        warmup = time.perf_counter() - warm
        data = SharedDataset(REPOSITORY / 'Dataset')
        predictions = []
        for entry in data.inference_inputs('dev'):
            mid = entry['meeting_id']
            result = runtime.infer(entry['audio_path'], context,
                progress=lambda n, total: print(json.dumps({'meeting_id': mid, 'window': n, 'windows': total}), flush=True))
            if (result['audio_sha256'] != entry['audio_sha256'] or result['duration_sec'] != entry['duration_sec']
                    or result['samples'] != round(entry['duration_sec']*16000)):
                raise ValueError('prediction audio identity differs')
            context.check()
            write_json(out / (mid + '.prediction.json'), result)
            predictions.append((entry, result))
        # No reference access before all four complete predictions are published.
        scores = []
        for entry, prediction in predictions:
            context.check()
            reference = data.reference(entry['meeting_id'])
            text = reference_text(reference)
            value = score(text, prediction['text'])
            write_json(out / (entry['meeting_id'] + '.scoring.json'), {'reference': text, 'hypothesis': prediction['text'], **value})
            scores.append({'meeting_id': entry['meeting_id'], **value,
                           'audio_sha256': prediction['audio_sha256'], 'duration_sec': prediction['duration_sec'],
                           'reference_sha256': canonical_hash(reference), 'prediction_sha256': canonical_hash(prediction),
                           'possible_token_cap_windows': sum(bool(c['generation']['possible_token_cap']) for c in prediction['chunks']),
                           'native_segment_outside_input_count': sum(s['outside_input'] for c in prediction['chunks'] for s in c['generation']['segments']),
                           'inference_seconds': prediction['inference_seconds']})
        summary = {'experiment': 'pretrained-whisper-small-native-timestamp-seek-full-dev-v1',
                   'created_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
                   'code_sha': subprocess.check_output(['git','rev-parse','HEAD'], cwd=REPOSITORY, text=True).strip(),
                   'working_tree_dirty': bool(subprocess.check_output(['git','status','--porcelain'], cwd=REPOSITORY, text=True).strip()),
                   'command': sys.argv, 'source_sha256': sources, 'manifest_sha256': data.manifest_sha256,
                   'config': config.model_dump(), 'legacy_config_sha256': config.identity(),
                   'config_sha256': identity(config), 'inference_policy': POLICY, 'model_lock_sha256': canonical_hash(LOCK),
                   'normalization_policy': NORMALIZER, 'normalization_policy_sha256': canonical_hash(NORMALIZER),
                   'reference_order': 'start_sec, agent ASCII, source word event index',
                   'versions': {p: importlib.metadata.version(p) for p in ('torch','transformers','safetensors','numpy','rapidfuzz','tokenizers','huggingface-hub')},
                   'python': platform.python_version(), 'platform': platform.platform(),
                   'device': runtime.torch.cuda.get_device_name(0), 'cuda_runtime': runtime.torch.version.cuda,
                   'dtype': config.dtype, 'load_seconds': loaded, 'synthetic_silence_warmup_seconds': warmup,
                   'timing_policy': 'same legacy per-meeting WAV/hash/features/generation/synchronization timing; native seek may make multiple generation calls',
                   'meetings': scores, 'corpus': aggregate(scores), 'wall_seconds': time.perf_counter()-started}
        context.check()
        if sources != {p.name: digest(p) for p in Path(__file__).parent.glob('*.py')}:
            raise ValueError('source changed during run')
        write_json(out / 'summary.json', summary)
        print(json.dumps(summary['corpus']))
        return 0
    except (Exception, KeyboardInterrupt) as exc:
        cancelled = isinstance(exc, (KeyboardInterrupt, Cancelled)) or stop.is_set()
        if created:
            failure_record(out, {'status': 'cancelled' if cancelled else 'failed', 'category': type(exc).__name__, 'no_summary_published': True})
        print('Native ASR cancelled' if cancelled else 'Native ASR failed: ' + type(exc).__name__, file=sys.stderr)
        return 130 if cancelled else 1
    finally:
        for sig, handler in handlers.items():
            signal.signal(sig, handler)
