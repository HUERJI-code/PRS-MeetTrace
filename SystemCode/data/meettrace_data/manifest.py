"""Series-first shared partition and physical participant leakage checks."""
import json
import hashlib
from pathlib import Path
from .io import DataError, secure_path

REPOSITORY = Path(__file__).resolve().parents[3]
MANIFEST = REPOSITORY / 'SystemCode/data/ami.selected.json'
SELECTED = {'train': ['ES2002', 'ES2005'], 'dev': ['ES2011'], 'test': ['ES2004']}
BASE = 'https://groups.inf.ed.ac.uk/ami/AMICorpusMirror/amicorpus/'


def manifest_digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(',', ':'),
                                    ensure_ascii=False, allow_nan=False).encode('utf8')).hexdigest()


def load_manifest(path=MANIFEST):
    path = secure_path(path)
    if path.stat().st_size > 1024 * 1024:
        raise DataError('manifest size bound exceeded')
    value = json.loads(path.read_text(encoding='utf8'))
    validate_manifest(value)
    return value


def validate_manifest(value):
    try:
        return _validate_manifest(value)
    except (KeyError, TypeError, AttributeError) as exc:
        raise DataError('manifest has missing or incorrectly typed fields') from exc


def _validate_manifest(value):
    if (type(value['manifest_version']) is not int or value['manifest_version'] != 1 or value['series'] != SELECTED
            or value['partition'] != 'AMI scenario-only' or value['channel'] != 'Array1-01'
            or value['timeline'] != 'original_recording' or value['sample_rate_hz'] != 16000
            or value['purpose'] != 'development_subset_not_full_benchmark'
            or value['inference_policy'] != 'audio_only_no_reference_hints'):
        raise DataError('manifest differs from frozen development policy')
    expected = {s + c: (s, split) for split, series in SELECTED.items() for s in series for c in 'abcd'}
    observed = {}
    for entry in value['meetings']:
        mid = entry['meeting_id']
        if mid in observed or mid not in expected:
            raise DataError('duplicate or unexpected meeting')
        if (entry['series_id'], entry['split']) != expected[mid]:
            raise DataError('meeting split must inherit whole series')
        if entry['audio_url'] != f'{BASE}{mid}/audio/{mid}.Array1-01.wav':
            raise DataError('audio source differs from frozen channel')
        observed[mid] = entry
    if set(observed) != set(expected):
        raise DataError('every selected series must contain exactly a/b/c/d')
    if value['annotations']['url'] != 'https://groups.inf.ed.ac.uk/ami/AMICorpusAnnotations/ami_public_manual_1.6.2.zip':
        raise DataError('unexpected annotation source')
    annotation = value['annotations']
    if (annotation['version'] != '1.6.2' or type(annotation['bytes']) is not int
            or not 0 < annotation['bytes'] <= 33554432
            or type(annotation['max_bytes']) is not int or annotation['max_bytes'] != 33554432
            or not isinstance(annotation['sha256'], str)
            or __import__('re').fullmatch('[0-9a-f]{64}', annotation['sha256']) is None
            or annotation['checksum_origin'] != 'locally_observed_not_upstream'):
        raise DataError('invalid annotation version/checksum/byte policy')
    if type(value['audio_max_bytes']) is not int or value['audio_max_bytes'] != 209715200:
        raise DataError('audio byte bound differs from input policy')
    for entry in value['meetings']:
        if ('source_bytes' in entry) != ('source_sha256' in entry):
            raise DataError('partial observed audio source identity')
        if 'source_bytes' in entry and (type(entry['source_bytes']) is not int
                or not 0 < entry['source_bytes'] <= value['audio_max_bytes']
                or __import__('re').fullmatch('[0-9a-f]{64}', entry['source_sha256']) is None):
            raise DataError('invalid observed audio source identity')
    return value


def check_participants(manifest, resources):
    by_split = {split: set() for split in SELECTED}
    by_series = {}
    for entry in manifest['meetings']:
        mid, series, split = entry['meeting_id'], entry['series_id'], entry['split']
        if mid not in resources:
            raise DataError(f'missing meeting metadata: {mid}')
        metadata = resources[mid]
        if metadata['split'] != split or metadata['type'] != 'scenario':
            raise DataError(f'official partition mismatch: {mid}')
        participants = set(metadata['participants'].values())
        if set(metadata['participants']) != set('ABCD') or len(participants) != 4:
            raise DataError(f'incomplete/duplicate physical participant map: {mid}')
        if (set(metadata['headset_channels_for_reference_validation_only'].values()) != set('0123')
                or not all(isinstance(p, str) and p and not any(c.isspace() for c in p) for p in participants)):
            raise DataError(f'invalid participant/channel metadata: {mid}')
        if series in by_series and by_series[series] != participants:
            raise DataError(f'physical participants changed inside series: {series}')
        by_series[series] = participants
        by_split[split].update(participants)
    for left, right in (('train', 'dev'), ('train', 'test'), ('dev', 'test')):
        if by_split[left] & by_split[right]:
            raise DataError(f'physical participant leakage: {left}/{right}')
    return {'split_participant_counts': {s: len(p) for s, p in by_split.items()},
            'cross_split_participant_overlap': 0, 'series_complete': True}


def crop_identity(manifest, meeting_id, start_sec, end_sec, duration_sec):
    """Reusable crop provenance. Labels never independently assign their split."""
    import math
    if not all(math.isfinite(v) for v in (start_sec, end_sec, duration_sec)) or not 0 <= start_sec < end_sec <= duration_sec:
        raise DataError('invalid crop on original timeline')
    validate_manifest(manifest)
    entry = next((e for e in manifest['meetings'] if e['meeting_id'] == meeting_id), None)
    if entry is None:
        raise DataError('crop meeting is outside shared selection')
    return {k: entry[k] for k in ('meeting_id', 'series_id', 'split')} | {
        'start_sec': start_sec, 'end_sec': end_sec, 'original_offset_sec': start_sec}
