"""No pickle: safetensors model/Adam tensors plus strict JSON resume metadata."""
import copy
import json
import os
from pathlib import Path
import random
import math
import re
import uuid
import numpy as np
from meettrace_data.io import DataError, digest, secure_path
from meettrace_asr.config import canonical_hash

SCHEMA = 'whisper-ft-checkpoint-v1'
STATE_KEYS = {'schema', 'binding', 'updates', 'epoch', 'cursor', 'permutation', 'rng',
              'phase', 'best', 'no_improvement_epochs', 'completed_epochs', 'wall_seconds_used',
              'epoch_loss_sum', 'epoch_valid_tokens', 'epoch_history'}


def capture_rng():
    import torch
    n = np.random.get_state()
    return {'python': json.loads(json.dumps(random.getstate())),
            'numpy': [n[0], n[1].tolist(), n[2], n[3], n[4]],
            'torch': torch.get_rng_state().tolist(),
            'cuda': [s.tolist() for s in torch.cuda.get_rng_state_all()]}


def restore_rng(value):
    import torch
    if set(value) != {'python', 'numpy', 'torch', 'cuda'}:
        raise DataError('RNG schema changed')
    def tuples(item):
        return tuple(map(tuples, item)) if isinstance(item, list) else item
    random.setstate(tuples(value['python']))
    n = value['numpy']
    np.random.set_state((n[0], np.array(n[1], dtype=np.uint32), n[2], n[3], n[4]))
    torch.set_rng_state(torch.tensor(value['torch'], dtype=torch.uint8))
    if len(value['cuda']) != 1:
        raise DataError('resume requires original one-device RNG')
    torch.cuda.set_rng_state_all([torch.tensor(value['cuda'][0], dtype=torch.uint8)])


def validate_state(state, binding, count):
    if set(state) != STATE_KEYS or state['schema'] != SCHEMA or state['binding'] != binding:
        raise DataError('checkpoint belongs to a different schema/run/config/source/plan')
    for key in ('updates', 'epoch', 'cursor', 'no_improvement_epochs', 'completed_epochs'):
        if type(state[key]) is not int or state[key] < 0:
            raise DataError('invalid resume counters')
    if type(state['wall_seconds_used']) is not float or not math.isfinite(state['wall_seconds_used']) or state['wall_seconds_used'] < 0:
        raise DataError('invalid cumulative wall budget')
    if (type(state['epoch_loss_sum']) is not float or not math.isfinite(state['epoch_loss_sum'])
            or state['epoch_loss_sum'] < 0 or type(state['epoch_valid_tokens']) is not int
            or state['epoch_valid_tokens'] < 0
            or ((state['cursor'] == 0) != (state['epoch_valid_tokens'] == 0))):
        raise DataError('epoch token-weighted loss counters differ')
    if (state['epoch'] > 3 or state['updates'] > 3 * ((count + 7) // 8) or state['cursor'] > count
            or sorted(state['permutation']) != list(range(count))
            or any(type(i) is not int for i in state['permutation'])
            or state['phase'] not in ('train', 'evaluate', 'done')):
        raise DataError('invalid permutation/cursor/phase')
    if state['phase'] == 'evaluate' and (state['cursor'] != count or state['epoch'] >= 3):
        raise DataError('cannot evaluate an incomplete epoch')
    if state['phase'] == 'train' and state['cursor'] < count and state['cursor'] % 8:
        raise DataError('cursor is not a committed accumulation boundary')
    if state['phase'] == 'done' and state['cursor'] != 0:
        raise DataError('done state must be an evaluated epoch boundary')
    expected_updates = state['epoch'] * ((count + 7) // 8) + (state['cursor'] + 7) // 8
    if state['updates'] != expected_updates or state['completed_epochs'] != state['epoch']:
        raise DataError('optimizer counter does not match committed cursor')
    from .engine import permutation
    if state['permutation'] != permutation(count, 0, state['epoch']):
        raise DataError('shuffle does not match seed/epoch')
    best = state['best']
    if (set(best) != {'checkpoint', 'errors', 'reference_words', 'epoch', 'evaluation_sha256', 'weights_sha256'}
            or any(type(best[k]) is not int for k in ('errors', 'reference_words', 'epoch'))
            or best['reference_words'] != 16390 or not 0 <= best['errors'] <= 6238
            or not 0 <= best['epoch'] <= state['completed_epochs']
            or state['no_improvement_epochs'] != state['completed_epochs'] - best['epoch']):
        raise DataError('best/early-stop state is inconsistent')
    for key in ('evaluation_sha256', 'weights_sha256'):
        if not isinstance(best[key], str) or not re.fullmatch('[0-9a-f]{64}', best[key]):
            raise DataError('invalid best artifact hash')
    cp = Path(best['checkpoint'])
    if (cp.is_absolute() or '..' in cp.parts or len(cp.parts) != (1 if best['epoch'] == 0 else 2)
            or (best['epoch'] == 0 and best['checkpoint'] != 'pretrained')
            or (best['epoch'] > 0 and cp.parts[0] != 'checkpoints')):
        raise DataError('invalid best checkpoint location')
    if state['phase'] == 'done' and state['completed_epochs'] != 3 and state['no_improvement_epochs'] < 2:
        raise DataError('run is not complete or early-stopped')
    history = state['epoch_history']
    if not isinstance(history, list) or len(history) != state['completed_epochs']:
        raise DataError('completed epoch history differs')
    winning_errors, winning_epoch = 6238, 0
    for epoch, record in enumerate(history, 1):
        if (set(record) != {'epoch', 'loss_sum', 'valid_tokens', 'token_mean_loss', 'corpus', 'selected_epoch'}
                or type(record['epoch']) is not int or record['epoch'] != epoch
                or type(record['selected_epoch']) is not int or type(record['valid_tokens']) is not int or record['valid_tokens'] <= 0
                or type(record['loss_sum']) is not float or not math.isfinite(record['loss_sum']) or record['loss_sum'] < 0
                or record['token_mean_loss'] != record['loss_sum'] / record['valid_tokens']):
            raise DataError('epoch loss history invalid')
        corpus = record['corpus']
        if (set(corpus) != {'substitutions','deletions','insertions','errors','hypothesis_words','reference_words','wer'}
                or corpus.get('reference_words') != 16390 or any(type(corpus.get(k)) is not int or corpus[k] < 0
                for k in ('substitutions','deletions','insertions','errors','hypothesis_words','reference_words'))
                or corpus['errors'] != sum(corpus[k] for k in ('substitutions','deletions','insertions'))
                or corpus['hypothesis_words'] != 16390 - corpus['deletions'] + corpus['insertions']
                or corpus.get('wer') != corpus['errors'] / 16390):
            raise DataError('epoch corpus history invalid')
        if corpus['errors'] < winning_errors:
            winning_errors, winning_epoch = corpus['errors'], epoch
        if record['selected_epoch'] != winning_epoch:
            raise DataError('checkpoint selection history invalid')
    if best['epoch'] != winning_epoch or best['errors'] != winning_errors:
        raise DataError('best does not match completed dev decisions')
    validate_rng(state['rng'])
    return state


def validate_rng(value):
    if not isinstance(value, dict) or set(value) != {'python', 'numpy', 'torch', 'cuda'}:
        raise DataError('RNG schema differs')
    p, n = value['python'], value['numpy']
    def ints(values, low, high, length=None):
        return (isinstance(values, list) and (length is None or len(values) == length)
                and all(type(i) is int and low <= i <= high for i in values))
    if (not isinstance(p, list) or len(p) != 3 or p[0] != 3 or not ints(p[1], 0, 2**32 - 1, 625)
            or p[1][-1] > 624 or (p[2] is not None and (type(p[2]) is not float or not math.isfinite(p[2])))):
        raise DataError('Python RNG state invalid')
    if (not isinstance(n, list) or len(n) != 5 or n[0] != 'MT19937' or not ints(n[1], 0, 2**32 - 1, 624)
            or type(n[2]) is not int or not 0 <= n[2] <= 624 or type(n[3]) is not int or n[3] not in (0, 1)
            or type(n[4]) is not float or not math.isfinite(n[4])):
        raise DataError('NumPy RNG state invalid')
    if (not ints(value['torch'], 0, 255) or not 1 <= len(value['torch']) <= 100000
            or not isinstance(value['cuda'], list) or len(value['cuda']) != 1
            or not ints(value['cuda'][0], 0, 255) or not 1 <= len(value['cuda'][0]) <= 100000):
        raise DataError('tensor RNG state invalid')


def optimizer_pack(model, optimizer, updates):
    named = {name: p for name, p in model.named_parameters() if p.requires_grad}
    expected = list(named.values())
    if len(optimizer.param_groups) != 1 or [id(p) for p in optimizer.param_groups[0]['params']] != [id(p) for p in expected]:
        raise DataError('optimizer parameter mapping changed')
    tensors, specs = {}, []
    for name, param in named.items():
        spec = {'name': name, 'shape': list(param.shape), 'dtype': str(param.dtype), 'state': []}
        raw = optimizer.state.get(param, {})
        if updates and set(raw) != {'step', 'exp_avg', 'exp_avg_sq'}:
            raise DataError('incomplete Adam state')
        if not updates and raw:
            raise DataError('unexpected initial Adam state')
        for field in sorted(raw):
            value = raw[field].detach().cpu().contiguous().numpy()
            if value.dtype != np.float32 or not np.isfinite(value).all():
                raise DataError('Adam state dtype/value invalid')
            if field == 'step':
                if value.shape != () or float(value) != updates:
                    raise DataError('Adam step differs from committed update')
            elif list(value.shape) != spec['shape'] or value.dtype != np.float32:
                raise DataError('Adam moment shape/dtype differs')
            key = name + '::' + field
            tensors[key] = np.array(value, copy=True)
            spec['state'].append(field)
        specs.append(spec)
    return tensors, {'schema': 'named-adamw-v1', 'parameters': specs,
                     'lr': optimizer.param_groups[0]['lr']}


def restore_optimizer(model, optimizer, tensors, metadata, updates, expected_lr):
    import torch
    if set(metadata) != {'schema', 'parameters', 'lr'} or metadata['schema'] != 'named-adamw-v1':
        raise DataError('optimizer schema differs')
    named = [(n, p) for n, p in model.named_parameters() if p.requires_grad]
    expected_specs = [{'name': n, 'shape': list(p.shape), 'dtype': str(p.dtype),
                       'state': ['exp_avg', 'exp_avg_sq', 'step'] if updates else []} for n, p in named]
    if metadata['parameters'] != expected_specs or metadata['lr'] != expected_lr:
        raise DataError('optimizer names/shapes/dtypes/lr differ')
    expected_keys = {s['name'] + '::' + f for s in expected_specs for f in s['state']}
    if set(tensors) != expected_keys:
        raise DataError('optimizer tensor count differs')
    for name, p in named:
        raw = {}
        for field in ('exp_avg', 'exp_avg_sq', 'step') if updates else ():
            value = tensors[name + '::' + field]
            if value.dtype != np.float32 or (value.shape != (() if field == 'step' else tuple(p.shape))):
                raise DataError('optimizer tensor shape/dtype differs')
            if (not np.isfinite(value).all() or (field == 'step' and float(value) != updates)
                    or (field == 'exp_avg_sq' and (value < 0).any())):
                raise DataError('optimizer tensor value invalid')
            raw[field] = torch.from_numpy(np.array(value, copy=True)).to('cpu' if field == 'step' else p.device)
        optimizer.state[p] = raw
    optimizer.param_groups[0]['lr'] = expected_lr


def _json(path, value):
    with path.open('x', encoding='utf8', newline='\n') as f:
        json.dump(value, f, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)
        f.write('\n')
        f.flush()
        os.fsync(f.fileno())


def publish_checkpoint(root, state, model_writer, optimizer_tensors, optimizer_metadata):
    """Only this new UUID staging directory is written; partials never selected."""
    from safetensors.numpy import save_file
    root = secure_path(root)
    root.mkdir(parents=True, exist_ok=True)
    token = uuid.uuid4().hex
    temp, final = root / ('.partial-' + token), root / (f"step-{state['updates']:06d}-" + token)
    temp.mkdir()
    model_writer(temp)
    save_file(optimizer_tensors, str(temp / 'optimizer.safetensors'))
    _json(temp / 'optimizer.json', optimizer_metadata)
    _json(temp / 'state.json', state)
    for p in temp.iterdir():
        secure_path(p)
        if not p.is_file():
            raise DataError('checkpoint writer produced a nonfile')
        with p.open('r+b') as f:
            os.fsync(f.fileno())
    files = {p.name: {'bytes': p.stat().st_size, 'sha256': digest(p)} for p in temp.iterdir()}
    required = {'model.safetensors', 'config.json', 'generation_config.json', 'optimizer.safetensors', 'optimizer.json', 'state.json'}
    if set(files) != required:
        raise DataError('checkpoint file set differs')
    _json(temp / 'manifest.json', {'schema': SCHEMA, 'files': files, 'binding': state['binding']})
    if final.exists():
        raise DataError('immutable checkpoint collision')
    temp.rename(final)
    return final


def read_checkpoint(path, run, binding, count):
    from safetensors.numpy import load_file
    path, run = secure_path(path), secure_path(run)
    if path.parent != run / 'checkpoints' or not path.name.startswith('step-'):
        raise DataError('resume is restricted to this run checkpoints')
    manifest = json.loads((path / 'manifest.json').read_text(encoding='utf8'))
    if set(manifest) != {'schema', 'files', 'binding'} or manifest['schema'] != SCHEMA or manifest['binding'] != binding:
        raise DataError('checkpoint manifest belongs to different run')
    required = {'model.safetensors', 'config.json', 'generation_config.json', 'optimizer.safetensors', 'optimizer.json', 'state.json'}
    if set(manifest['files']) != required or {p.name for p in path.iterdir()} != required | {'manifest.json'}:
        raise DataError('checkpoint file set changed')
    for name, spec in manifest['files'].items():
        p = secure_path(path / name)
        cap = 4 * 1024**3 if name == 'optimizer.safetensors' else 2 * 1024**3 if name == 'model.safetensors' else 2 * 1024**2
        if (set(spec) != {'bytes', 'sha256'} or type(spec['bytes']) is not int or not 0 < spec['bytes'] <= cap
                or not isinstance(spec['sha256'], str) or not re.fullmatch('[0-9a-f]{64}', spec['sha256'])
                or not p.is_file() or p.stat().st_size != spec['bytes'] or digest(p) != spec['sha256']):
            raise DataError('checkpoint hash/bytes differ')
    state = validate_state(json.loads((path / 'state.json').read_text(encoding='utf8')), binding, count)
    return state, load_file(str(path / 'optimizer.safetensors')), json.loads((path / 'optimizer.json').read_text(encoding='utf8'))
