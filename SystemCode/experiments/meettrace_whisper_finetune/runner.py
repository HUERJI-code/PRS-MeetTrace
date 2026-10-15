"""Dedicated one-run preparation/training orchestration, no background service."""
from contextlib import contextmanager
import copy
import gc
import importlib.metadata
import json
import math
import os
from pathlib import Path
import random
import shutil
import subprocess
import time
import uuid
import numpy as np
from meettrace_asr.artifacts import validate as validate_base
from meettrace_asr.config import canonical_hash, dataset_path, LOCK
from meettrace_backend.pipeline.contracts import Cancelled
from meettrace_data.index import SharedDataset
from meettrace_data.io import DataError, digest, secure_path, write_json
from meettrace_data.manifest import REPOSITORY
from .config import TrainConfig, configure_environment, load_json, sources
from .data import build_plan, cache_features, validate_cache, configure_target_tokenizer
from .engine import TorchBackend, train_epoch, permutation, learning_rate, choose_checkpoint
from .evaluation import baseline_record, verify_base_parity, FineTunedNativeRuntime, evaluate_dev, verify_model_configs, validate_loading_info
from .state import SCHEMA, capture_rng, restore_rng, validate_state, optimizer_pack, restore_optimizer, publish_checkpoint, read_checkpoint


def repository_freeze(binding):
    if (subprocess.check_output(['git','rev-parse','HEAD'], cwd=REPOSITORY, text=True).strip() != binding['code_sha']
            or subprocess.check_output(['git','status','--porcelain'], cwd=REPOSITORY, text=True).strip()
            or sources() != binding['source_sha256']):
        raise DataError('reviewed clean repository HEAD/source freeze changed')


def data_provenance(dataset):
    return {'manifest_sha256': dataset.manifest_sha256,
        'audio_index_sha256': digest(REPOSITORY / 'Dataset/prepared/ami-selected-v1/inference.audio-only.json'),
        'reference_index_sha256': digest(REPOSITORY / 'Dataset/prepared/ami-selected-v1/references.index.json')}


def prepare(run, context, attempt_id=None):
    run = secure_path(run)
    if run.exists():
        raise DataError('run exists; choose a new ignored Dataset directory')
    if subprocess.check_output(['git', 'status', '--porcelain'], cwd=REPOSITORY, text=True).strip():
        raise DataError('prepare requires a clean reviewed source tree')
    config = TrainConfig()
    code_sha = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=REPOSITORY, text=True).strip()
    fingerprints = sources()
    configure_environment(dataset_path('Dataset/cache/huggingface'))
    base = validate_base()
    baseline_root, baseline = baseline_record()
    from transformers import WhisperProcessor
    processor = WhisperProcessor.from_pretrained(base, local_files_only=True,
        language='english', task='transcribe', predict_timestamps=False)
    configure_target_tokenizer(processor.tokenizer)
    dataset = SharedDataset(REPOSITORY / 'Dataset')
    plan = build_plan(dataset, processor.tokenizer,
                      load_json(base / 'config.json')['decoder_start_token_id'], config)
    run.mkdir(parents=True, exist_ok=False)
    if attempt_id:
        write_json(run / ('attempt-' + attempt_id + '.json'), {'command': 'prepare', 'attempt_id': attempt_id})
    binding = {'schema': 'whisper-ft-run-v1', 'run_id': uuid.uuid4().hex,
        'code_sha': code_sha, 'source_sha256': fingerprints, 'config_sha256': config.identity(),
        'plan_sha256': canonical_hash(plan), 'base_lock_sha256': canonical_hash(LOCK),
        'data_provenance': data_provenance(dataset),
        'baseline_summary_sha256': digest(baseline_root / 'summary.json')}
    write_json(run / 'run.json', {'binding': binding, 'config': config.model_dump()})
    write_json(run / 'plan.json', plan)
    cache_features(plan, processor, run / 'features', context)
    if sources() != fingerprints:
        raise DataError('source changed during preparation')
    repository_freeze(binding)
    context.check()
    write_json(run / 'ready.json', {'run_sha256': digest(run / 'run.json'),
        'plan_sha256': canonical_hash(plan), 'cache_manifest_sha256': digest(run / 'features/manifest.json')})
    return {'samples': len(plan['samples']), 'lexical_events': 42517, 'empty_targets': 31,
            'run_id': binding['run_id'], 'config_sha256': config.identity()}


def open_run(run):
    run = secure_path(run)
    record, ready, plan = (load_json(run / f) for f in ('run.json', 'ready.json', 'plan.json'))
    if set(record) != {'binding', 'config'} or set(ready) != {'run_sha256', 'plan_sha256', 'cache_manifest_sha256'}:
        raise DataError('run schema differs')
    config = TrainConfig.model_validate_json(json.dumps(record['config']))
    binding = record['binding']
    repository_freeze(binding)
    if (ready['run_sha256'] != digest(run / 'run.json') or ready['plan_sha256'] != canonical_hash(plan)
            or ready['cache_manifest_sha256'] != digest(run / 'features/manifest.json')
            or binding['plan_sha256'] != canonical_hash(plan) or binding['config_sha256'] != config.identity()
            or binding['base_lock_sha256'] != canonical_hash(LOCK) or binding['source_sha256'] != sources()):
        raise DataError('run/config/plan/source/cache binding differs')
    if (plan['config_sha256'] != config.identity() or len(plan['samples']) != 524
            or any(s['split'] != 'train' for s in plan['samples'])):
        raise DataError('training plan admission changed')
    validate_cache(plan, run / 'features')
    for entry in {s['audio_path']: s for s in plan['samples']}.values():
        if digest(dataset_path(entry['audio_path'])) != entry['audio_sha256']:
            raise DataError('training audio changed since prepare')
    dataset = SharedDataset(REPOSITORY / 'Dataset')
    if data_provenance(dataset) != binding['data_provenance'] or plan['manifest_sha256'] != dataset.manifest_sha256:
        raise DataError('shared manifest/index provenance changed')
    current_audio = {e['meeting_id']: e for e in dataset.inference_inputs('train')}
    for entry in plan['meetings']:
        if (canonical_hash(dataset.reference(entry['meeting_id'])) != entry['reference_sha256']
                or current_audio[entry['meeting_id']]['audio_sha256'] != entry['audio_sha256']):
            raise DataError('train reference changed since prepare')
    root, baseline = baseline_record()
    if binding['baseline_summary_sha256'] != digest(root / 'summary.json'):
        raise DataError('baseline binding differs')
    return config, binding, plan


@contextmanager
def exclusive_run(run):
    path, token = run / '.training.lock', uuid.uuid4().hex
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, 'w', encoding='utf8') as f:
        json.dump({'pid': os.getpid(), 'token': token}, f)
        f.flush()
        os.fsync(f.fileno())
    try:
        yield
    finally:
        if path.exists() and load_json(path).get('token') == token:
            path.unlink()


def load_training_model(path, config):
    import torch
    from transformers import WhisperForConditionalGeneration
    for package, version in {'torch': '2.10.0', 'transformers': '4.57.6', 'safetensors': '0.7.0'}.items():
        if importlib.metadata.version(package).split('+')[0] != version:
            raise DataError('training runtime differs: ' + package)
    if not torch.cuda.is_available() or torch.cuda.device_count() != 1 or not torch.cuda.is_bf16_supported():
        raise DataError('requires one explicit BF16-capable CUDA device; no fallback')
    torch.manual_seed(config.seed)
    random.seed(config.seed)
    np.random.seed(config.seed)
    torch.use_deterministic_algorithms(True)
    torch.backends.cuda.matmul.allow_tf32 = False
    torch.backends.cudnn.allow_tf32 = False
    model, loading = WhisperForConditionalGeneration.from_pretrained(path, local_files_only=True,
        use_safetensors=True, torch_dtype=torch.float32, attn_implementation='eager', output_loading_info=True)
    validate_loading_info(loading)
    # Whisper's fixed sinusoidal encoder positions stay architecturally frozen;
    # all normally trainable parameters are optimized (no new frozen layers).
    model.to('cuda:0').train()
    model.gradient_checkpointing_enable(gradient_checkpointing_kwargs={'use_reentrant': False})
    model.config.use_cache = False
    optimizer = torch.optim.AdamW([p for p in model.parameters() if p.requires_grad],
        lr=config.learning_rate, betas=(.9, .999), eps=1e-8, weight_decay=config.weight_decay,
        foreach=False, fused=False, amsgrad=False, maximize=False, capturable=False, differentiable=False)
    model._meettrace_loading_info = loading
    return model, optimizer


class SmokeComplete(Exception):
    """Three committed updates are a review boundary, never full-run completion."""


@contextmanager
def attempt_ledger(run, attempt_id, binding, started):
    ledger = {'offset': 0.0}
    write_json(run / ('attempt-' + attempt_id + '.json'),
        {'command': 'train', 'attempt_id': attempt_id, 'binding_sha256': canonical_hash(binding)})
    try:
        yield ledger
    finally:
        try:
            write_json(run / ('attempt-end-' + attempt_id + '.json'), {
                'binding_sha256': canonical_hash(binding),
                'wall_seconds_used': float(ledger['offset'] + time.monotonic() - started)})
        except Exception:
            pass


def previous_wall(run, binding):
    maximum = 0.0
    for p in run.glob('attempt-end-*.json'):
        value = load_json(p)
        if (set(value) != {'binding_sha256', 'wall_seconds_used'}
                or value['binding_sha256'] != canonical_hash(binding)
                or type(value['wall_seconds_used']) is not float
                or not math.isfinite(value['wall_seconds_used']) or value['wall_seconds_used'] < 0):
            raise DataError('attempt wall ledger changed')
        maximum = max(maximum, value['wall_seconds_used'])
    return maximum


def model_writer(model):
    def write(path):
        original_config, original_generation = model.config, model.generation_config
        try:
            # 4.57.6 save_pretrained migrates legacy generation fields and can
            # overwrite the pinned suppress_tokens list. Neutralize ONLY a
            # serialization copy; preserve both live original objects exactly.
            model.config = copy.deepcopy(original_config)
            model.generation_config = copy.deepcopy(original_generation)
            for name in model.config._get_non_default_generation_parameters():
                setattr(model.config, name, None)
            model.config.use_cache = True
            model.save_pretrained(path, safe_serialization=True)
        finally:
            model.config, model.generation_config = original_config, original_generation
    return write


def training_settings(torch, model):
    return {'deterministic_algorithms': torch.are_deterministic_algorithms_enabled(),
        'matmul_allow_tf32': torch.backends.cuda.matmul.allow_tf32,
        'cudnn_allow_tf32': torch.backends.cudnn.allow_tf32,
        'parameter_dtypes': sorted({str(p.dtype) for p in model.parameters()}),
        'gradient_checkpointing': model.is_gradient_checkpointing,
        'model_training': model.training,
        'attention_implementation': model.config._attn_implementation,
        'training_use_cache': model.config.use_cache,
        'configured_autocast': 'torch.bfloat16', 'bf16_supported': torch.cuda.is_bf16_supported()}


def copy_model_writer(checkpoint):
    def write(path):
        for name in ('config.json', 'generation_config.json', 'model.safetensors'):
            os.link(checkpoint / name, path / name)
    return write


def train(run, context, resume=None, *, smoke=False, attempt_id=None):
    """Caller owns signal/deadline. A resume receives only remaining wall budget."""
    import torch
    from .state import read_checkpoint
    started = time.monotonic()
    run = secure_path(run)
    config, binding, plan = open_run(run)
    configure_environment(dataset_path('Dataset/cache/huggingface'))
    if (run / 'summary.json').exists():
        raise DataError('run already completed')
    offset = previous_wall(run, binding)
    attempt_id = attempt_id or uuid.uuid4().hex
    if not smoke and resume is None:
        raise DataError('first run must stop at explicit three-update smoke review')
    with exclusive_run(run), attempt_ledger(run, attempt_id, binding, started) as ledger:
        ledger['offset'] = offset
        context.check()
        if offset >= config.wall_seconds:
            raise Cancelled('cumulative wall budget exhausted before GPU load')
        if resume is None:
            if (run / 'checkpoints').exists():
                raise DataError('checkpoints exist; resume one explicitly')
            model, optimizer = load_training_model(validate_base(), config)
            write_json(run / 'parameter-inventory.json', {
                'total_parameters': sum(p.numel() for p in model.parameters()),
                'trainable_parameters': sum(p.numel() for p in model.parameters() if p.requires_grad),
                'frozen_names': [n for n, p in model.named_parameters() if not p.requires_grad],
                'policy': 'all normally trainable parameters; retain architectural fixed sinusoidal encoder positions'})
            state = {'schema': SCHEMA, 'binding': binding, 'updates': 0, 'epoch': 0, 'cursor': 0,
                'permutation': permutation(524, config.seed, 0), 'rng': capture_rng(), 'phase': 'train',
                'best': {'checkpoint': 'pretrained', 'epoch': 0, 'errors': 6238, 'reference_words': 16390,
                    'evaluation_sha256': binding['baseline_summary_sha256'], 'weights_sha256': LOCK['files']['model.safetensors']['sha256']},
                'no_improvement_epochs': 0, 'completed_epochs': 0, 'wall_seconds_used': 0.0}
            state.update(epoch_loss_sum=0.0, epoch_valid_tokens=0, epoch_history=[])
            tensors, metadata = optimizer_pack(model, optimizer, 0)
            checkpoint = publish_checkpoint(run / 'checkpoints', state, model_writer(model), tensors, metadata)
            del model, optimizer
            gc.collect()
            torch.cuda.empty_cache()
            proof = verify_base_parity(context, checkpoint, binding)
            write_json(run / 'base-wrapper-parity.json', {**proof, 'checkpoint': checkpoint.relative_to(run).as_posix(),
                'checkpoint_manifest_sha256': digest(checkpoint / 'manifest.json')})
        else:
            raw = Path(resume)
            if raw.is_absolute() or '..' in raw.parts:
                raise DataError('resume must be relative to the same run')
            checkpoint = secure_path(run / raw)
            state, _, _ = read_checkpoint(checkpoint, run, binding, 524)
            offset = max(offset, state['wall_seconds_used'])
            ledger['offset'] = offset
            parity = load_json(run / 'base-wrapper-parity.json')
            original = secure_path(run / parity['checkpoint'])
            original_state, _, _ = read_checkpoint(original, run, binding, 524)
            if (original_state['updates'] != 0 or parity['checkpoint_manifest_sha256'] != digest(original / 'manifest.json')):
                raise DataError('base wrapper parity checkpoint differs')
        if smoke:
            if (run / 'smoke.json').exists() or state['updates'] >= 3 or state['completed_epochs'] != 0 or state['phase'] != 'train':
                raise DataError('smoke may only continue the original first three updates')
        else:
            proof = load_json(run / 'smoke.json')
            first = secure_path(run / proof['checkpoint'])
            smoke_state, _, _ = read_checkpoint(first, run, binding, 524)
            if (proof['checkpoint_manifest_sha256'] != digest(first / 'manifest.json')
                    or smoke_state['updates'] != 3 or smoke_state['cursor'] != 24
                    or smoke_state['completed_epochs'] != 0 or smoke_state['phase'] != 'train'
                    or proof['peak_allocated_bytes'] > 26 * 1024**3 or not proof['memory_budget_passed']
                    or state['updates'] < 3):
                raise DataError('smoke gate/resume trajectory differs')
        if offset >= config.wall_seconds:
            raise Cancelled('cumulative training wall budget exhausted')
        # Retain caller's tighter deadline, enforce remaining cumulative run budget.
        from meettrace_backend.pipeline.contracts import Context
        context = Context(context.stop, min(context.deadline, started + config.wall_seconds - offset))
        if smoke:
            torch.cuda.reset_peak_memory_stats(0)
        log_root = run / 'updates'
        log_root.mkdir(exist_ok=True)
        while True:
            state, tensors, metadata = read_checkpoint(checkpoint, run, binding, 524)
            if state['phase'] == 'done':
                break
            if state['phase'] == 'train':
                context.check()
                verify_model_configs(checkpoint)
                model, optimizer = load_training_model(checkpoint, config)
                try:
                    maximum = config.epochs * math.ceil(524 / 8)
                    lr = learning_rate(config, state['updates'], maximum) if state['updates'] else config.learning_rate
                    restore_optimizer(model, optimizer, tensors, metadata, state['updates'], lr)
                    restore_rng(state['rng'])
                    backend = TorchBackend(model, optimizer, plan, run / 'features')
                except BaseException:
                    del model, optimizer
                    gc.collect()
                    torch.cuda.empty_cache()
                    raise
                details = {'loading_info': model._meettrace_loading_info,
                    'model_config': model.config.to_dict(), 'generation_config': model.generation_config.to_dict(),
                    'training_config': config.model_dump(), 'binding': binding,
                    'versions': {p: importlib.metadata.version(p) for p in ('torch','transformers','safetensors','numpy')},
                    'gpu': torch.cuda.get_device_name(0), 'bf16_supported': torch.cuda.is_bf16_supported(),
                    'cuda_runtime': torch.version.cuda, 'epoch': state['epoch'] + 1, 'update': state['updates'],
                    'effective_settings': training_settings(torch, model)}
                write_json(run / ('loading-' + uuid.uuid4().hex + '.json'), details)
                print(json.dumps({'event': 'epoch_training_start', 'epoch': state['epoch'] + 1,
                    'cursor': state['cursor'], 'update': state['updates']}), flush=True)
                def save(value):
                    nonlocal checkpoint
                    repository_freeze(binding)
                    value['wall_seconds_used'] = float(offset + time.monotonic() - started)
                    validate_state(value, binding, 524)
                    values, meta = optimizer_pack(model, optimizer, value['updates'])
                    checkpoint = publish_checkpoint(run / 'checkpoints', copy.deepcopy(value), model_writer(model), values, meta)
                    return checkpoint
                def log(value):
                    # Unique immutable attempt records permit replay from an older
                    # explicit checkpoint without overwriting original evidence.
                    value = {**value, 'wall_seconds': float(offset + time.monotonic() - started),
                             'sample_ids': [plan['samples'][i]['sample_id'] for i in value['sample_indices']],
                             'observed_precision': getattr(backend, 'precision_observation', None)}
                    write_json(log_root / (f"{value['update']:06d}-" + uuid.uuid4().hex + '.json'), value)
                    print(json.dumps({'event': 'optimizer_update', **value}), flush=True)
                    if torch.cuda.max_memory_allocated(0) > 26 * 1024**3:
                        save(state)
                        raise DataError('26 GiB allocated memory gate exceeded; no implicit fallback')
                    if smoke and value['update'] == 3:
                        save(state)
                        raise SmokeComplete()
                smoke_report = None
                try:
                    checkpoint = train_epoch(state, backend, config, context, save, log)
                except SmokeComplete:
                    smoke_report = {'status': 'smoke_awaiting_review', 'updates': state['updates'],
                        'cursor': state['cursor'], 'completed_epochs': 0, 'phase': state['phase'],
                        'checkpoint': checkpoint.relative_to(run).as_posix(),
                        'checkpoint_manifest_sha256': digest(checkpoint / 'manifest.json'),
                        'peak_allocated_bytes': torch.cuda.max_memory_allocated(0),
                        'peak_reserved_bytes': torch.cuda.max_memory_reserved(0),
                        'memory_budget_passed': torch.cuda.max_memory_allocated(0) <= 26 * 1024**3,
                        'gpu': torch.cuda.get_device_name(0), 'capability': list(torch.cuda.get_device_capability(0)),
                        'bf16_supported': torch.cuda.is_bf16_supported(), 'cuda_runtime': torch.version.cuda,
                        'versions': {p: importlib.metadata.version(p) for p in ('torch','transformers','safetensors','numpy')},
                        'loading_and_config': load_json(run / 'base-wrapper-parity.json'),
                        'training_loading_and_settings': details,
                        'observed_precision': getattr(backend, 'precision_observation', None), 'binding': binding}
                finally:
                    del backend, model, optimizer
                    gc.collect()
                    torch.cuda.empty_cache()
                if smoke_report is not None:
                    smoke_report['wall_seconds_used'] = float(offset + time.monotonic() - started)
                    write_json(run / 'smoke.json', smoke_report)
                    return smoke_report
                print(json.dumps({'event': 'epoch_training_complete', 'epoch': state['epoch'] + 1,
                    'updates': state['updates'], 'valid_tokens': state['epoch_valid_tokens'],
                    'token_mean_loss': state['epoch_loss_sum'] / state['epoch_valid_tokens']}), flush=True)
                continue
            context.check()
            runtime = FineTunedNativeRuntime(checkpoint, binding, context)
            evaluation_dir = run / 'evaluations' / (f"epoch-{state['epoch'] + 1}-" + uuid.uuid4().hex)
            try:
                summary = evaluate_dev(runtime, SharedDataset(REPOSITORY / 'Dataset'), evaluation_dir, context)
            finally:
                del runtime
                gc.collect()
                torch.cuda.empty_cache()
            candidate = {'checkpoint': checkpoint.relative_to(run).as_posix(), 'epoch': state['epoch'] + 1,
                'errors': summary['corpus']['errors'], 'reference_words': summary['corpus']['reference_words'],
                'evaluation_sha256': digest(evaluation_dir / 'summary.json'),
                'weights_sha256': digest(checkpoint / 'model.safetensors')}
            state['best'] = choose_checkpoint(state['best'], candidate)
            state['epoch_history'].append({'epoch': state['epoch'] + 1, 'loss_sum': state['epoch_loss_sum'],
                'valid_tokens': state['epoch_valid_tokens'],
                'token_mean_loss': state['epoch_loss_sum'] / state['epoch_valid_tokens'],
                'corpus': summary['corpus'], 'selected_epoch': state['best']['epoch']})
            state['epoch'] += 1
            state.update(completed_epochs=state['epoch'], cursor=0,
                epoch_loss_sum=0.0, epoch_valid_tokens=0,
                no_improvement_epochs=state['epoch'] - state['best']['epoch'],
                permutation=permutation(524, config.seed, state['epoch']),
                phase='done' if state['epoch'] == config.epochs or state['epoch'] - state['best']['epoch'] >= config.patience_epochs else 'train',
                wall_seconds_used=float(offset + time.monotonic() - started))
            # The saved training RNG is unchanged by fresh evaluation's seeds.
            validate_state(state, binding, 524)
            checkpoint = publish_checkpoint(run / 'checkpoints', state, copy_model_writer(checkpoint), tensors, metadata)
            print(json.dumps({'event': 'epoch_evaluated', 'epoch': state['completed_epochs'],
                'corpus': summary['corpus'], 'selected_checkpoint_epoch': state['best']['epoch'],
                'no_improvement_epochs': state['no_improvement_epochs']}), flush=True)
        context.check()
        result = {'status': 'completed', 'completed_epochs': state['completed_epochs'],
            'completed_three_epochs': state['completed_epochs'] == config.epochs,
            'early_stopped': state['completed_epochs'] < config.epochs, 'updates': state['updates'],
            'best': state['best'], 'last_checkpoint': checkpoint.relative_to(run).as_posix(),
            'wall_seconds': float(offset + time.monotonic() - started), 'binding': binding,
            'epochs': state['epoch_history'],
            'no_timestamp_training_native_inference_mismatch_disclosed': True}
        if sources() != binding['source_sha256']:
            raise DataError('source changed before final publication')
        open_run(run)  # Recheck bound input/cache/reference identities before success.
        context.check()
        write_json(run / 'summary.json', result)
        return result
