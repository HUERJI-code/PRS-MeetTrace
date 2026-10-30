"""Regression checks for failures the repository gate must catch."""

import hashlib
import json
from pathlib import Path
from unittest.mock import patch
import tempfile
import unittest
import wave

from check_repository import (REQUIRED_FILES, DATASET_PUBLIC_FILES, SAMPLE_ARTIFACTS,
                              SAMPLE_AUDIO, PROVENANCE, validate)


class RepositoryChecksTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        for name in REQUIRED_FILES:
            self.write(name, '# Placeholder\n')
        for name in SAMPLE_ARTIFACTS - {SAMPLE_AUDIO}:
            self.write(name, '<sample/>' if name.endswith('.xml') else '{}')
        with wave.open(str(self.root / SAMPLE_AUDIO), 'wb') as audio:
            audio.setparams((1, 2, 16000, 0, 'NONE', 'not compressed'))
            audio.writeframes(b'\0\0' * 160)
        self.refresh_provenance()
        self.write('SystemCode/config/project.example.json', json.dumps({
            'project': {'name': 'MeetTrace', 'language': 'en'},
            'models': {'asr': {'owner': 'A', 'name': 'Whisper medium'},
                       'speaker': {'owner': 'B', 'name': 'ECAPA-TDNN'},
                       'vad': {'owner': 'C', 'name': 'lightweight neural VAD'}},
            'audio': {'time_unit': 'seconds', 'timeline': 'original_recording'},
            'summary': {'require_source_segment_ids': True},
        }))

    def refresh_provenance(self):
        self.write(PROVENANCE, json.dumps({'files': {
            name: {'bytes': (self.root / name).stat().st_size,
                   'sha256': hashlib.sha256((self.root / name).read_bytes()).hexdigest()}
            for name in SAMPLE_ARTIFACTS}}))

    def write(self, name, content):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding='utf-8', newline='\n')

    def inspect(self):
        paths = [path.relative_to(self.root).as_posix() for path in self.root.rglob('*') if path.is_file()]
        return validate(self.root, paths)

    def test_scaffold_does_not_claim_application_tests(self):
        errors, modules = self.inspect()
        self.assertEqual(errors, [])
        self.assertEqual(modules, {'python': False, 'frontend': False})

    def test_historical_small_is_rejected_as_current_default(self):
        path = self.root / 'SystemCode/config/project.example.json'
        config = json.loads(path.read_text())
        config['models']['asr']['name'] = 'Whisper small'
        self.write('SystemCode/config/project.example.json', json.dumps(config))
        self.assertTrue(any('Each member must own' in error for error in self.inspect()[0]))

    def test_changed_scope_and_invalid_json_fail(self):
        path = self.root / 'SystemCode/config/project.example.json'
        config = json.loads(path.read_text())
        config['models']['vad']['owner'] = 'A'
        self.write('SystemCode/config/project.example.json', json.dumps(config))
        self.assertTrue(any('Each member must own' in error for error in self.inspect()[0]))
        self.write('SystemCode/config/project.example.json', '{broken')
        self.assertTrue(any('Invalid JSON' in error for error in self.inspect()[0]))
        self.write('SystemCode/config/project.example.json', 'null')
        self.assertTrue(any('missing the agreed structure' in error for error in self.inspect()[0]))

    def test_broken_links_fail_but_fenced_examples_and_urls_do_not(self):
        self.write('README.md', '[system](SystemCode/README.md)\n[web](https://example.com)\n```md\n[example](missing.md)\n```\n')
        self.assertEqual(self.inspect()[0], [])
        self.write('README.md', '[missing](missing.md)\n')
        self.assertTrue(any('Broken local' in error for error in self.inspect()[0]))

    def test_conflict_markers_and_environment_files_fail(self):
        self.write('README.md', '<' * 7 + ' HEAD\nconflicting text\n')
        self.write('.env', 'DEMO_VALUE=not-a-secret\n')
        errors, _ = self.inspect()
        self.assertTrue(any('merge marker' in error for error in errors))
        self.assertTrue(any('Remove local' in error for error in errors))

    def test_new_python_code_cannot_silently_skip_tests(self):
        self.write('SystemCode/backend/app/main.py', 'value = 1\n')
        errors, modules = self.inspect()
        self.assertTrue(modules['python'])
        self.assertTrue(any('requirements-ci.txt' in error for error in errors))
        self.assertTrue(any('real pytest tests' in error for error in errors))

    def test_new_frontend_code_requires_test_and_build_integration(self):
        self.write('SystemCode/frontend/src/App.tsx', 'export const value = 1;\n')
        errors, modules = self.inspect()
        self.assertTrue(modules['frontend'])
        for expected in ['lint', 'test:ci', 'build', 'package-lock.json', 'real *.test.*']:
            self.assertTrue(any(expected in error for error in errors), expected)

    def test_invalid_python_is_detected_without_execution(self):
        self.write('.github/scripts/broken.py', 'def missing_colon()\n    pass\n')
        self.assertTrue(any('Invalid Python syntax' in error for error in self.inspect()[0]))

    def test_each_model_requires_python_test_integration(self):
        for module in ('asr', 'speaker', 'vad'):
            with self.subTest(module=module):
                self.write(f'SystemCode/models/{module}/inference.py', 'value = 1\n')
                errors, modules = self.inspect()
                self.assertTrue(modules['python'])
                self.assertTrue(any('real pytest tests' in error for error in errors))

    def test_raw_audio_weights_and_dataset_cannot_be_tracked(self):
        for name in ('Dataset/raw/meeting.txt', 'recording.wav', 'model.safetensors'):
            with self.subTest(name=name):
                self.write(name, 'local-only\n')
                self.assertTrue(any('Remove local' in error for error in self.inspect()[0]))

    def test_only_explicit_public_dataset_files_are_allowed(self):
        self.assertEqual(self.inspect()[0], [])
        for name in ('Dataset/extra/README.md', 'Dataset/sample/README.md',
                     'Dataset/sample/secret.json', 'Dataset/sample/model.safetensors',
                     'Dataset/sample/another.wav', 'Dataset/sample/meeting.wav',
                     'Dataset/sample/reference.json',
                     'Dataset/bundles/medium-hf-v1/plan.sample.json',
                     'Dataset/raw/audio/another.sample.wav',
                     'Dataset/local-research/asr-expansion-v3/train-windows.json',
                     'Dataset/raw/annotations/words/another.sample.xml'):
            with self.subTest(name=name):
                self.write(name, 'local-only')
                self.assertTrue(any(name in error and 'Remove local' in error
                                    for error in self.inspect()[0]))

    def test_public_sample_size_is_bounded(self):
        (self.root / SAMPLE_AUDIO).write_bytes(b'0' * (1024 * 1024 + 1))
        self.assertTrue(any('exceeds 1 MiB' in error for error in self.inspect()[0]))

    def test_public_sample_must_be_valid_pcm_audio(self):
        self.write(SAMPLE_AUDIO, 'not a WAV')
        self.assertTrue(any('Invalid public sample WAV' in error for error in self.inspect()[0]))
        with wave.open(str(self.root / SAMPLE_AUDIO), 'wb') as audio:
            audio.setparams((2, 2, 44100, 0, 'NONE', 'not compressed'))
            audio.writeframes(b'\0' * 40)
        self.assertTrue(any('mono 16 kHz 16-bit PCM' in error for error in self.inspect()[0]))

    def test_every_public_dataset_file_is_required(self):
        for name in DATASET_PUBLIC_FILES:
            with self.subTest(name=name):
                paths = [path.relative_to(self.root).as_posix()
                         for path in self.root.rglob('*') if path.is_file()]
                paths.remove(name)
                self.assertTrue(any(f'Missing required file: {name}' == error
                                    for error in validate(self.root, paths)[0]))

    def test_truncated_public_audio_is_rejected(self):
        path = self.root / SAMPLE_AUDIO
        path.write_bytes(path.read_bytes()[:-2])
        self.refresh_provenance()
        self.assertTrue(any('Truncated public sample audio' in error
                            for error in self.inspect()[0]))

    def test_manifest_requires_exact_artifact_paths(self):
        for files in ({}, {name: {} for name in SAMPLE_ARTIFACTS | {'unexpected.json'}}):
            with self.subTest(files=files):
                self.write(PROVENANCE, json.dumps({'files': files}))
                self.assertTrue(any('exactly the reviewed' in error for error in self.inspect()[0]))

    def test_all_artifact_checksums_and_sizes_are_verified(self):
        for name in SAMPLE_ARTIFACTS:
            with self.subTest(name=name):
                self.refresh_provenance()
                original = (self.root / name).read_bytes()
                changed = bytearray(original)
                changed[-1] ^= 1
                (self.root / name).write_bytes(changed)
                self.assertTrue(any(name in error and 'does not match provenance' in error
                                    for error in self.inspect()[0]))
                (self.root / name).write_bytes(original + b'\n')
                self.assertTrue(any(name in error and 'does not match provenance' in error
                                    for error in self.inspect()[0]))
                (self.root / name).write_bytes(original)

    def test_manifest_entry_values_are_validated(self):
        name = sorted(SAMPLE_ARTIFACTS)[0]
        for entry in ({'bytes': True, 'sha256': '0' * 64},
                      {'bytes': 0, 'sha256': '0' * 64},
                      {'bytes': 1, 'sha256': 'A' * 64},
                      {'bytes': 1, 'sha256': '0' * 64}):
            with self.subTest(entry=entry):
                self.refresh_provenance()
                data = json.loads((self.root / PROVENANCE).read_text())
                data['files'][name] = entry
                self.write(PROVENANCE, json.dumps(data))
                self.assertTrue(any('provenance' in error for error in self.inspect()[0]))

    def test_public_text_is_bounded_before_reading(self):
        for name in DATASET_PUBLIC_FILES - {SAMPLE_AUDIO}:
            with self.subTest(name=name):
                original = (self.root / name).read_bytes()
                (self.root / name).write_bytes(b'x' * (128 * 1024 + 1))
                self.assertTrue(any(name in error and 'exceeds 128 KiB' in error
                                    for error in self.inspect()[0]))
                (self.root / name).write_bytes(original)

    def test_collection_size_is_bounded(self):
        with patch('check_repository.MAX_SAMPLE_COLLECTION_BYTES', 1):
            self.assertTrue(any('collection exceeds 2 MiB' in error for error in self.inspect()[0]))

    def test_xml_syntax_and_declarations_are_rejected(self):
        name = next(name for name in SAMPLE_ARTIFACTS if name.endswith('.xml'))
        for content in ('<broken>', '<!DOCTYPE sample><sample/>',
                        '<!DOCTYPE sample [<!ENTITY x "value">]><sample>&x;</sample>'):
            with self.subTest(content=content):
                self.write(name, content)
                self.refresh_provenance()
                self.assertTrue(any('Invalid XML' in error for error in self.inspect()[0]))

    def test_sample_json_syntax_is_validated(self):
        name = next(name for name in SAMPLE_ARTIFACTS if name.endswith('.json'))
        self.write(name, '{broken')
        self.refresh_provenance()
        self.assertTrue(any('Invalid JSON' in error for error in self.inspect()[0]))

    def test_timeline_and_summary_sources_are_required(self):
        path = self.root / 'SystemCode/config/project.example.json'
        config = json.loads(path.read_text())
        config['audio']['timeline'] = 'cropped_audio'
        config['summary']['require_source_segment_ids'] = False
        self.write('SystemCode/config/project.example.json', json.dumps(config))
        errors, _ = self.inspect()
        self.assertTrue(any('original recording' in error for error in errors))
        self.assertTrue(any('source segment IDs' in error for error in errors))

    def test_declared_modules_are_selected_for_execution(self):
        self.write('SystemCode/backend/app/main.py', 'value = 1\n')
        self.write('SystemCode/backend/requirements-ci.txt', 'pytest==8.3.5\n')
        self.write('SystemCode/tests/test_example.py', 'def test_example():\n    assert 1 == 1\n')
        self.write('SystemCode/frontend/package.json', json.dumps({
            'scripts': {'lint': 'eslint .', 'test:ci': 'vitest run', 'build': 'vite build'},
        }))
        self.write('SystemCode/frontend/package-lock.json', '{}')
        self.write('SystemCode/frontend/src/App.test.tsx', '// Gate-selection fixture, not an application test.\n')
        errors, modules = self.inspect()
        self.assertEqual(errors, [])
        self.assertEqual(modules, {'python': True, 'frontend': True})


if __name__ == '__main__':
    unittest.main()
