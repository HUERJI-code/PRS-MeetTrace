"""One native protocol, separate local weight identity; no test split access."""
import gc
import importlib.metadata
import json
import time
import wave
from pathlib import Path
import numpy as np
from meettrace_asr.artifacts import validate as validate_base
from meettrace_asr.config import Config, LOCK, canonical_hash, dataset_path
from meettrace_asr.native import NativeRuntime, NativeWhisperAsrService, POLICY, identity as native_identity
from meettrace_asr.scoring import score, aggregate, reference_text
from meettrace_data.io import DataError, digest, write_json, secure_path
from meettrace_data.manifest import REPOSITORY
from .config import configure_environment


def validate_loading_info(loading):
    keys = {'unexpected_keys', 'mismatched_keys', 'error_msgs', 'missing_keys'}
    if set(loading) != keys or any(not isinstance(loading[k], list) or loading[k] for k in keys):
        raise DataError('weight tensor mapping incomplete; tied missing is not silently allowed')


def baseline_record():
    validate_base()
    published = json.loads((REPOSITORY / 'SystemCode/experiments/whisper-small-dev-omission-audit.summary.json').read_text(encoding='utf8'))
    root = dataset_path(published['native_evidence_directory'])
    if digest(root / 'summary.json') != published['native_summary_file_sha256']:
        raise DataError('frozen native baseline summary changed')
    raw = json.loads((root / 'summary.json').read_text(encoding='utf8'))
    from meettrace_asr import native
    for name, sha in raw['source_sha256'].items():
        if digest(Path(native.__file__).parent / name) != sha:
            raise DataError('native baseline execution source changed')
    if (raw['config_sha256'] != native_identity(Config()) or raw['inference_policy'] != POLICY
            or raw['model_lock_sha256'] != canonical_hash(LOCK)
            or raw['corpus']['reference_words'] != 16390 or raw['corpus']['errors'] != 6238):
        raise DataError('baseline protocol/weights/scoring identity changed')
    from meettrace_data.index import SharedDataset
    audio = SharedDataset(REPOSITORY / 'Dataset').inference_inputs('dev')
    if tuple(m['meeting_id'] for m in raw['meetings']) != tuple('ES2011' + c for c in 'abcd'):
        raise DataError('baseline dev selection changed')
    by_id = {e['meeting_id']: e for e in audio}
    for row in raw['meetings']:
        prediction = json.loads((root / (row['meeting_id'] + '.prediction.json')).read_text(encoding='utf8'))
        entry = by_id[row['meeting_id']]
        if (canonical_hash(prediction) != row['prediction_sha256']
                or prediction['audio_sha256'] != entry['audio_sha256']
                or prediction['samples'] != round(entry['duration_sec'] * 16000)
                or prediction['config_sha256'] != raw['config_sha256']
                or prediction['model_revision'] != LOCK['revision']):
            raise DataError('baseline prediction/audio/model identity changed')
    return root, raw


def verify_base_parity(context, checkpoint, binding):
    """Actual GPU decode is an explicit training preflight, never a CI action."""
    root, summary = baseline_record()
    mid = summary['meetings'][0]['meeting_id']
    prediction = json.loads((root / (mid + '.prediction.json')).read_text(encoding='utf8'))
    if canonical_hash(prediction) != summary['meetings'][0]['prediction_sha256']:
        raise DataError('baseline prediction changed')
    audio = dataset_path('Dataset/prepared/ami-selected-v1/' + mid + '.wav')
    if digest(audio) != prediction['audio_sha256']:
        raise DataError('baseline parity audio changed')
    # This is deliberately the NEW wrapper and a saved/reloaded untrained model,
    # not an old NativeRuntime self-reproduction test.
    runtime = FineTunedNativeRuntime(checkpoint, binding, context)
    try:
        chunk = prediction['chunks'][0]
        with wave.open(str(audio), 'rb') as wav:
            wav.setpos(chunk['start_sample'])
            data = np.frombuffer(wav.readframes(chunk['end_sample'] - chunk['start_sample']), dtype='<i2').astype(np.float32) / 32768.0
        text = runtime.decode(data, context)
        if text != chunk['text'] or runtime.last_decode != chunk['generation']:
            raise DataError('base wrapper parity failed; do not train')
        return {'prediction_sha256': canonical_hash(prediction), 'text_sha256': canonical_hash(text),
                'generation_sha256': canonical_hash(runtime.last_decode), 'baseline_errors': 6238,
                'baseline_reference_words': 16390, 'loading_info': runtime.loading_info,
                'inference_use_cache': runtime.model.config.use_cache,
                'inference_model_training': runtime.model.training,
                'inference_parameter_dtypes': sorted({str(p.dtype) for p in runtime.model.parameters()}),
                'inference_attention_implementation': runtime.model.config._attn_implementation,
                'generation_config_sha256': canonical_hash(runtime.model.generation_config.to_dict()),
                'weights_sha256': runtime.weight_identity['weights_sha256']}
    finally:
        del runtime
        gc.collect()
        import torch
        torch.cuda.empty_cache()


def weight_identity(checkpoint, binding):
    return {'base_model_revision': LOCK['revision'], 'weights_sha256': digest(checkpoint / 'model.safetensors'),
            'training_binding': binding, 'inference_config': Config().model_dump(), 'native_policy': POLICY}


def verify_model_configs(checkpoint):
    root = validate_base()
    base = json.loads((root / 'config.json').read_text(encoding='utf8'))
    local = json.loads((checkpoint / 'config.json').read_text(encoding='utf8'))
    fields = ('model_type', 'vocab_size', 'num_mel_bins', 'd_model', 'encoder_layers', 'decoder_layers',
        'encoder_attention_heads', 'decoder_attention_heads', 'encoder_ffn_dim', 'decoder_ffn_dim',
        'max_source_positions', 'max_target_positions', 'decoder_start_token_id', 'pad_token_id',
        'bos_token_id', 'eos_token_id', 'activation_function', 'scale_embedding')
    if any(local.get(k) != base.get(k) for k in fields) or local.get('use_cache') is not True:
        raise DataError('fine-tuned architecture/inference cache config differs from base')
    for p in (root, checkpoint):
        if (p / 'generation_config.json').stat().st_size > 128 * 1024:
            raise DataError('generation config exceeds bound')
    def generation(path):
        value = json.loads((path / 'generation_config.json').read_text(encoding='utf8'))
        return {k: v for k, v in value.items() if k not in ('transformers_version', '_from_model_config')}
    if generation(root) != generation(checkpoint):
        raise DataError('generation configuration changed during training')


class FineTunedNativeRuntime(NativeRuntime):
    def __init__(self, checkpoint, binding, context):
        context.check()
        self.config = Config().checked()
        configure_environment(dataset_path('Dataset/cache/huggingface'))
        root = validate_base()
        verify_model_configs(checkpoint)
        import torch
        from transformers import WhisperForConditionalGeneration, WhisperProcessor, StoppingCriteria, StoppingCriteriaList
        for package, version in {'torch': '2.10.0', 'transformers': '4.57.6', 'safetensors': '0.7.0'}.items():
            if importlib.metadata.version(package).split('+')[0] != version:
                raise DataError('runtime version differs: ' + package)
        if not torch.cuda.is_available():
            raise DataError('CUDA required; no fallback')
        torch.manual_seed(0)
        torch.use_deterministic_algorithms(True)
        torch.backends.cuda.matmul.allow_tf32 = False
        torch.backends.cudnn.allow_tf32 = False
        self.torch, self.dtype = torch, torch.float16
        self.StoppingCriteria, self.StoppingCriteriaList = StoppingCriteria, StoppingCriteriaList
        self.processor = WhisperProcessor.from_pretrained(root, local_files_only=True)
        self.model, loading = WhisperForConditionalGeneration.from_pretrained(checkpoint,
            local_files_only=True, use_safetensors=True, torch_dtype=self.dtype,
            attn_implementation='eager', output_loading_info=True)
        validate_loading_info(loading)
        self.loading_info = loading
        self.model.to('cuda:0').eval()
        self.model.generation_config.forced_decoder_ids = None
        self.weight_identity = weight_identity(checkpoint, binding)
        self.model_version = 'whisper-small-ft-native-' + canonical_hash(self.weight_identity)[:32]
        context.check()

    def infer(self, path, context, *, progress=None):
        result = super().infer(path, context, progress=progress)
        result.update(base_model_revision=LOCK['revision'], model_revision=self.model_version,
            model_version=self.model_version, weights_sha256=self.weight_identity['weights_sha256'],
            pretrained_native_config_sha256=result['config_sha256'],
            config_sha256=canonical_hash(self.weight_identity))
        return result


class FineTunedWhisperAsrService(NativeWhisperAsrService):
    def __init__(self, runtime):
        if not isinstance(runtime, FineTunedNativeRuntime):
            raise TypeError('requires verified explicit fine-tuned runtime')
        super().__init__(runtime)
        self.version = runtime.model_version


def evaluate_dev(runtime, dataset, out, context):
    from .config import sources
    expected_sources = runtime.weight_identity['training_binding']['source_sha256']
    if sources() != expected_sources:
        raise DataError('fine-tuning execution source changed')
    out.mkdir(parents=True, exist_ok=False)
    started, predictions = time.perf_counter(), []
    for entry in dataset.inference_inputs('dev'):
        context.check()
        mid = entry['meeting_id']
        print(json.dumps({'event': 'dev_meeting_start', 'meeting_id': mid}), flush=True)
        result = runtime.infer(entry['audio_path'], context,
            progress=lambda n, total: print(json.dumps({'event': 'dev_window', 'meeting_id': mid,
                'window': n, 'windows': total}), flush=True))
        if (result['audio_sha256'] != entry['audio_sha256'] or result['duration_sec'] != entry['duration_sec']
                or result['samples'] != round(entry['duration_sec'] * 16000)):
            raise DataError('dev audio identity differs')
        context.check()
        write_json(out / (entry['meeting_id'] + '.prediction.json'), result)
        predictions.append((entry, result))
    if tuple(e['meeting_id'] for e, _ in predictions) != tuple('ES2011' + c for c in 'abcd'):
        raise DataError('dev selection differs')
    scores = []
    # Every complete audio-only prediction is published before first reference.
    for entry, result in predictions:
        context.check()
        reference = dataset.reference(entry['meeting_id'])
        text = reference_text(reference)
        values = score(text, result['text'])
        write_json(out / (entry['meeting_id'] + '.scoring.json'), {'reference': text, **values})
        scores.append({'meeting_id': entry['meeting_id'], **values, 'audio_sha256': result['audio_sha256'],
            'prediction_sha256': canonical_hash(result), 'reference_sha256': canonical_hash(reference),
            'possible_token_cap_windows': sum(bool(c['generation']['possible_token_cap']) for c in result['chunks']),
            'native_segment_outside_input_count': sum(s['outside_input'] for c in result['chunks'] for s in c['generation']['segments'])})
    corpus = aggregate(scores)
    if corpus['reference_words'] != 16390:
        raise DataError('dev denominator differs from frozen baseline')
    summary = {'corpus': corpus, 'meetings': scores, 'weight_identity': runtime.weight_identity,
        'model_version': runtime.model_version, 'wall_seconds': time.perf_counter() - started,
        'protocol': POLICY, 'normalizer': 'english-ascii-v1',
        'no_timestamp_training_native_inference_mismatch_disclosed': True}
    context.check()
    if sources() != expected_sources:
        raise DataError('fine-tuning execution source changed before evaluation publication')
    write_json(out / 'summary.json', summary)
    return summary
