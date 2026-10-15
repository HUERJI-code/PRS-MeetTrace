"""Fresh audio-only ASR and target-independent fresh-emission controlled alignment."""
import gc
import importlib.metadata
import json
import numpy as np
from meettrace_asr.config import canonical_hash
from meettrace_alignment.dev import bind_native, BoundInput
from meettrace_alignment.cli import speech_for, source_window_review, statistics
from meettrace_alignment.runtime import CtcAlignmentService
from meettrace_alignment.window_experiment import FixedEmissions, save_emissions, source_groups
from meettrace_backend.pipeline.contracts import Recognition, RecognizedWord
from meettrace_contracts import WordTimeline
from meettrace_data.io import DataError, digest, write_json
from meettrace_data.manifest import REPOSITORY
from .protocol import (MEETINGS, CHECKPOINT, EPOCH, BASELINE, MODEL_VERSION,
                       identity, read, validate, frozen_tree)


def progress(event, **values):
    print(json.dumps({'event': event, **values}), flush=True)


def prediction_semantics(value):
    # These fields are measured, not part of generation semantics.
    if isinstance(value, dict):
        return {k: prediction_semantics(v) for k, v in value.items()
                if k not in ('wall_seconds', 'decode_seconds', 'inference_seconds',
                             'cuda_peak_allocated_bytes', 'cuda_peak_reserved_bytes')}
    if isinstance(value, list):
        return [prediction_semantics(v) for v in value]
    return value


def compare_asr(new, old):
    # Chunk text, raw token generation and native segments are all exact controls.
    if prediction_semantics(new) != prediction_semantics(old):
        raise DataError('fresh fine-tuned ASR epoch1 semantic parity differs')


def ft_input(original, prediction):
    rec = original.recording
    if (prediction['audio_sha256'] != rec.normalized_sha256
            or prediction['samples'] != rec.normalized_samples
            or prediction['duration_sec'] != rec.duration_sec
            or prediction['model_version'] != MODEL_VERSION
            or prediction['text'] != ' '.join(c['text'] for c in prediction['chunks'] if c['text'])):
        raise DataError('fine-tuned prediction audio/version/text identity differs')
    if [(c['start_sample'], c['end_sample']) for c in prediction['chunks']] != [
            (c['start_sample'], c['end_sample']) for c in original.chunks]:
        raise DataError('fine-tuned source window protocol differs')
    hyp = Recognition(meeting_id=rec.meeting_id, duration_sec=rec.duration_sec,
        model_version=MODEL_VERSION, words=[RecognizedWord(word_id=f'asr-{i:06d}', text=t)
                                           for i, t in enumerate(prediction['text'].split())])
    item = BoundInput(rec, hyp, tuple({k: c[k] for k in ('start_sample', 'end_sample', 'text')}
                                    for c in prediction['chunks']))
    list(source_groups(item))
    return item


def publish_summary(out, name, value, context, frozen):
    context.check()
    if frozen_tree() != frozen:
        raise DataError('execution source/head changed during prediction')
    write_json(out / name, {**value, 'freeze': frozen,
        'all_predictions_published': True, 'reference_body_accessed': False})


def asr(out, context, runtime_factory=None):
    binding, _ = validate(context)
    frozen = frozen_tree()
    bound, _ = bind_native(context)
    if runtime_factory is None:
        from meettrace_whisper_finetune.evaluation import FineTunedNativeRuntime
        runtime_factory = FineTunedNativeRuntime
    runtime = runtime_factory(REPOSITORY / CHECKPOINT, binding, context)
    rows = []
    try:
        for item in bound:
            context.check()
            mid = item.recording.meeting_id
            progress('asr_start', meeting_id=mid)
            result = runtime.infer(item.recording.normalized_path, context,
                progress=lambda n, total: progress('asr_window', meeting_id=mid, window=n, windows=total))
            compare_asr(result, read(REPOSITORY / EPOCH / (mid + '.prediction.json')))
            current = ft_input(item, result)
            context.check()
            name = mid + '.prediction.json'
            write_json(out / name, result)
            rows.append({'meeting_id': mid, 'file_sha256': digest(out / name),
                'recognition_sha256': canonical_hash(current.recognition.model_dump()),
                'words': len(current.recognition.words), 'chunks': len(current.chunks),
                'exact_epoch1_generation_reproduction': True})
        validate(context)
        # Whisper has a distinct effective configuration shape.
        env = {'loading_info': runtime.loading_info,
               'model_version': runtime.model_version,
               'parameter_dtype': str(next(runtime.model.parameters()).dtype),
               'parameter_device': str(next(runtime.model.parameters()).device),
               'attention_implementation': runtime.model.config._attn_implementation,
               'use_cache': runtime.model.config.use_cache,
               'model_training': runtime.model.training,
               'generation_config_sha256': canonical_hash(runtime.model.generation_config.to_dict()),
               'versions': {p: importlib.metadata.version(p) for p in ('torch','transformers','safetensors','numpy')},
               'deterministic': runtime.torch.are_deterministic_algorithms_enabled(),
               'tf32_matmul': runtime.torch.backends.cuda.matmul.allow_tf32,
               'tf32_cudnn': runtime.torch.backends.cudnn.allow_tf32,
               'cuda_runtime': runtime.torch.version.cuda,
               'device': runtime.torch.cuda.get_device_name(0),
               'cuda_peak_allocated_bytes': runtime.torch.cuda.max_memory_allocated(0),
               'cuda_peak_reserved_bytes': runtime.torch.cuda.max_memory_reserved(0)}
        publish_summary(out, 'asr-summary.json', {'meetings': rows, 'environment': env}, context, frozen)
    finally:
        torch = runtime.torch
        del runtime
        gc.collect()
        torch.cuda.empty_cache()


def load_asr(path, bound, context, frozen):
    summary = read(path / 'asr-summary.json')
    check_summary(summary, frozen, MEETINGS)
    result = {}
    for item, row in zip(bound, summary['meetings'], strict=True):
        context.check()
        mid = item.recording.meeting_id
        prediction_path = path / (mid + '.prediction.json')
        if digest(prediction_path) != row['file_sha256']:
            raise DataError('published ASR changed')
        prediction = read(prediction_path)
        compare_asr(prediction, read(REPOSITORY / EPOCH / prediction_path.name))
        current = ft_input(item, prediction)
        if (canonical_hash(current.recognition.model_dump()) != row['recognition_sha256']
                or row['words'] != len(current.recognition.words) or row['chunks'] != len(current.chunks)
                or row.get('exact_epoch1_generation_reproduction') is not True):
            raise DataError('published ASR Recognition changed')
        result[mid] = current
    env = summary['environment']
    if (env['model_version'] != MODEL_VERSION or env['parameter_dtype'] != 'torch.float16'
            or env['parameter_device'] != 'cuda:0' or env['attention_implementation'] != 'eager'
            or env['model_training'] is not False or env['use_cache'] is not True
            or env['deterministic'] is not True or env['tf32_matmul'] is not False or env['tf32_cudnn'] is not False
            or any(env['versions'][p].split('+')[0] != version for p,version in
                   {'torch':'2.10.0','transformers':'4.57.6','safetensors':'0.7.0','numpy':'2.3.4'}.items())
            or any(env['loading_info'].get(k) != [] for k in
                   ('unexpected_keys','missing_keys','mismatched_keys','error_msgs'))):
        raise DataError('published ASR runtime environment differs')
    return result


def check_summary(summary, frozen, meetings):
    if (summary.get('freeze') != frozen or summary.get('all_predictions_published') is not True
            or summary.get('reference_body_accessed') is not False
            or tuple(m['meeting_id'] for m in summary['meetings']) != tuple(meetings)):
        raise DataError('prediction publication/freeze/meeting barrier differs')


def exact_control(timeline, diagnostic, old_timeline, old_diagnostic):
    if (timeline.words != old_timeline.words or timeline.model_version != old_timeline.model_version
            or timeline.meeting_id != old_timeline.meeting_id
            or timeline.duration_sec != old_timeline.duration_sec
            or timeline.transcript_revision != old_timeline.transcript_revision
            or diagnostic['words'] != old_diagnostic['words']
            or diagnostic['ctc'] != old_diagnostic['ctc']):
        raise DataError('fresh native global control public/character/CTC/resources differs')


def alignment(asr_path, out, context, meetings, smoke_path=None):
    validate(context)
    frozen = frozen_tree()
    bound, _ = bind_native(context)
    ft = load_asr(asr_path, bound, context, frozen)
    if tuple(meetings) == MEETINGS[1:]:
        if smoke_path is None:
            raise DataError('full requires reviewed ES2011a smoke artifact')
        load_alignment(smoke_path, bound, ft, context, frozen, MEETINGS[:1], asr_path)
    from meettrace_robust_alignment.runtime import Runtime
    from meettrace_robust_alignment.cli import environment
    runtime = Runtime(context)
    rows = []
    try:
        for old in bound:
            mid = old.recording.meeting_id
            if mid not in meetings:
                continue
            rec = old.recording
            p, centers, meta = runtime.emissions(rec.normalized_path, rec.normalized_samples, context,
                lambda n, total: progress('robust_acoustic', meeting_id=mid, window=n, windows=total))
            with np.load(REPOSITORY / BASELINE / (mid + '.global-emissions.npz'), allow_pickle=False) as cached:
                if not np.array_equal(p, cached['log_probs']) or not np.array_equal(centers, cached['centers']):
                    raise DataError('fresh target-independent Robust emissions differ')
            save_emissions(out / (mid + '.global-emissions.npz'), p, centers)
            row = {'meeting_id': mid, 'exact_cached_emissions_reproduction': True, 'arms': {},
                   'emissions_file_sha256': digest(out / (mid + '.global-emissions.npz'))}
            for arm, item in [('native', old), ('ft', ft[mid])]:
                context.check()
                progress('global_ctc_start', meeting_id=mid, arm=arm)
                service = CtcAlignmentService(FixedEmissions(runtime.vocab, p, centers, meta), item.recognition.model_version)
                service.version = 'ft-robust-' + arm + '-' + identity()[:32]
                timeline, diagnostic = service.align(rec, speech_for(rec), item.recognition, 1, context)
                if arm == 'native':
                    baseline = REPOSITORY / BASELINE
                    exact_control(timeline, diagnostic,
                        WordTimeline.model_validate(read(baseline / (mid + '.words.json'))),
                        read(baseline / (mid + '.diagnostics.json')))
                diagnostic['native_source_window_review'] = source_window_review(timeline, item.chunks)
                name = mid + '.' + arm
                write_json(out / (name + '.words.json'), timeline.model_dump())
                write_json(out / (name + '.diagnostics.json'), diagnostic)
                row['arms'][arm] = {'statistics': statistics(timeline, diagnostic),
                    'timeline_file_sha256': digest(out / (name + '.words.json')),
                    'diagnostics_file_sha256': digest(out / (name + '.diagnostics.json'))}
                progress('global_ctc_published', meeting_id=mid, arm=arm)
            rows.append(row)
        validate(context)
        load_asr(asr_path, bound, context, frozen)
        env = environment(runtime)
        env.update(deterministic=runtime.torch.are_deterministic_algorithms_enabled(),
            tf32_matmul=runtime.torch.backends.cuda.matmul.allow_tf32,
            tf32_cudnn=runtime.torch.backends.cudnn.allow_tf32)
        publish_summary(out, 'alignment-summary.json', {'meetings': rows,
            'asr_summary_sha256': digest(asr_path / 'asr-summary.json'),
            'smoke_summary_sha256': digest(smoke_path / 'alignment-summary.json') if smoke_path else None,
            'environment': env}, context, frozen)
    finally:
        torch = runtime.torch
        del runtime
        gc.collect()
        torch.cuda.empty_cache()


def load_alignment(path, bound, ft, context, frozen, meetings, asr_path, smoke_path=None):
    summary = read(path / 'alignment-summary.json')
    check_summary(summary, frozen, meetings)
    if summary['asr_summary_sha256'] != digest(asr_path / 'asr-summary.json'):
        raise DataError('alignment is bound to a different ASR publication')
    expected_smoke = digest(smoke_path / 'alignment-summary.json') if smoke_path else None
    if summary['smoke_summary_sha256'] != expected_smoke:
        raise DataError('alignment is bound to a different smoke publication')
    env = summary['environment']
    if (env['parameter_dtype'] != 'torch.float32' or env['parameter_device'] != 'cuda:0'
            or env['attention_implementation'] != 'eager' or env['model_training'] is not False
            or env['deterministic'] is not True or env['tf32_matmul'] is not False or env['tf32_cudnn'] is not False
            or any(env['loading_info'].get(k) != [] for k in
                   ('unexpected_keys','missing_keys','mismatched_keys','error_msgs'))
            or any(env['versions'][p].split('+')[0] != version for p,version in
                   {'torch':'2.10.0','transformers':'4.57.6','safetensors':'0.7.0','numpy':'2.3.4'}.items())):
        raise DataError('published Robust runtime environment differs')
    outputs = {}
    for row in summary['meetings']:
        mid = row['meeting_id']
        if row.get('exact_cached_emissions_reproduction') is not True:
            raise DataError('missing fresh emissions control')
        if digest(path / (mid + '.global-emissions.npz')) != row['emissions_file_sha256']:
            raise DataError('published emissions changed')
        with np.load(path / (mid + '.global-emissions.npz'), allow_pickle=False) as fresh, np.load(
                REPOSITORY / BASELINE / (mid + '.global-emissions.npz'), allow_pickle=False) as old:
            for key in ('log_probs','centers'):
                if (fresh[key].dtype != old[key].dtype or fresh[key].shape != old[key].shape
                        or not np.array_equal(fresh[key],old[key])):
                    raise DataError('published fresh emissions differ from frozen control')
            probs, centers = fresh['log_probs'].copy(), fresh['centers'].copy()
        for arm, item in [('native', next(i for i in bound if i.recording.meeting_id == mid)), ('ft', ft[mid])]:
            context.check()
            name = mid + '.' + arm
            stats = row['arms'][arm]
            if (digest(path / (name + '.words.json')) != stats['timeline_file_sha256']
                    or digest(path / (name + '.diagnostics.json')) != stats['diagnostics_file_sha256']):
                raise DataError('published alignment changed')
            timeline = WordTimeline.model_validate(read(path / (name + '.words.json')))
            diagnostic = read(path / (name + '.diagnostics.json'))
            if (timeline.model_version != item.recognition.model_version
                    or timeline.alignment_version != 'ft-robust-' + arm + '-' + identity()[:32]
                    or timeline.meeting_id != mid or timeline.duration_sec != item.recording.duration_sec
                    or timeline.transcript_revision != 1
                    or [(w.word_id, w.text) for w in timeline.words] != [(w.word_id, w.text) for w in item.recognition.words]):
                raise DataError('published alignment word/version identity changed')
            if len(diagnostic['words']) != len(timeline.words):
                raise DataError('diagnostic word count differs')
            for word, detail in zip(timeline.words, diagnostic['words'], strict=True):
                if (word.word_id != detail['word_id'] or word.text != detail['text']
                        or word.alignment_status != ('failed' if detail['reasons'] else 'aligned')
                        or word.start_sec != (None if detail['reasons'] else detail['candidate_start_sec'])
                        or word.end_sec != (None if detail['reasons'] else detail['candidate_end_sec'])):
                    raise DataError('public word differs from raw gates')
            if diagnostic['native_source_window_review'] != source_window_review(timeline,item.chunks):
                raise DataError('source review was not derived from published timeline')
            if stats['statistics'] != statistics(timeline,diagnostic):
                raise DataError('statistics were not derived from published predictions')
            if arm == 'ft':
                # Recompute the actual frozen path/gates, including internal blank spans.
                # A rehashed fabricated raw diagnostic cannot pass this check.
                from meettrace_alignment.ctc import candidates
                from meettrace_alignment.config import POLICY
                from meettrace_robust_alignment.config import model_path
                vocab = read(model_path() / 'vocab.json')
                progress('reload_ctc_control', meeting_id=mid, arm=arm)
                details, ctc = candidates(item.recognition.words, vocab, probs, centers,
                    item.recording.duration_sec, context, block=POLICY['checkpoint_frames'])
                if details != diagnostic['words'] or ctc != diagnostic['ctc']:
                    raise DataError('published FT path/characters/gates/resources differ from emissions')
            if arm == 'native':
                baseline = REPOSITORY / BASELINE
                exact_control(timeline, diagnostic, WordTimeline.model_validate(read(baseline / (mid + '.words.json'))),
                              read(baseline / (mid + '.diagnostics.json')))
            outputs[(mid, arm)] = (item, timeline, diagnostic)
    return summary, outputs
