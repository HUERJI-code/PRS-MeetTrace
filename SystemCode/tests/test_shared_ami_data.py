"""Original tiny synthetic fixtures; no corpus bytes, external network or models."""
from concurrent.futures import ThreadPoolExecutor
import copy
import hashlib
import io
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import threading
import urllib.error
import wave
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

import pytest
from meettrace_data.annotations import read_resources, read_words, read_segments, resolve_href, union_intervals
from meettrace_data.index import SharedDataset
from meettrace_data.io import DataError, digest, download, extract_selected, secure_path, write_json
from meettrace_data.manifest import MANIFEST, REPOSITORY, check_participants, crop_identity, load_manifest, validate_manifest
from meettrace_data.pipeline import annotation_entries, dataset_path, prepare, read_json, wav_metadata

N = 'http://nite.sourceforge.net/'
URL = 'https://groups.inf.ed.ac.uk/ami/synthetic-test-source'


def root_xml(ident, content):
    return f'<nite:root xmlns:nite="{N}" nite:id="{ident}">{content}</nite:root>'


def word_xml(stem, *, text='original synthetic phrase', a='.10', b='.25', event=False):
    kind = 'vocalsound' if event else 'w'
    return root_xml(stem + '.words', f'<{kind} nite:id="{stem}.words0" starttime="{a}" endtime="{b}">{text}</{kind}>'
                    f'<w nite:id="{stem}.words1" starttime=".25" endtime=".25" punc="true">.</w>')


def segment_xml(stem, *, a='.05', b='.30', href=None):
    mid = stem.rsplit('.', 1)[0]
    href = href or f'{stem}.words.xml#id({stem}.words0)..id({stem}.words1)'
    return root_xml(stem + '.segs', f'<segment nite:id="{mid}.sync.1" channel="0" transcriber_start="{a}" transcriber_end="{b}"><nite:child href="{href}"/></segment>')


@pytest.fixture
def layers(tmp_path):
    w = tmp_path / 'ES2002a.A.words.xml'
    s = tmp_path / 'ES2002a.A.segments.xml'
    w.write_text(word_xml('ES2002a.A'), encoding='utf8')
    s.write_text(segment_xml('ES2002a.A'), encoding='utf8')
    return w, s


def synthetic_dataset(root):
    """16 full meetings, 4 physical participants/series, original generated WAV."""
    m = copy.deepcopy(load_manifest())
    for entry in m['meetings']:
        entry.pop('source_bytes', None)
        entry.pop('source_sha256', None)
    entries = {'00README_MANUAL.txt': 'Original synthetic fixture, not AMI data.',
               'LICENCE.txt': 'Original synthetic fixture licence marker; no copied corpus text.'}
    meetings = []
    for entry in m['meetings']:
        mid, series, split = entry['meeting_id'], entry['series_id'], entry['split']
        speakers = ''.join(f'<speaker nite:id="{mid}_{agent}" nxt_agent="{agent}" global_name="{series}_physical_{agent}" channel="{i}"/>' for i, agent in enumerate('ABCD'))
        seen = 'seen_type="training"' if split == 'train' else 'seen_type="development"' if split == 'dev' else ''
        visibility = 'unseen' if split == 'test' else 'seen'
        meetings.append(f'<meeting nite:id="resource_{mid}" observation="{mid}" type="scenario" duration=".5" visibility="{visibility}" {seen}>{speakers}</meeting>')
        for agent in 'ABCD':
            stem = mid + '.' + agent
            entries[f'words/{stem}.words.xml'] = word_xml(stem)
            entries[f'segments/{stem}.segments.xml'] = segment_xml(stem).replace('channel="0"', f'channel="{"ABCD".index(agent)}"')
        raw = root / 'raw/audio' / (mid + '.Array1-01.wav')
        raw.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(raw), 'wb') as audio:
            audio.setnchannels(1)
            audio.setsampwidth(2)
            audio.setframerate(16000)
            audio.writeframes(b'\x00\x00' * 1599 + b'\x00\x40' + b'\x00\x00' * 6400)
        observation = {'url': entry['audio_url'], 'bytes': raw.stat().st_size, 'sha256': digest(raw)}
        entry.update(source_bytes=observation['bytes'], source_sha256=observation['sha256'])
        write_json(root / 'raw' / (mid + '.source.json'), observation)
    entries['corpusResources/meetings.xml'] = root_xml('meet.00', ''.join(meetings))
    archive = root / 'raw/ami_public_manual_1.6.2.zip'
    with ZipFile(archive, 'w', compression=ZIP_DEFLATED) as z:
        for name, value in entries.items():
            z.writestr(name, value)
    m['annotations'].update(bytes=archive.stat().st_size, sha256=digest(archive))
    return m


def test_complete_offline_pipeline_resume_references_and_audio_only(tmp_path):
    m = synthetic_dataset(tmp_path)
    report = prepare(m, tmp_path)
    assert report['meeting_count'] == 16
    assert report['total_duration_sec'] == 8
    assert report['split_participant_counts'] == {'train': 8, 'dev': 4, 'test': 4}
    assert report['cross_split_participant_overlap'] == 0
    assert report['extracted_entry_count'] == 131
    assert prepare(m, tmp_path) == report
    assert prepare(m, tmp_path, validate_only=True) == report
    dataset = SharedDataset(tmp_path, m)
    reference = dataset.reference('ES2002a')
    assert len(reference['speakers']) == 4
    assert reference['speakers'][0]['words'][0]['text'] == 'original synthetic phrase'
    assert reference['vad_reference_union'] == [{'start_sec': .05, 'end_sec': .30}]
    assert sum(len(s['speaker_reference_intervals']) for s in reference['speakers']) == 4
    assert dataset.crop('ES2002a', .1, .2)['split'] == 'train'
    inputs = dataset.inference_inputs('test')
    assert len(inputs) == 4
    assert not any('speaker' in k or 'reference' in k or 'vad' in k for e in inputs for k in e)
    with wave.open(str(inputs[0]['audio_path']), 'rb') as audio:
        audio.setpos(1599)
        assert audio.readframes(1) == b'\x00\x40'
    index_path = tmp_path / 'prepared/ami-selected-v1/inference.audio-only.json'
    original_index = read_json(index_path)
    changed = copy.deepcopy(original_index)
    changed['meetings'][0]['audio_path'] = changed['meetings'][1]['audio_path']
    index_path.write_text(json.dumps(changed), encoding='utf8')
    with pytest.raises(DataError, match='standard artifact'): SharedDataset(tmp_path, m)
    changed = copy.deepcopy(original_index)
    changed['meetings'][0]['duration_sec'] = .4
    index_path.write_text(json.dumps(changed), encoding='utf8')
    with pytest.raises(DataError, match='duration'): SharedDataset(tmp_path, m).inference_inputs('train')
    index_path.write_text(json.dumps(original_index), encoding='utf8')
    wrong_manifest = copy.deepcopy(m)
    wrong_manifest['annotations']['sha256'] = '0' * 64
    with pytest.raises(DataError, match='manifest identity'): SharedDataset(tmp_path, wrong_manifest)
    wrong_manifest['series']['train'].pop()
    with pytest.raises(DataError): SharedDataset(tmp_path, wrong_manifest)
    # Same-duration metadata tampering must not be accepted as a valid cache.
    record = tmp_path / 'prepared/ami-selected-v1/ES2002a.audio.json'
    value = read_json(record)
    value['decoder']['pts_origin_sec'] = 1
    record.write_text(json.dumps(value), encoding='utf8')
    with pytest.raises(DataError, match='prepared audio changed'):
        prepare(m, tmp_path, validate_only=True)


def test_true_cli_from_foreign_cwd_offline(tmp_path):
    # The repository-relative data root keeps generated fixtures ignored in CI.
    relative = 'Dataset/offline-cli-' + os.urandom(6).hex()
    root = REPOSITORY / relative
    root.mkdir(parents=True)
    m = synthetic_dataset(root)
    fixture_manifest = tmp_path / 'synthetic.manifest.json'
    fixture_manifest.write_text(json.dumps(m), encoding='utf8')
    env = dict(os.environ)
    # No network operation is invoked by either offline command.
    args = [sys.executable, str(REPOSITORY / 'SystemCode/data/run.py')]
    try:
        for command in ('plan', 'prepare', 'validate'):
            result = subprocess.run(args + [command, '--dataset-root', relative, '--manifest', str(fixture_manifest)],
                                    cwd=tmp_path, env=env, capture_output=True, text=True, timeout=60)
            assert result.returncode == 0, result.stderr
            assert '16' in result.stdout
    finally:
        # Exact random test-created directory only, verified before cleanup.
        import shutil
        assert root.resolve().is_relative_to((REPOSITORY / 'Dataset').resolve())
        shutil.rmtree(root)


@pytest.mark.parametrize('mutation', ['missing', 'duplicate', 'split', 'series', 'channel', 'version_bool', 'cap', 'partial_hash'])
def test_manifest_series_policy_fails(mutation):
    m = copy.deepcopy(load_manifest())
    if mutation == 'missing': m['meetings'].pop()
    if mutation == 'duplicate': m['meetings'].append(m['meetings'][0])
    if mutation == 'split': m['meetings'][0]['split'] = 'test'
    if mutation == 'series': m['series']['train'] = ['ES2002']
    if mutation == 'channel': m['channel'] = 'Headset-0'
    if mutation == 'version_bool': m['manifest_version'] = True
    if mutation == 'cap': m['annotations']['max_bytes'] *= 2
    if mutation == 'partial_hash': m['meetings'][0]['source_bytes'] = 1; m['meetings'][0].pop('source_sha256', None)
    with pytest.raises(DataError): validate_manifest(m)


@pytest.mark.parametrize('mutation', ['split', 'physical_leakage', 'agents_missing', 'series_participant_changed'])
def test_physical_identity_leakage_fails(tmp_path, mutation):
    m = synthetic_dataset(tmp_path)
    extract_selected(tmp_path / 'raw/ami_public_manual_1.6.2.zip', tmp_path / 'raw/annotations', annotation_entries(m))
    resources = read_resources(tmp_path / 'raw/annotations/corpusResources/meetings.xml')
    if mutation == 'split': resources['ES2002a']['split'] = 'test'
    if mutation == 'physical_leakage':
        for c in 'abcd': resources['ES2011' + c]['participants']['A'] = resources['ES2002a']['participants']['A']
    if mutation == 'agents_missing': resources['ES2002a']['participants'].pop('D')
    if mutation == 'series_participant_changed': resources['ES2002d']['participants']['A'] = 'unexpected_new_physical'
    with pytest.raises(DataError): check_participants(m, resources)


def test_agent_swap_preserves_physical_participant_identity(tmp_path):
    m = synthetic_dataset(tmp_path)
    extract_selected(tmp_path / 'raw/ami_public_manual_1.6.2.zip', tmp_path / 'annotations', annotation_entries(m))
    resources = read_resources(tmp_path / 'annotations/corpusResources/meetings.xml')
    participants = resources['ES2002d']['participants']
    participants['C'], participants['D'] = participants['D'], participants['C']
    assert check_participants(m, resources)['cross_split_participant_overlap'] == 0
    assert participants['C'] != resources['ES2002a']['participants']['C']


@pytest.mark.parametrize('a,b', [('NaN', '.2'), ('inf', '.2'), ('.3', '.2'), ('-.1', '.2'), ('.1', '1.1'), ('.2', '.2')])
def test_lexical_invalid_times_fail(layers, a, b):
    w, _ = layers
    w.write_text(word_xml('ES2002a.A', a=a, b=b), encoding='utf8')
    with pytest.raises(DataError): read_words(w, 1)


@pytest.mark.parametrize('kind', ['vocalsound', 'nonword', 'gap', 'disfmarker', 'transformerror'])
def test_invalid_nonlexical_source_is_preserved_excluded(layers, kind):
    w, s = layers
    w.write_text(word_xml('ES2002a.A', event=True, a='.3', b='.2').replace('vocalsound', kind), encoding='utf8')
    words = read_words(w, 1)
    assert words[0]['source_raw_time'] == {'starttime': '.3', 'endtime': '.2'}
    assert words[0]['time'] is None and words[0]['time_validity'] == 'invalid_excluded'
    s.write_text(segment_xml('ES2002a.A', a='.3', b='.2'), encoding='utf8')
    segment = read_segments(s, words, 1, '0')[0]
    assert segment['start_sec'] is None and segment['time_validity'] == 'invalid_excluded'
    assert not segment['contains_lexical_speech']


def test_lexical_segment_bad_time_missing_word_time_and_optional_nonword(layers):
    w, s = layers
    words = read_words(w, 1)
    s.write_text(segment_xml('ES2002a.A', a='.3', b='.2'), encoding='utf8')
    with pytest.raises(DataError): read_segments(s, words, 1, '0')
    w.write_text(word_xml('ES2002a.A').replace(' starttime=".10"', ''), encoding='utf8')
    with pytest.raises(DataError): read_words(w, 1)
    w.write_text(root_xml('ES2002a.A.words', '<nonword nite:id="ES2002a.A.words0">unknown</nonword>'), encoding='utf8')
    value = read_words(w, 1)[0]
    assert value['time'] is None and value['time_validity'] == 'not_supplied'


@pytest.mark.parametrize('mutation', ['duplicate', 'missing', 'root_wrong', 'prefix_wrong', 'entity', 'unknown_tag'])
def test_xml_identity_and_entities_fail(layers, mutation):
    w, _ = layers
    value = w.read_text()
    if mutation == 'duplicate': value = value.replace('words1', 'words0')
    if mutation == 'missing': value = value.replace(' nite:id="ES2002a.A.words0"', '')
    if mutation == 'root_wrong': value = value.replace('nite:id="ES2002a.A.words"', 'nite:id="ES2002a.B.words"')
    if mutation == 'prefix_wrong': value = value.replace('ES2002a.A.words0', 'ES2002a.B.words0')
    if mutation == 'entity': value = '<!DOCTYPE x [<!ENTITY x "expanded">]>' + value
    if mutation == 'unknown_tag': value = value.replace('<w ', '<unsupported ').replace('</w>', '</unsupported>')
    w.write_text(value, encoding='utf8')
    with pytest.raises(DataError): read_words(w, 1)


@pytest.mark.parametrize('href', ['../x.xml#id(a)', 'wrong.xml#id(ES2002a.A.words0)',
                               'ES2002a.A.words.xml#id(missing)', 'ES2002a.A.words.xml#id(ES2002a.A.words1)..id(ES2002a.A.words0)',
                               'ES2002a.A.words.xml#xpointer(a)', 'https://example.com/x.xml#id(a)'])
def test_bad_href_fails(layers, href):
    w, _ = layers
    with pytest.raises(DataError): resolve_href(href, w.name, read_words(w, 1))


def test_single_and_range_href_coverage_and_overlap(layers):
    w, s = layers
    words = read_words(w, 1)
    assert len(resolve_href(w.name + '#id(ES2002a.A.words0)', w.name, words)) == 1
    assert len(read_segments(s, words, 1, '0')[0]['word_ids']) == 2
    s.write_text(segment_xml('ES2002a.A', href=w.name + '#id(ES2002a.A.words0)'), encoding='utf8')
    with pytest.raises(DataError, match='unlinked'): read_segments(s, words, 1, '0')
    assert union_intervals([{'start_sec': 1, 'end_sec': 3}, {'start_sec': 2, 'end_sec': 4},
                            {'start_sec': 6, 'end_sec': 7}]) == [{'start_sec': 1, 'end_sec': 4}, {'start_sec': 6, 'end_sec': 7}]


class Response(io.BytesIO):
    def __init__(self, data=b'original', length='8'):
        super().__init__(data)
        self.headers = {} if length is None else {'Content-Length': length}


def test_download_hash_cache_retry_idempotency(tmp_path):
    source = {'url': URL, 'max_bytes': 10, 'bytes': 8, 'sha256': hashlib.sha256(b'original').hexdigest()}
    attempts = []
    def opener(*a, **k):
        attempts.append(1)
        if len(attempts) == 1: raise urllib.error.URLError('transient')
        return Response()
    path = tmp_path / 'download'
    result = download(source, path, threading.Event(), opener=opener)
    assert result['sha256'] == source['sha256'] and len(attempts) == 2
    assert download(source, path, threading.Event(), opener=lambda *a, **k: pytest.fail('network on cache')) == result
    path.write_bytes(b'changed')
    with pytest.raises(DataError, match='cache'): download(source, path, threading.Event(), opener=opener)
    assert not list(tmp_path.glob('.ami-*'))


@pytest.mark.parametrize('case', ['truncated', 'bound', 'no_length_bound', 'checksum', 'empty', 'length_bound', 'cancel'])
def test_download_failed_transfer_never_published(tmp_path, case):
    source = {'url': URL, 'max_bytes': 8}
    data, length = b'original', '8'
    stop = threading.Event()
    if case == 'truncated': length = '9'; source['max_bytes'] = 10
    if case == 'bound': source['max_bytes'] = 7
    if case == 'no_length_bound': source['max_bytes'] = 7; length = None
    if case == 'checksum': source['sha256'] = '0' * 64
    if case == 'empty': data = b''; length = None
    if case == 'length_bound': length = '100'
    if case == 'cancel': stop.set()
    path = tmp_path / 'download'
    with pytest.raises((DataError, InterruptedError)):
        download(source, path, stop, opener=lambda *a, **k: Response(data, length))
    assert not path.exists() and not list(tmp_path.glob('.ami-*'))


def test_atomic_json_concurrent_idempotent_and_collision(tmp_path):
    target = tmp_path / 'value.json'
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda _: write_json(target, {'same': 1}), range(2)))
    with pytest.raises(DataError, match='collision'): write_json(target, {'different': 2})
    assert read_json(target) == {'same': 1}
    assert not list(tmp_path.glob('.ami-*'))


@pytest.mark.parametrize('unsafe', ['../escape', '/absolute', 'C:/escape', 'a\\escape', 'CON.txt', 'a/./x', 'a//x'])
def test_zip_unsafe_paths_fail_before_any_extract(tmp_path, unsafe):
    path = tmp_path / 'archive.zip'
    with ZipFile(path, 'w') as z:
        z.writestr('safe.xml', 'safe')
        z.writestr(unsafe.replace('\\', '/'), 'unsafe')
    if '\\' in unsafe:
        # ZipInfo normalizes the host separator when writing on Windows;
        # mutate equal-length headers to exercise an actual hostile ZIP path.
        path.write_bytes(path.read_bytes().replace(unsafe.replace('\\', '/').encode(), unsafe.encode()))
    with pytest.raises(DataError): extract_selected(path, tmp_path / 'out', ['safe.xml'])
    assert not (tmp_path / 'out/safe.xml').exists()


@pytest.mark.parametrize('case', ['duplicate', 'case_duplicate', 'symlink', 'bomb', 'missing', 'corrupt'])
def test_zip_duplicate_special_expansion_missing_corrupt_fail(tmp_path, case):
    path = tmp_path / 'archive.zip'
    with ZipFile(path, 'w', compression=ZIP_DEFLATED) as z:
        z.writestr('safe.xml', 'safe')
        if case in ('duplicate', 'case_duplicate'): z.writestr('safe.xml' if case == 'duplicate' else 'SAFE.XML', 'different')
        if case == 'symlink':
            info = ZipInfo('link'); info.external_attr = (stat.S_IFLNK | 0o777) << 16
            z.writestr(info, '../outside')
        if case == 'bomb': z.writestr('bomb', b'0' * (2 * 1024 * 1024))
    if case == 'corrupt': path.write_bytes(path.read_bytes()[:30])
    wanted = ['missing.xml'] if case == 'missing' else ['safe.xml']
    with pytest.raises((DataError, __import__('zipfile').BadZipFile)):
        extract_selected(path, tmp_path / 'out', wanted)


def test_path_symlink_and_dataset_scope(tmp_path):
    outside = tmp_path / 'outside'; outside.mkdir()
    link = tmp_path / 'link'
    try: link.symlink_to(outside, target_is_directory=True)
    except OSError: pytest.skip('symlinks unavailable on this host')
    with pytest.raises(DataError): write_json(link / 'escape.json', {})
    with pytest.raises(DataError): secure_path(link)
    assert not (outside / 'escape.json').exists()
    for value in ('../outside', '/absolute', 'SystemCode', 'Dataset/../outside'):
        with pytest.raises(DataError): dataset_path(value)


def test_crops_inherit_split_and_reject_bad_times():
    m = load_manifest()
    assert crop_identity(m, 'ES2011d', 1, 2, 3)['split'] == 'dev'
    for a, b in ((2, 1), (-1, 1), (0, 4), (float('nan'), 1)):
        with pytest.raises(DataError): crop_identity(m, 'ES2002a', a, b, 3)
    with pytest.raises(DataError): crop_identity(m, 'ES2003a', 0, 1, 3)


def test_wave_truncation_is_not_hidden_by_header(tmp_path):
    m = synthetic_dataset(tmp_path)
    path = tmp_path / 'raw/audio/ES2002a.Array1-01.wav'
    path.write_bytes(path.read_bytes()[:-2])
    with pytest.raises(DataError, match='truncated'): wav_metadata(path)


@pytest.mark.skipif(os.name != 'nt', reason='Windows reparse/junction behavior')
def test_windows_junction_parent_rejected(tmp_path):
    import _winapi
    outside = tmp_path / 'outside'; outside.mkdir()
    link = tmp_path / 'junction'
    _winapi.CreateJunction(str(outside), str(link))
    try:
        with pytest.raises(DataError): write_json(link / 'escaped.json', {'value': 1})
        assert not (outside / 'escaped.json').exists()
    finally:
        link.rmdir()
