"""Explicit network download, deterministic offline prepare/validate and plan."""
import argparse
import json
import signal
import threading
import zipfile
from .io import DataError
from .manifest import MANIFEST, load_manifest
from .pipeline import acquire, dataset_path, prepare
from .manifest import REPOSITORY


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('plan', 'download', 'prepare', 'validate'))
    parser.add_argument('--dataset-root', default='Dataset', help='repository-relative path inside Dataset/')
    parser.add_argument('--manifest', default=str(MANIFEST), help='reviewed manifest path; frozen series/channel policy is always enforced')
    args = parser.parse_args(argv)
    stop = threading.Event()
    previous = {}
    for sig in (signal.SIGINT, signal.SIGTERM):
        previous[sig] = signal.signal(sig, lambda *_: stop.set())
    try:
        manifest_path = __import__('pathlib').Path(args.manifest)
        if not manifest_path.is_absolute():
            manifest_path = REPOSITORY / manifest_path
        manifest = load_manifest(manifest_path)
        root = dataset_path(args.dataset_root)
        if args.command == 'plan':
            print(json.dumps({'dataset_root': args.dataset_root, 'partition': manifest['partition'],
                              'purpose': manifest['purpose'], 'channel': manifest['channel'],
                              'series': manifest['series'], 'meeting_count': len(manifest['meetings']),
                              'audio_download_bound_bytes': len(manifest['meetings']) * manifest['audio_max_bytes'],
                              'annotation_download_bound_bytes': manifest['annotations']['max_bytes']}, indent=2))
        elif args.command == 'download':
            acquire(manifest, root, stop)
        else:
            report = prepare(manifest, root, stop, validate_only=args.command == 'validate')
            print(json.dumps({'meeting_count': report['meeting_count'], 'total_duration_sec': report['total_duration_sec'],
                              'cross_split_participant_overlap': report['cross_split_participant_overlap']}))
        return 0
    except InterruptedError:
        print('data operation cancelled', file=__import__('sys').stderr)
        return 130
    except (DataError, OSError, ValueError, KeyError, EOFError, zipfile.BadZipFile) as exc:
        print(f'data preparation failed: {exc}', file=__import__('sys').stderr)
        return 1
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)
