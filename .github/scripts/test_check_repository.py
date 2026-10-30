"""Regression checks for failures the repository gate must catch."""

import hashlib
import json
from pathlib import Path
import tempfile
import unittest
import wave

from check_repository import REQUIRED_FILES, validate


class RepositoryChecksTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        for name in REQUIRED_FILES:
            self.write(name, '# Placeholder\n')
        self.write('Dataset/sample/reference.json', '{}')
        self.write('Dataset/sample/provenance.json', '{}')
        with wave.open(str(self.root / 'Dataset/sample/meeting.wav'), 'wb') as audio:
            audio.setparams((1, 2, 16000, 0, 'NONE', 'not compressed'))
            audio.writeframes(b'\0\0' * 160)
        self.write('Dataset/sample/provenance.json', json.dumps({
            'sha256': hashlib.sha256((self.root / 'Dataset/sample/meeting.wav').read_bytes()).hexdigest(),
            'files': {'reference.json': {'bytes': 2, 'sha256': hashlib.sha256(b'{}').hexdigest()}},
        }))
        self.write('SystemCode/config/project.example.json', json.dumps({
            'project': {'name': 'MeetTrace', 'language': 'en'},
            'models': {'asr': {'owner': 'A', 'name': 'Whisper medium'},
                       'speaker': {'owner': 'B', 'name': 'ECAPA-TDNN'},
                       'vad': {'owner': 'C', 'name': 'lightweight neural VAD'}},
            'audio': {'time_unit': 'seconds', 'timeline': 'original_recording'},
            'summary': {'require_source_segment_ids': True},
        }))

    def write(self, name, content):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding='utf-8')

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
        self.write('README.md', '[rules](AGENTS.md)\n[web](https://example.com)\n```md\n[example](missing.md)\n```\n')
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
                     'Dataset/sample/another.wav'):
            with self.subTest(name=name):
                self.write(name, 'local-only')
                self.assertTrue(any(name in error and 'Remove local' in error
                                    for error in self.inspect()[0]))

    def test_public_sample_size_is_bounded(self):
        (self.root / 'Dataset/sample/meeting.wav').write_bytes(b'0' * (1024 * 1024 + 1))
        self.assertTrue(any('exceeds 1 MiB' in error for error in self.inspect()[0]))

    def test_public_sample_must_be_valid_pcm_audio(self):
        self.write('Dataset/sample/meeting.wav', 'not a WAV')
        self.assertTrue(any('Invalid public sample WAV' in error for error in self.inspect()[0]))
        with wave.open(str(self.root / 'Dataset/sample/meeting.wav'), 'wb') as audio:
            audio.setparams((2, 2, 44100, 0, 'NONE', 'not compressed'))
            audio.writeframes(b'\0' * 40)
        self.assertTrue(any('mono 16 kHz 16-bit PCM' in error for error in self.inspect()[0]))

    def test_public_sample_checksum_is_required_and_verified(self):
        self.write('Dataset/sample/provenance.json', '{}')
        self.assertTrue(any('requires a lowercase SHA-256' in error for error in self.inspect()[0]))
        self.write('Dataset/sample/provenance.json', json.dumps({'sha256': '0' * 64}))
        self.assertTrue(any('does not match provenance SHA-256' in error for error in self.inspect()[0]))

    def test_public_reference_checksum_and_size_are_required(self):
        provenance_path = self.root / 'Dataset/sample/provenance.json'
        provenance = json.loads(provenance_path.read_text(encoding='utf-8'))
        del provenance['files']
        self.write('Dataset/sample/provenance.json', json.dumps(provenance))
        self.assertTrue(any('requires reference.json byte count' in error for error in self.inspect()[0]))

    def test_public_reference_tampering_is_rejected(self):
        # Same-length valid JSON proves the hash is checked independently of size.
        self.write('Dataset/sample/reference.json', '[]')
        self.assertTrue(any('reference.json does not match provenance' in error
                            for error in self.inspect()[0]))
        # Original content plus line-ending bytes proves the byte count is checked too.
        reference_path = self.root / 'Dataset/sample/reference.json'
        reference_path.write_bytes(b'{}\r\n')
        self.assertTrue(any('reference.json does not match provenance' in error
                            for error in self.inspect()[0]))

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
