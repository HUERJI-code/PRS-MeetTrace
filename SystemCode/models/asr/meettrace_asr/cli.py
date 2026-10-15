"""Explicit acquisition, local inference and full frozen dev baseline."""
import argparse
import datetime
import importlib.metadata
import json
import os
import platform
import signal
import subprocess
import sys
import threading
import time
from meettrace_backend.pipeline.contracts import Context, Cancelled
from meettrace_data.io import write_json
from meettrace_data.manifest import REPOSITORY
from .config import Config, canonical_hash, dataset_path, LOCK
from .artifacts import acquire, validate


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['download', 'validate', 'infer', 'baseline'])
    parser.add_argument('--config', help='strict JSON configuration, repository relative')
    parser.add_argument('--audio', help='normalized WAV inside ignored Dataset')
    parser.add_argument('--output', default='Dataset/runs/asr/dev-baseline-v1')
    args = parser.parse_args(argv)
    stop = threading.Event()
    handlers = {sig: signal.getsignal(sig) for sig in (signal.SIGINT, signal.SIGTERM)}
    for sig in handlers:
        signal.signal(sig, lambda *_: stop.set())
    context = Context(stop, time.monotonic() + 6 * 3600)
    out = None
    created = False
    try:
        config = (Config.model_validate_json((REPOSITORY / args.config).read_text(encoding='utf8'))
                  if args.config else Config()).checked()
        if args.command == 'infer':
            if not args.audio:
                raise ValueError('--audio is required')
            audio_path = dataset_path(args.audio)
            from .runtime import inspect_audio
            inspect_audio(audio_path)
        if args.command in ('download', 'validate'):
            root = acquire(stop) if args.command == 'download' else validate()
            print(json.dumps({'model_directory': str(root.relative_to(REPOSITORY)),
                              'model_revision': LOCK['revision'], 'bytes': sum(s['bytes'] for s in LOCK['files'].values())}))
            return 0
        out = dataset_path(args.output)
        if out.exists():
            raise ValueError('output already exists; choose a new run directory')
        out.mkdir(parents=True)
        created = True
        # Restrict all library caches to ignored local storage, even in offline mode.
        os.environ['HF_HOME'] = str(dataset_path('Dataset/cache/huggingface'))
        os.environ['HF_HUB_OFFLINE'] = '1'
        os.environ['TRANSFORMERS_OFFLINE'] = '1'
        os.environ['CUBLAS_WORKSPACE_CONFIG'] = ':4096:8'
        from .runtime import Runtime
        from .scoring import score, aggregate, reference_text, POLICY
        wall = time.perf_counter()
        runtime = Runtime(config, context)
        loaded = time.perf_counter() - wall
        # One explicit synthetic silence warmup; excluded from per-meeting timing.
        import numpy as np
        warmup_start = time.perf_counter()
        runtime.decode(np.zeros(16000, dtype=np.float32), context)
        warmup = time.perf_counter() - warmup_start
        if args.command == 'infer':
            result = runtime.infer(audio_path, context)
            context.check()
            write_json(out / 'prediction.json', result)
            print(json.dumps({k: v for k, v in result.items() if k not in ('text', 'chunks')}))
            return 0
        from meettrace_data.index import SharedDataset
        data = SharedDataset(REPOSITORY / 'Dataset')
        inputs = data.inference_inputs('dev')
        predictions = []
        for entry in inputs:
            mid = entry['meeting_id']
            print(json.dumps({'meeting_id': mid, 'state': 'predicting'}), flush=True)
            result = runtime.infer(entry['audio_path'], context,
                progress=lambda n, total: print(json.dumps({'meeting_id': mid, 'window': n, 'windows': total}), flush=True))
            if (result['audio_sha256'] != entry['audio_sha256']
                    or result['duration_sec'] != entry['duration_sec']
                    or result['samples'] != round(entry['duration_sec'] * 16000)):
                raise ValueError('prediction audio identity differs from frozen dev index')
            context.check()
            write_json(out / (mid + '.prediction.json'), result)
            predictions.append((entry, result))
        # All complete audio-only predictions precede first reference read.
        scores = []
        for entry, result in predictions:
            reference = data.reference(entry['meeting_id'])
            text = reference_text(reference)
            value = score(text, result['text'])
            write_json(out / (entry['meeting_id'] + '.scoring.json'), {'reference': text, 'hypothesis': result['text'], **value})
            scores.append({'meeting_id': entry['meeting_id'], **value,
                           'audio_sha256': result['audio_sha256'], 'duration_sec': result['duration_sec'],
                           'reference_sha256': canonical_hash(reference), 'prediction_sha256': canonical_hash(result),
                           'possible_token_cap_windows': sum(bool(c['generation'] and c['generation']['possible_token_cap']) for c in result['chunks']),
                           'inference_seconds': result['inference_seconds']})
        sha = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=REPOSITORY, text=True).strip()
        dirty = bool(subprocess.check_output(['git', 'status', '--porcelain'], cwd=REPOSITORY, text=True))
        versions = {p: importlib.metadata.version(p) for p in ('torch','transformers','safetensors','numpy','rapidfuzz','tokenizers','huggingface-hub')}
        summary = {'experiment': 'pretrained-whisper-small-full-dev-v1',
            'created_utc': datetime.datetime.now(datetime.timezone.utc).isoformat(),
            'code_sha': sha, 'working_tree_dirty': dirty, 'command': sys.argv,
            'manifest_sha256': data.manifest_sha256, 'config': config.model_dump(),
            'config_sha256': config.identity(), 'model_lock_sha256': canonical_hash(LOCK),
            'normalization_policy': POLICY, 'normalization_policy_sha256': canonical_hash(POLICY),
            'reference_order': 'start_sec, agent ASCII, source word event index',
            'versions': versions, 'python': platform.python_version(), 'platform': platform.platform(),
            'device': runtime.torch.cuda.get_device_name(0) if config.device.startswith('cuda') else 'cpu',
            'cuda_runtime': runtime.torch.version.cuda, 'dtype': config.dtype,
            'load_seconds': loaded, 'synthetic_silence_warmup_seconds': warmup,
            'timing_policy': 'per meeting includes WAV validation/hash, features/generation and final hash; GPU synchronized; excludes model load, warmup and scoring',
            'meetings': scores, 'corpus': aggregate(scores), 'wall_seconds': time.perf_counter() - wall}
        context.check()
        write_json(out / 'summary.json', summary)
        print(json.dumps(summary['corpus']))
        return 0
    except (KeyboardInterrupt, InterruptedError, Cancelled):
        if created:
            failure_record(out, {'status': 'cancelled', 'no_summary_published': True})
        print('ASR cancelled', file=sys.stderr)
        return 130
    except Exception as error:
        if created:
            failure_record(out, {'status': 'failed', 'category': type(error).__name__})
        print('ASR failed: ' + type(error).__name__, file=sys.stderr)
        return 1
    finally:
        for sig, handler in handlers.items():
            signal.signal(sig, handler)


def failure_record(out, value):
    try:
        write_json(out / 'failure.json', value)
    except Exception:
        # Preserve the original safe failure even if storage is full/unwritable.
        pass
