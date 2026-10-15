"""Training labels are confined to the eight frozen training meetings."""
import bisect
import math
import wave
import numpy as np
from meettrace_data.io import DataError, digest, write_json, secure_path
from meettrace_asr.config import canonical_hash, dataset_path, LOCK
from meettrace_data.manifest import REPOSITORY

TRAIN = tuple('ES2002' + c for c in 'abcd') + tuple('ES2005' + c for c in 'abcd')
TARGET_PREFIX = (50258, 50259, 50359, 50363)
TARGET_EOS = 50257


def configure_target_tokenizer(tokenizer):
    """4.57.6 fast tokenizer attributes can disagree with backend templates.

    Explicitly rebuild its postprocessor, then verify actual encoding against
    fixed IDs from the immutable multilingual-small vocabulary, not properties.
    """
    tokenizer.set_prefix_tokens(language='english', task='transcribe', predict_timestamps=False)
    expected = {'<|startoftranscript|>': 50258, '<|en|>': 50259,
                '<|transcribe|>': 50359, '<|notimestamps|>': 50363, '<|endoftext|>': 50257}
    if any(tokenizer.convert_tokens_to_ids(k) != v for k, v in expected.items()):
        raise DataError('target special-token vocabulary differs from pinned multilingual small')
    actual = list(tokenizer('', truncation=False).input_ids)
    if actual != [*TARGET_PREFIX, TARGET_EOS]:
        raise DataError('actual target backend did not install complete English/transcribe prefix')
    return {'prefix_ids': list(TARGET_PREFIX), 'eos_id': TARGET_EOS, 'actual_empty_ids': actual,
            'tokenizer_class': type(tokenizer).__name__}


def partition(total, events):
    """events: unique ID, integer start/end samples, agent, source index, text.

    Zero-duration points belong to the right half-open window; a point exactly
    at total belongs to the last window. Positive-duration words must be wholly
    contained. All PCM and all events are accounted for, never truncated.
    """
    if type(total) is not int or total <= 0:
        raise DataError('invalid PCM size')
    ids = [e['id'] for e in events]
    if len(set(ids)) != len(ids):
        raise DataError('duplicate lexical event')
    for e in events:
        if (type(e['start']) is not int or type(e['end']) is not int
                or not 0 <= e['start'] <= e['end'] <= total):
            raise DataError('invalid lexical sample boundaries')
    endpoints = sorted({p for e in events for p in (e['start'], e['end'])})
    # Positive interiors matter. Shared endpoints between adjacent words are safe.
    safe = [p for p in endpoints if not any(e['start'] < p < e['end'] for e in events)]
    bounds, fallbacks = [0], []
    while bounds[-1] + 480000 < total:
        start, ideal = bounds[-1], bounds[-1] + 480000
        cut = ideal
        if any(e['start'] < ideal < e['end'] for e in events):
            candidates = safe[bisect.bisect_left(safe, start + 240000):bisect.bisect_right(safe, ideal)]
            if candidates:
                cut = candidates[-1]
        crossing = [e['id'] for e in events if e['start'] < cut < e['end']]
        if crossing:
            fallbacks.append({'sample': cut, 'word_ids': crossing})
        bounds.append(cut)
    bounds.append(total)
    result = [{'start_sample': a, 'end_sample': b, 'events': []} for a, b in zip(bounds, bounds[1:])]
    for e in sorted(events, key=lambda e: (e['start'], e['agent'], e['source_index'])):
        # Integer doubled midpoint avoids floats and ambiguous half-samples.
        k = min(len(result) - 1, bisect.bisect_right([b * 2 for b in bounds], e['start'] + e['end']) - 1)
        result[k]['events'].append(e)
    assert sum(r['end_sample'] - r['start_sample'] for r in result) == total
    assert sum(len(r['events']) for r in result) == len(events)
    return result, fallbacks


def target_labels(tokenizer, text, decoder_start):
    ids = list(tokenizer(text, truncation=False).input_ids)
    if (type(decoder_start) is not int or decoder_start != TARGET_PREFIX[0]
            or ids[:len(TARGET_PREFIX)] != list(TARGET_PREFIX)
            or tokenizer.eos_token_id != TARGET_EOS
            or any(type(i) is not int for i in ids)):
        raise DataError('actual target encoding lacks frozen English/transcribe/no-timestamp prefix')
    if any(not 0 <= i < TARGET_EOS for i in ids[len(TARGET_PREFIX):-1]):
        raise DataError('unexpected special token inside lexical target')
    ids = ids[1:]
    if not ids or len(ids) > 448 or ids[-1] != tokenizer.eos_token_id:
        raise DataError('target exceeds decoder budget or lacks EOS')
    return ids


def pad_labels(sequences, pad_token):
    """Mask padding by LENGTH, never by token ID: EOS and PAD share an ID."""
    if not sequences or any(not s for s in sequences):
        raise DataError('empty target sequence')
    labels = np.full((len(sequences), max(map(len, sequences))), -100, dtype=np.int64)
    for i, seq in enumerate(sequences):
        labels[i, :len(seq)] = seq
    return labels


def build_plan(dataset, tokenizer, decoder_start, config):
    inputs = dataset.inference_inputs('train')
    if tuple(sorted(e['meeting_id'] for e in inputs)) != tuple(sorted(TRAIN)):
        raise DataError('training meetings differ from frozen train split')
    samples, meetings, all_ids = [], [], []
    for entry in inputs:
        if entry['split'] != 'train':
            raise DataError('non-train sample')
        ref = dataset.reference(entry['meeting_id'])
        if ref['split'] != 'train':
            raise DataError('reference is not train')
        total = round(entry['duration_sec'] * 16000)
        events = []
        for speaker in ref['speakers']:
            for i, word in enumerate(speaker['words']):
                if word['lexical']:
                    if word['time_validity'] != 'valid':
                        raise DataError('invalid lexical event cannot be discarded')
                    events.append({'id': word['id'], 'start': round(word['time']['start_sec'] * 16000),
                        'end': round(word['time']['end_sec'] * 16000), 'agent': speaker['agent'],
                        'source_index': i, 'text': word['text']})
        windows, fallbacks = partition(total, events)
        # A fallback is visible in diagnostics, never silently accepted for training.
        if fallbacks:
            raise DataError('word-safe partition requires reviewed fallback: ' + str(fallbacks))
        for i, window in enumerate(windows):
            for event in window['events']:
                if not window['start_sample'] <= event['start'] <= event['end'] <= window['end_sample']:
                    raise DataError('word is not contained after quantization')
            text = ' '.join(e['text'] for e in window['events'])
            labels = target_labels(tokenizer, text, decoder_start)
            ids = [e['id'] for e in window.pop('events')]
            all_ids.extend(ids)
            samples.append({'sample_id': f"{entry['meeting_id']}-{i:04d}", 'meeting_id': entry['meeting_id'],
                'split': 'train', 'audio_path': secure_path(entry['audio_path']).relative_to(REPOSITORY).as_posix(), 'audio_sha256': entry['audio_sha256'],
                **window, 'word_ids': ids, 'labels': labels, 'text': text})
        meetings.append({'meeting_id': entry['meeting_id'], 'samples': len(windows),
                         'audio_sha256': entry['audio_sha256'], 'reference_sha256': canonical_hash(ref)})
    if len(set(all_ids)) != len(all_ids) or len(all_ids) != 42517 or len(samples) != 524:
        raise DataError('training event/sample counts differ from reviewed selection')
    if sum(not s['word_ids'] for s in samples) != 31:
        raise DataError('empty-target count differs from reviewed selection')
    return {'schema': 'whisper-train-plan-v1', 'config_sha256': config.identity(),
            'target_tokenizer_proof': configure_target_tokenizer(tokenizer),
            'manifest_sha256': dataset.manifest_sha256, 'meetings': meetings, 'samples': samples}


def cache_features(plan, processor, root, context):
    """Explicit prepare stage only. No feature extraction during normal CI."""
    from safetensors.numpy import save_file
    root = secure_path(root)
    root.mkdir(parents=True, exist_ok=False)
    files = {}
    for sample in plan['samples']:
        context.check()
        source = dataset_path(sample['audio_path'])
        with wave.open(str(source), 'rb') as audio:
            audio.setpos(sample['start_sample'])
            count = sample['end_sample'] - sample['start_sample']
            raw = audio.readframes(count)
        if len(raw) != count * 2:
            raise DataError('training PCM truncated')
        values = np.frombuffer(raw, dtype='<i2').astype(np.float32) / 32768.0
        features = processor(values, sampling_rate=16000, return_tensors='np', return_attention_mask=True)
        arrays = {'features': np.array(features.input_features[0], copy=True),
                  'attention_mask': np.array(features.attention_mask[0], copy=True)}
        validate_arrays(arrays, count)
        dest = root / (sample['sample_id'] + '.safetensors')
        save_file(arrays, str(dest))
        files[dest.name] = {'sha256': digest(dest), 'bytes': dest.stat().st_size}
    # Recheck whole inputs after all crops; no late mutation can enter a ready cache.
    for sample in {s['audio_path']: s for s in plan['samples']}.values():
        if digest(dataset_path(sample['audio_path'])) != sample['audio_sha256']:
            raise DataError('training audio changed during preparation')
    context.check()
    write_json(root / 'manifest.json', {'plan_sha256': canonical_hash(plan),
               'base_lock_sha256': canonical_hash(LOCK), 'files': files})


def validate_arrays(arrays, samples):
    if (set(arrays) != {'features', 'attention_mask'} or arrays['features'].shape != (80, 3000)
            or arrays['features'].dtype != np.float32 or not np.isfinite(arrays['features']).all()
            or arrays['attention_mask'].shape != (3000,) or arrays['attention_mask'].dtype.kind not in 'iu'):
        raise DataError('invalid cached feature/mask dimensions/dtypes/values')
    expected = np.arange(3000) < min(3000, (samples + 159) // 160)
    if not np.array_equal(arrays['attention_mask'], expected):
        raise DataError('cached attention mask differs from PCM length')


def validate_cache(plan, root):
    root = secure_path(root)
    manifest = __import__('json').loads(secure_path(root / 'manifest.json').read_text(encoding='utf8'))
    if (set(manifest) != {'plan_sha256', 'base_lock_sha256', 'files'}
            or manifest['plan_sha256'] != canonical_hash(plan)
            or manifest['base_lock_sha256'] != canonical_hash(LOCK)):
        raise DataError('cache identity differs from plan/processor/base')
    expected = {s['sample_id'] + '.safetensors' for s in plan['samples']}
    if set(manifest['files']) != expected or {p.name for p in root.iterdir()} != expected | {'manifest.json'}:
        raise DataError('cache file set differs')
    for name, spec in manifest['files'].items():
        path = secure_path(root / name)
        if (set(spec) != {'bytes', 'sha256'} or path.stat().st_size != spec['bytes']
                or digest(path) != spec['sha256']):
            raise DataError('cached tensor changed')
    return manifest


def load_batch(plan, indices, cache, manifest=None):
    from safetensors.numpy import load_file
    manifest = manifest or validate_cache(plan, cache)
    values = []
    for i in indices:
        sample = plan['samples'][i]
        path = secure_path(cache / (sample['sample_id'] + '.safetensors'))
        spec = manifest['files'][path.name]
        if path.stat().st_size != spec['bytes'] or digest(path) != spec['sha256']:
            raise DataError('cached tensor changed before use')
        arrays = load_file(str(path))
        validate_arrays(arrays, sample['end_sample'] - sample['start_sample'])
        values.append(arrays)
    return {'features': np.stack([v['features'] for v in values]),
            'attention_mask': np.stack([v['attention_mask'] for v in values]),
            'labels': pad_labels([plan['samples'][i]['labels'] for i in indices], 50257)}
