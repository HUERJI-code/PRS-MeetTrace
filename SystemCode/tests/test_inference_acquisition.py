"""Pinned model installation uses tiny offline assets, never network/weights."""
import hashlib
import io
import json
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest

from meettrace_data.io import DataError
from meettrace_inference import acquisition as hub
from meettrace_inference.lifecycle import Busy
from meettrace_backend.pipeline.contracts import Cancelled
from test_inference_candidate import context


@pytest.fixture
def release(tmp_path, monkeypatch):
    data = {'asr/config.json': b'{"selected":true}', 'alignment/model.safetensors': b'fake-weight'}
    data['bundle.json'] = b'{"manifest":"fixture"}'
    metadata = {name: {'bytes': len(value), 'sha256': hashlib.sha256(value).hexdigest()}
                for name, value in data.items()}
    pin = {'schema': 'meettrace-inference-hub-v1', 'repo_id': 'owner/model', 'revision': 'a' * 40,
           'manifest_sha256': metadata['bundle.json']['sha256'], 'manifest_bytes': len(data['bundle.json'])}
    path = tmp_path / 'release.json'
    path.write_text(json.dumps(pin), encoding='utf8')
    monkeypatch.setattr(hub, 'RELEASE', path)
    monkeypatch.setattr(hub, 'selection', lambda: {'files': {k: v for k, v in metadata.items() if k != 'bundle.json'}})
    validations = []
    def validate(root, ctx):
        ctx.check()
        if {p.relative_to(root).as_posix() for p in root.rglob('*') if p.is_file()} != set(data):
            raise DataError('fixture inventory differs')
        for name, value in data.items():
            if (root / name).read_bytes() != value:
                raise DataError('fixture corruption')
        validations.append(root)
    monkeypatch.setattr(hub, 'validate', validate)
    calls = []
    def transport(repo, revision, name):
        calls.append((repo, revision, name))
        return io.BytesIO(data[name])
    return tmp_path / 'bundle', data, transport, calls, validations


def test_absent_bundle_is_complete_and_revision_is_fixed(release):
    root, data, transport, calls, validations = release
    assert hub.ensure_bundle(root, context(), _transport=transport) == root
    assert len(validations) == 1
    assert all(repo == 'owner/model' and revision == 'a' * 40 for repo, revision, _ in calls)
    assert calls[-1][-1] == 'bundle.json'
    assert root.is_dir()
    assert not list(root.parent.glob('*.download.lock'))
    assert not list(root.parent.glob('.*.download-*'))


def test_local_hit_does_not_even_read_release_or_use_network(release, monkeypatch):
    root, _, transport, calls, _ = release
    hub.ensure_bundle(root, context(), _transport=transport)
    count = len(calls)
    monkeypatch.setattr(hub, 'release', lambda: pytest.fail('local hit read release'))
    hub.ensure_bundle(root, context(), _transport=lambda *_: pytest.fail('local hit network'))
    assert len(calls) == count


def test_existing_corrupt_or_partial_bundle_is_preserved(release):
    root, _, _, _, _ = release
    root.mkdir()
    (root / 'partial').write_bytes(b'preserve')
    with pytest.raises(DataError):
        hub.ensure_bundle(root, context(), _transport=lambda *_: pytest.fail('repair network'))
    assert (root / 'partial').read_bytes() == b'preserve'


@pytest.mark.parametrize('value', [b'bad', b'', b'x' * len(b'{"selected":true}'), b'x' * 100])
def test_bad_hash_truncated_and_oversized_download_never_publish(release, value):
    root, _, _, _, _ = release
    with pytest.raises(DataError):
        hub.ensure_bundle(root, context(), _transport=lambda *_: io.BytesIO(value))
    assert not root.exists()
    assert not list(root.parent.glob('*.download.lock'))
    assert not list(root.parent.glob('.*.download-*'))


def test_download_interruption_cleans_partial_without_success(release):
    root, _, _, _, _ = release
    class Interrupted(io.BytesIO):
        def read(self, *args):
            raise OSError('offline interruption')
    with pytest.raises(OSError):
        hub.ensure_bundle(root, context(), _transport=lambda *_: Interrupted())
    assert not root.exists()
    assert not list(root.parent.glob('.*.download-*'))


def test_cancellation_during_download_has_no_published_bundle(release):
    root, data, _, _, _ = release
    ctx = context()
    def cancelling(repo, revision, name):
        ctx.stop.set()
        return io.BytesIO(data[name])
    with pytest.raises(Cancelled):
        hub.ensure_bundle(root, ctx, _transport=cancelling)
    assert not root.exists()
    assert not list(root.parent.glob('*.download.lock'))
    assert not list(root.parent.glob('.*.download-*'))


def test_assembly_default_constructor_uses_acquisition(release, monkeypatch):
    from meettrace_inference import service
    root, _, transport, calls, _ = release
    monkeypatch.setattr(service, 'default_bundle', lambda: root)
    monkeypatch.setattr(service, 'ensure_bundle', lambda path, ctx: hub.ensure_bundle(path, ctx, _transport=transport))
    monkeypatch.setattr(service, 'metadata', lambda *args: {'alignment_version': 'fixture-alignment'})
    assembly = service.Assembly(context=context())
    assert assembly.bundle == root and calls


def test_http_preparation_forwards_path_and_cancellation(release, monkeypatch):
    from types import SimpleNamespace
    from meettrace_backend.processing.runner import prepare_model_bundle
    root, _, _, _, _ = release
    stop = threading.Event()
    seen = []
    def ensure(path, ctx):
        seen.append((path, ctx.stop))
        ctx.check()
        return path
    monkeypatch.setattr(hub, 'ensure_bundle', ensure)
    assert prepare_model_bundle(SimpleNamespace(bundle_path=root), stop) == root
    assert seen == [(root, stop)]
    stop.set()
    with pytest.raises(Cancelled):
        prepare_model_bundle(SimpleNamespace(bundle_path=root), stop)


@pytest.mark.parametrize('name', ['../outside', '/absolute', 'asr\\escape', 'asr/C:bad'])
def test_unsafe_asset_names_rejected_before_network(release, monkeypatch, name):
    root, _, _, _, _ = release
    monkeypatch.setattr(hub, 'selection', lambda: {'files': {name: {'bytes': 1, 'sha256': 'a' * 64}}})
    with pytest.raises(DataError):
        hub.ensure_bundle(root, context(), _transport=lambda *_: pytest.fail('unsafe path network'))
    assert not root.exists()


def test_mutable_revision_rejected_before_network(release):
    root, _, _, _, _ = release
    value = json.loads(hub.RELEASE.read_text(encoding='utf8'))
    value['revision'] = 'main'
    hub.RELEASE.write_text(json.dumps(value), encoding='utf8')
    with pytest.raises(DataError):
        hub.ensure_bundle(root, context(), _transport=lambda *_: pytest.fail('mutable revision network'))


def test_concurrent_initializer_busy_then_local_reuse(release):
    root, _, transport, _, _ = release
    entered, finish = threading.Event(), threading.Event()
    def waiting(*args):
        entered.set()
        assert finish.wait(5)
        return transport(*args)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(hub.ensure_bundle, root, context(), _transport=waiting)
        try:
            assert entered.wait(5)
            with pytest.raises(Busy):
                hub.ensure_bundle(root, context(), _transport=lambda *_: pytest.fail('concurrent network'))
        finally:
            finish.set()
        assert future.result() == root
    hub.ensure_bundle(root, context(), _transport=lambda *_: pytest.fail('post-download network'))


@pytest.mark.parametrize('replaced_lock', [False, True])
def test_cleanup_failure_releases_only_its_owned_lock(release, monkeypatch, replaced_lock):
    root, _, _, _, _ = release
    lock = root.parent / (root.name + '.download.lock')
    def broken_transport(*args):
        if replaced_lock:
            # A different token must survive even if the OS reuses a file ID.
            lock.write_text(json.dumps({'pid': 0, 'token': 'new-owner'}), encoding='utf8')
        raise OSError('interrupted')
    targets = []
    def failed_cleanup(target):
        targets.append(target)
        assert target.parent == root.parent
        assert target.name.startswith('.' + root.name + '.download-')
        raise OSError('cleanup failed')
    monkeypatch.setattr(hub.shutil, 'rmtree', failed_cleanup)
    with pytest.raises(OSError, match='cleanup failed'):
        hub.ensure_bundle(root, context(), _transport=broken_transport)
    assert len(targets) == 1
    assert lock.exists() == replaced_lock
    assert not root.exists()
