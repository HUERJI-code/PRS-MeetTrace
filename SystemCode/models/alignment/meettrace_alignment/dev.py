"""Frozen native prediction binding, separate from acoustic alignment execution.

Only metadata indexes are opened: no reference JSON/XML body, scoring JSON,
word times, speaker identities, or native coarse segments enter alignment.
"""
from dataclasses import dataclass
import json
from meettrace_asr.config import canonical_hash, dataset_path, LOCK as ASR_LOCK
from meettrace_asr.native import POLICY as NATIVE_POLICY, identity as native_identity
from meettrace_asr.config import Config as AsrConfig
from meettrace_asr.runtime import inspect_audio, windows
from meettrace_backend.pipeline.contracts import Recognition, RecognizedWord, Recording
from meettrace_data.io import DataError, digest, secure_path
from meettrace_data.manifest import REPOSITORY, load_manifest, manifest_digest
from .config import MODULE

ASR_VERSION = 'whisper-small-native-e2e0677b26d243e0f8d30b5e'


def read(path):
    return json.loads(secure_path(path).read_text(encoding='utf8'))


@dataclass(frozen=True)
class BoundInput:
    recording: Recording
    recognition: Recognition
    # Fixed ASR outer-window texts are only for diagnostic sample extraction.
    chunks: tuple


def bind_native(context):
    context.check()
    lock = read(MODULE / 'dev.binding.json')
    report_path = REPOSITORY / 'SystemCode/experiments/whisper-small-dev-omission-audit.summary.json'
    if digest(report_path) != lock['native_report_file_sha256']:
        raise DataError('committed native baseline identity changed')
    baseline = read(report_path)['native_full_dev']
    source = dataset_path('Dataset/runs/asr/dev-native-timestamp-seek-v1')
    summary_path = source / 'summary.json'
    if (digest(summary_path) != lock['native_run_summary_file_sha256']
            or canonical_hash(read(summary_path)) != canonical_hash(baseline)):
        raise DataError('native run summary differs from committed evidence')
    config = AsrConfig().checked()
    if (baseline['config'] != config.model_dump() or baseline['config_sha256'] != native_identity(config)
            or baseline['legacy_config_sha256'] != config.identity()
            or baseline['model_lock_sha256'] != canonical_hash(ASR_LOCK)
            or baseline['inference_policy'] != NATIVE_POLICY
            or baseline['manifest_sha256'] != manifest_digest(load_manifest())):
        raise DataError('native model/config/manifest binding differs')
    prepared = dataset_path('Dataset/prepared/ami-selected-v1')
    indexes = {}
    for kind, name in [('audio', 'inference.audio-only.json'), ('reference', 'references.index.json')]:
        path = prepared / name
        if digest(path) != lock[kind+'_index_file_sha256']:
            raise DataError('native index metadata changed')
        value = read(path)
        if value['manifest_sha256'] != baseline['manifest_sha256']:
            raise DataError('native index manifest differs')
        indexes[kind] = value
    if indexes['audio']['input_policy'] != 'audio_only_no_reference_hints':
        raise DataError('native input index policy differs')
    if indexes['reference']['usage'] != 'training_labels_or_scoring_only':
        raise DataError('reference metadata policy differs')
    result, bindings = [], []
    if [m['meeting_id'] for m in baseline['meetings']] != ['ES2011a', 'ES2011b', 'ES2011c', 'ES2011d']:
        raise DataError('complete native dev meeting order differs')
    for expected in baseline['meetings']:
        context.check()
        mid = expected['meeting_id']
        entry = next(e for e in indexes['audio']['meetings'] if e['meeting_id'] == mid)
        ref = next(e for e in indexes['reference']['meetings'] if e['meeting_id'] == mid)
        path = prepared / (mid + '.wav')
        if (entry['audio_path'] != 'prepared/ami-selected-v1/'+mid+'.wav'
                or ref['reference_path'] != 'prepared/ami-selected-v1/'+mid+'.reference.json'
                or entry['split'] != 'dev' or ref['split'] != 'dev'):
            raise DataError('native meeting metadata differs')
        audio = inspect_audio(path)
        prediction = read(source / (mid + '.prediction.json'))
        if (canonical_hash(prediction) != expected['prediction_sha256']
                or prediction['audio_sha256'] != expected['audio_sha256']
                or expected['audio_sha256'] != entry['audio_sha256']
                or audio['audio_sha256'] != expected['audio_sha256']
                or audio['duration_sec'] != expected['duration_sec'] or entry['duration_sec'] != expected['duration_sec']
                or prediction['duration_sec'] != audio['duration_sec'] or prediction['samples'] != audio['samples']
                or prediction['config_sha256'] != baseline['config_sha256']
                or prediction['legacy_config_sha256'] != baseline['legacy_config_sha256']
                or prediction['model_revision'] != ASR_LOCK['revision']
                or prediction['inference_policy'] != NATIVE_POLICY):
            raise DataError('native prediction/audio identity differs')
        chunks = prediction['chunks']
        if ([(c['start_sample'], c['end_sample']) for c in chunks] != windows(audio['samples'])
                or prediction['text'] != ' '.join(c['text'] for c in chunks if c['text'])):
            raise DataError('native text/window identity differs')
        recording = Recording(meeting_id=mid, duration_sec=audio['duration_sec'], normalized_path=path,
            normalized_sha256=audio['audio_sha256'], normalized_samples=audio['samples'])
        recognition = Recognition(meeting_id=mid, duration_sec=audio['duration_sec'], model_version=ASR_VERSION,
            words=[RecognizedWord(word_id=f'asr-{i:06d}', text=t) for i,t in enumerate(prediction['text'].split())])
        # Discard all native coarse timestamps/generation diagnostics.
        result.append(BoundInput(recording, recognition, tuple({k:c[k] for k in ('start_sample','end_sample','text')} for c in chunks)))
        bindings.append({'meeting_id': mid, 'prediction_sha256': expected['prediction_sha256'],
            'audio_sha256': audio['audio_sha256'], 'reference_canonical_sha256_expected_metadata_only': expected['reference_sha256'],
            'reference_file_sha256_expected_metadata_only': ref['reference_sha256'],
            'recognition_sha256': canonical_hash(recognition.model_dump()), 'recognition_words': len(recognition.words)})
    context.check()
    return result, {'native_config_sha256': baseline['config_sha256'], 'asr_model_revision': ASR_LOCK['revision'],
                    'native_corpus_wer_unchanged': baseline['corpus'], 'manifest_sha256': baseline['manifest_sha256'],
                    'reference_body_accessed': False, 'meetings': bindings, 'binding_file_sha256': digest(MODULE/'dev.binding.json')}
