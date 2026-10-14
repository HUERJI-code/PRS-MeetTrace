"""Offline, auditable shared references and audio-only inference inventory."""
import json
import os
from pathlib import Path
import tempfile
import threading
import wave
from .annotations import read_meeting, read_resources
from .io import DataError, digest, download, extract_selected, make_parent, publish, secure_path, verify_extracted, write_json
from .manifest import REPOSITORY, check_participants, manifest_digest, validate_manifest


def read_json(path):
    return json.loads(secure_path(path).read_text(encoding='utf8'))


def dataset_path(value='Dataset'):
    """CLI data root is explicitly repository-relative within ignored Dataset/."""
    raw = Path(value)
    if raw.is_absolute() or '..' in raw.parts:
        raise DataError('dataset root must be repository-relative inside Dataset/')
    root = secure_path(REPOSITORY / raw)
    allowed = secure_path(REPOSITORY / 'Dataset')
    if not root.is_relative_to(allowed):
        raise DataError('dataset root must stay inside ignored Dataset/')
    return root


def annotation_entries(manifest):
    return ['corpusResources/meetings.xml', '00README_MANUAL.txt', 'LICENCE.txt'] + [
        f'{layer}/{e["meeting_id"]}.{agent}.{layer}.xml'
        for e in manifest['meetings'] for agent in 'ABCD' for layer in ('words', 'segments')]


def acquire(manifest, root, stop):
    validate_manifest(manifest)
    root = secure_path(root)
    source = manifest['annotations']
    print('download annotations', flush=True)
    download(source, root / 'raw/ami_public_manual_1.6.2.zip', stop)
    for entry in manifest['meetings']:
        if stop.is_set():
            raise InterruptedError('download cancelled')
        mid = entry['meeting_id']
        print('download ' + mid, flush=True)
        source = {'url': entry['audio_url'], 'max_bytes': manifest['audio_max_bytes']}
        if 'source_bytes' in entry:
            source.update(bytes=entry['source_bytes'], sha256=entry['source_sha256'])
        observation = root / 'raw' / (mid + '.source.json')
        if observation.exists() and 'sha256' not in source:
            observed = read_json(observation)
            if observed['url'] != source['url']:
                raise DataError('cached source URL changed')
            source.update(observed)
        result = download(source, root / 'raw/audio' / (mid + '.Array1-01.wav'), stop)
        write_json(observation, result)


def verify_sources(manifest, root):
    source = manifest['annotations']
    archive = secure_path(root / 'raw/ami_public_manual_1.6.2.zip')
    if archive.stat().st_size != source['bytes'] or digest(archive) != source['sha256']:
        raise DataError('annotation archive changed')
    results = {}
    for entry in manifest['meetings']:
        mid = entry['meeting_id']
        audio = secure_path(root / 'raw/audio' / (mid + '.Array1-01.wav'))
        observed = read_json(root / 'raw' / (mid + '.source.json'))
        size = audio.stat().st_size
        sha = digest(audio)
        if (observed != {'bytes': size, 'sha256': sha, 'url': entry['audio_url']}
                or not 0 < size <= manifest['audio_max_bytes']):
            raise DataError('audio source differs from immutable observation')
        if 'source_sha256' in entry and (sha != entry['source_sha256'] or size != entry['source_bytes']):
            raise DataError('audio source differs from reviewed source manifest')
        results[mid] = observed
    return archive, results


def wav_metadata(path):
    """Consume PCM frames to detect truncation instead of trusting the header."""
    with wave.open(str(secure_path(path)), 'rb') as audio:
        frames = audio.getnframes()
        rate = audio.getframerate()
        channels = audio.getnchannels()
        width = audio.getsampwidth()
        if rate != 16000 or channels != 1 or width != 2 or audio.getcomptype() != 'NONE':
            raise DataError('selected channel must be 16k mono PCM16 WAV')
        count = 0
        while block := audio.readframes(65536):
            if len(block) % 2:
                raise DataError('partial PCM sample')
            count += len(block) // 2
        if count != frames or not 0 < frames <= 3600 * rate:
            raise DataError('truncated/empty/over-duration PCM audio')
        return {'samples': frames, 'duration_sec': frames / rate, 'sample_rate_hz': rate,
                'channels': channels, 'subtype': 'PCM16'}


def prepare_audio(source, output, source_info, stop, *, validate_only=False):
    from meettrace_backend.audio.process import execute_decode
    from meettrace_backend.audio.decoder import AudioFailure
    from meettrace_backend.audio.types import PreparedAudio
    record = output.with_suffix('.audio.json')
    if output.exists():
        metadata = read_json(record)
        decoded = PreparedAudio.model_validate(metadata['decoder'])
        if (metadata['source_sha256'] != source_info['sha256']
                or digest(output) != metadata['normalized_sha256']
                or wav_metadata(output) != metadata['pcm']
                or decoded.original_channels != 1 or decoded.original_sample_rate_hz != 16000
                or decoded.pts_origin_sec != 0 or decoded.duration_sec != metadata['pcm']['duration_sec']
                or decoded.normalized_samples != metadata['pcm']['samples']):
            raise DataError('prepared audio changed or source identity differs')
        return metadata
    if validate_only:
        raise DataError('missing prepared audio')
    output = make_parent(output)
    fd, name = tempfile.mkstemp(prefix='.ami-decode-', suffix='.wav', dir=output.parent)
    os.close(fd)
    temp = Path(name)
    # Decoder requires a new output path and owns only this invocation's temp.
    temp.unlink()
    try:
        try:
            audio = execute_decode(source, temp, stop)
        except AudioFailure as exc:
            if stop.is_set():
                raise InterruptedError('preparation cancelled') from None
            raise DataError('selected audio decoding failed: ' + exc.code) from None
        pcm = wav_metadata(temp)
        if (audio.original_channels != 1 or audio.original_sample_rate_hz != 16000
                or audio.duration_sec != pcm['duration_sec'] or audio.pts_origin_sec != 0):
            raise DataError('AMI source format/timeline mismatch')
        metadata = {'source_sha256': source_info['sha256'], 'normalized_sha256': digest(temp),
                    'pcm': pcm, 'decoder': audio.model_dump(mode='json')}
        # Metadata before audio allows recovery from interruption without accepting
        # audio lacking identity. Both immutable paths refuse unrelated collisions.
        write_json(record, metadata)
        publish(temp, output)
        return metadata
    finally:
        temp.unlink(missing_ok=True)


def prepare(manifest, root, stop=None, *, validate_only=False):
    validate_manifest(manifest)
    stop = stop or threading.Event()
    root = secure_path(root)
    archive, sources = verify_sources(manifest, root)
    annotations = root / 'raw/annotations'
    extracted = (verify_extracted if validate_only else extract_selected)(archive, annotations, annotation_entries(manifest))
    resources = read_resources(annotations / 'corpusResources/meetings.xml')
    leakage = check_participants(manifest, resources)
    prepared = root / 'prepared/ami-selected-v1'
    inventory, reference_index, report_meetings = [], [], []
    manifest_sha = manifest_digest(manifest)
    for entry in manifest['meetings']:
        if stop.is_set():
            raise InterruptedError('preparation cancelled')
        mid = entry['meeting_id']
        print(('validate ' if validate_only else 'prepare ') + mid, flush=True)
        output = prepared / (mid + '.wav')
        metadata = prepare_audio(root / 'raw/audio' / (mid + '.Array1-01.wav'), output, sources[mid],
                                 stop, validate_only=validate_only)
        duration = metadata['pcm']['duration_sec']
        ref = read_meeting(annotations, mid, resources[mid], duration)
        ref.update(series_id=entry['series_id'], split=entry['split'], duration_sec=duration,
                   manifest_sha256=manifest_sha, annotation_archive_sha256=manifest['annotations']['sha256'],
                   source_audio_sha256=sources[mid]['sha256'],
                   source_annotation_sha256={name: item['sha256'] for name, item in extracted.items()
                                             if name == 'corpusResources/meetings.xml' or Path(name).name.startswith(mid + '.')})
        refpath = prepared / (mid + '.reference.json')
        if validate_only:
            if read_json(refpath) != ref:
                raise DataError('prepared reference differs from source')
        else:
            write_json(refpath, ref)
        inventory.append({'meeting_id': mid, 'series_id': entry['series_id'], 'split': entry['split'],
                          'audio_path': output.relative_to(root).as_posix(),
                          'audio_sha256': metadata['normalized_sha256'], 'duration_sec': duration})
        reference_index.append({'meeting_id': mid, 'series_id': entry['series_id'], 'split': entry['split'],
                                'reference_path': refpath.relative_to(root).as_posix(),
                                'reference_sha256': digest(refpath)})
        words = [w for s in ref['speakers'] for w in s['words']]
        segments = [g for s in ref['speakers'] for g in s['segments']]
        invalid = [{'file': w['provenance']['file'], 'nxt_id': w['id'],
                    'source_raw_time': w['source_raw_time'], 'reason': w['invalid_time_reason']}
                   for w in words if w['time_validity'] == 'invalid_excluded']
        invalid_segments = [{'file': g['provenance']['file'], 'nxt_id': g['id'],
                             'source_raw_time': g['source_raw_time'], 'reason': g['invalid_time_reason']}
                            for g in segments if g['time_validity'] == 'invalid_excluded']
        word_segment_boundary_mismatches = 0
        for speaker in ref['speakers']:
            lookup = {w['id']: w for w in speaker['words']}
            for segment in speaker['segments']:
                if segment['time_validity'] == 'valid':
                    word_segment_boundary_mismatches += sum(
                        lookup[ident]['lexical'] and
                        (lookup[ident]['time']['start_sec'] < segment['start_sec'] or
                         lookup[ident]['time']['end_sec'] > segment['end_sec'])
                        for ident in segment['word_ids'])
        report_meetings.append({**inventory[-1], 'source_bytes': sources[mid]['bytes'],
                               'source_sha256': sources[mid]['sha256'], 'lexical_words': sum(w['lexical'] for w in words),
                               'source_events': len(words), 'transcription_segments': len(segments),
                               'nonlexical_missing_source_time_count': sum(w['time_validity'] == 'not_supplied' for w in words),
                               'lexical_word_vs_transcriber_segment_boundary_mismatches': word_segment_boundary_mismatches,
                               'vad_reference_union_sec': sum(i['end_sec'] - i['start_sec'] for i in ref['vad_reference_union']),
                               'invalid_nonlexical_event_times_excluded': invalid,
                               'invalid_nonlexical_segment_times_excluded': invalid_segments})
    report = {'manifest_sha256': manifest_sha, 'purpose': manifest['purpose'], 'partition': manifest['partition'],
              'channel': manifest['channel'], 'meeting_count': len(inventory),
              'total_duration_sec': sum(i['duration_sec'] for i in inventory), **leakage,
              'annotation_archive': manifest['annotations'], 'extracted_entry_count': len(extracted),
              'meetings': report_meetings,
              'limitations': ['development subset; no full AMI benchmark claim',
                              'word timings are upstream forced alignment, not manual phonetic boundaries',
                              'VAD/speaker reference uses lexical-containing transcriber segments',
                              'nonlexical invalid times retained in reference and explicitly excluded',
                              'model-specific crops/training/inference remain later tasks']}
    artifacts = {prepared / 'inference.audio-only.json': {'manifest_sha256': manifest_sha, 'input_policy': 'audio_only_no_reference_hints', 'meetings': inventory},
                 prepared / 'references.index.json': {'manifest_sha256': manifest_sha, 'usage': 'training_labels_or_scoring_only', 'meetings': reference_index},
                 root / 'runs/ami-selected-v1.audit.json': report}
    for path, value in artifacts.items():
        if validate_only:
            if read_json(path) != value:
                raise DataError('inventory/audit differs from prepared sources')
        else:
            write_json(path, value)
    return report
