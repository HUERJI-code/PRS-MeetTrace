"""Hash-checked references for B/C and separate audio-only inference inputs."""
from pathlib import Path
import threading
from .io import DataError, digest, secure_path
from .manifest import crop_identity, load_manifest, manifest_digest, validate_manifest
from .pipeline import prepare_audio, read_json


class SharedDataset:
    """Open completed shared artifacts; component crop generation stays downstream."""

    def __init__(self, root, manifest=None):
        self.root = secure_path(root)
        self.manifest = manifest or load_manifest()
        validate_manifest(self.manifest)
        self.manifest_sha256 = manifest_digest(self.manifest)
        self.selected = {e['meeting_id']: e for e in self.manifest['meetings']}
        self.reference_index = read_json(self.root / 'prepared/ami-selected-v1/references.index.json')
        self.audio_index = read_json(self.root / 'prepared/ami-selected-v1/inference.audio-only.json')
        expected = {e['meeting_id']: (e['series_id'], e['split']) for e in self.manifest['meetings']}
        for index in (self.reference_index, self.audio_index):
            if index['manifest_sha256'] != self.manifest_sha256:
                raise DataError('index manifest identity differs from selection')
            entries = index['meetings']
            if len(entries) != len(expected) or {e['meeting_id'] for e in entries} != set(expected):
                raise DataError('index does not contain the complete shared selection')
            for entry in entries:
                if (entry['series_id'], entry['split']) != expected[entry['meeting_id']]:
                    raise DataError('index split differs from shared manifest')
                mid = entry['meeting_id']
                path_field, suffix = ('audio_path', '.wav') if index is self.audio_index else ('reference_path', '.reference.json')
                if entry[path_field] != 'prepared/ami-selected-v1/' + mid + suffix:
                    raise DataError('index path differs from meeting standard artifact')

    def _path(self, relative):
        raw = Path(relative)
        if raw.is_absolute() or '..' in raw.parts:
            raise DataError('index path escapes dataset root')
        path = secure_path(self.root / raw)
        if not path.is_relative_to(self.root):
            raise DataError('index path escapes dataset root')
        return path

    def reference(self, meeting_id):
        entry = next((e for e in self.reference_index['meetings'] if e['meeting_id'] == meeting_id), None)
        if entry is None:
            raise DataError('unknown shared meeting')
        path = self._path(entry['reference_path'])
        if digest(path) != entry['reference_sha256']:
            raise DataError('reference checksum changed')
        value = read_json(path)
        if (value['meeting_id'], value['series_id'], value['split']) != (meeting_id, entry['series_id'], entry['split']):
            raise DataError('reference identity differs from index')
        expected = self.selected[meeting_id]
        if (value['manifest_sha256'] != self.manifest_sha256
                or value['annotation_archive_sha256'] != self.manifest['annotations']['sha256']
                or ('source_sha256' in expected and value['source_audio_sha256'] != expected['source_sha256'])):
            raise DataError('reference source/manifest provenance differs')
        return value

    def inference_inputs(self, split):
        if split not in ('train', 'dev', 'test'):
            raise DataError('unknown split')
        if self.audio_index['input_policy'] != 'audio_only_no_reference_hints':
            raise DataError('invalid inference input policy')
        result = []
        permitted = {'meeting_id', 'series_id', 'split', 'audio_path', 'audio_sha256', 'duration_sec'}
        for entry in self.audio_index['meetings']:
            if set(entry) != permitted:
                raise DataError('unexpected inference hints/fields')
            if entry['split'] == split:
                path = self._path(entry['audio_path'])
                if digest(path) != entry['audio_sha256']:
                    raise DataError('inference audio checksum changed')
                expected = self.selected[entry['meeting_id']]
                source_info = ({'sha256': expected['source_sha256']} if 'source_sha256' in expected
                               else read_json(self.root / 'raw' / (entry['meeting_id'] + '.source.json')))
                metadata = prepare_audio(None, path, source_info, threading.Event(), validate_only=True)
                if metadata['pcm']['duration_sec'] != entry['duration_sec'] or metadata['normalized_sha256'] != entry['audio_sha256']:
                    raise DataError('inference duration/audio differs from prepared metadata')
                result.append({**entry, 'audio_path': path})
        return result

    def crop(self, meeting_id, start_sec, end_sec):
        ref = self.reference(meeting_id)
        return crop_identity(self.manifest, meeting_id, start_sec, end_sec, ref['duration_sec'])
