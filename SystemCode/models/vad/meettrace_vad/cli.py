"""Immutable local artifacts; dev-only threshold selection, explicit test opt-in."""
import argparse
import json
import wave
from pathlib import Path
from meettrace_data.index import SharedDataset
from meettrace_data.io import DataError, secure_path, write_json
from meettrace_data.manifest import REPOSITORY
from .core import (RATE, FRAME_SAMPLES, POLICY, energies, frame_labels, predict,
                   intervals_from_frames, score, aggregate)


def local_path(raw):
    path = Path(raw)
    if path.is_absolute() or '..' in path.parts or not path.parts or path.parts[0] != 'Dataset':
        raise ValueError('Use a repository-relative path within ignored Dataset/')
    return secure_path(REPOSITORY / path)


def load_rows(dataset, split):
    rows = []
    for entry in dataset.inference_inputs(split):
        total, energy = energies(entry['audio_path'])
        ref = dataset.reference(entry['meeting_id'])
        if ref['duration_sec'] != total / RATE or entry['duration_sec'] != total / RATE:
            raise ValueError('Reference/audio duration mismatch')
        rows.append((entry, total, energy, frame_labels(total, ref['vad_reference_union'])))
    if not rows:
        raise ValueError('No meetings for split')
    return rows


def evaluate(rows, threshold):
    meetings = []
    for entry, total, energy, labels in rows:
        predicted = predict(energy, threshold)
        meetings.append({'meeting_id': entry['meeting_id'], 'series_id': entry['series_id'],
                         'split': entry['split'], 'audio_sha256': entry['audio_sha256'],
                         'duration_sec': total / RATE, 'metrics': score(labels, predicted),
                         'intervals': intervals_from_frames(predicted, total)})
    return {'meetings': meetings, 'micro': aggregate([m['metrics'] for m in meetings])}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['labels', 'tune', 'evaluate'])
    parser.add_argument('--dataset-root', default='Dataset')
    parser.add_argument('--output', required=True)
    parser.add_argument('--split', choices=['train', 'dev', 'test'], default='train')
    parser.add_argument('--selection', help='Frozen dev selection JSON for evaluation')
    parser.add_argument('--allow-test', action='store_true')
    args = parser.parse_args(argv)
    try:
        output = local_path(args.output)
        if args.command == 'tune' and args.split != 'dev':
            raise ValueError('Threshold selection requires --split dev')
        if args.split == 'test' and not args.allow_test:
            raise ValueError('Final test requires --allow-test after configuration freeze')
        if args.command == 'labels' and args.split == 'test':
            raise ValueError('Training-label export is limited to train/dev')
        dataset = SharedDataset(local_path(args.dataset_root))
        rows = load_rows(dataset, args.split)
        result = {'policy': POLICY, 'manifest_sha256': dataset.manifest_sha256,
                  'frame_samples': FRAME_SAMPLES, 'sample_rate_hz': RATE, 'split': args.split}
        if args.command == 'labels':
            result['meetings'] = [{'meeting_id': e['meeting_id'], 'series_id': e['series_id'],
                'split': e['split'], 'audio_sha256': e['audio_sha256'], 'samples': n,
                'labels': labels.astype(int).tolist(), 'speech_frames': int(labels.sum()),
                'silence_frames': int((~labels).sum())} for e, n, _, labels in rows]
        elif args.command == 'tune':
            trials = []
            for threshold in range(-100, -9, 2):
                metrics = aggregate([score(labels, predict(energy, threshold))
                                     for _, _, energy, labels in rows])
                trials.append({'threshold_dbfs': threshold, **metrics})
            valid = [r for r in trials if r['f1'] is not None]
            if not valid:
                raise ValueError('Undefined dev F1; cannot select a threshold')
            best = max(valid, key=lambda r: (r['f1'], r['recall'] or 0, -r['threshold_dbfs']))
            result['dev_meetings'] = [{'meeting_id': e['meeting_id'],
                'audio_sha256': e['audio_sha256'], 'frames': len(labels),
                'speech_frames': int(labels.sum())} for e, _, _, labels in rows]
            result.update(threshold_dbfs=best['threshold_dbfs'], trials=trials,
                          selection_rule='maximum micro F1, then recall, then lower threshold')
        else:
            if not args.selection:
                raise ValueError('Evaluation requires --selection from dev tuning')
            selected = json.loads(local_path(args.selection).read_text(encoding='utf-8'))
            if (selected['policy'] != POLICY or selected['manifest_sha256'] != dataset.manifest_sha256
                    or selected['split'] != 'dev' or selected['frame_samples'] != FRAME_SAMPLES
                    or selected['sample_rate_hz'] != RATE):
                raise ValueError('Selection policy/manifest mismatch')
            threshold = selected['threshold_dbfs']
            result.update(threshold_dbfs=threshold, model_version=f'energy-frame-v1-{threshold}dbfs',
                          **evaluate(rows, threshold))
        write_json(output, result)
        print(json.dumps({'output': str(output), 'command': args.command, 'split': args.split}))
        return 0
    except (ValueError, OSError, KeyError, TypeError, DataError, wave.Error, EOFError) as exc:
        parser.exit(2, f'VAD failed: {exc}\n')
