"""Anonymous, pinned Hub acquisition of a complete immutable inference bundle."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import urllib.request
import uuid

from meettrace_data.io import DataError, secure_path
from meettrace_data.manifest import REPOSITORY
from .bundle import relative_name, selection, validate
from .lifecycle import Busy


# Release location is outside execution sources: a Hub commit cannot contain a
# manifest whose execution fingerprint itself includes that same commit ID.
RELEASE = REPOSITORY / 'SystemCode/config/inference-release.json'


def release():
    path = secure_path(RELEASE)
    if not path.is_file() or path.stat().st_size > 4096:
        raise DataError('pinned inference release unavailable')
    value = json.loads(path.read_text(encoding='utf8'))
    if (set(value) != {'schema', 'repo_id', 'revision', 'manifest_sha256', 'manifest_bytes'}
            or value['schema'] != 'meettrace-inference-hub-v1'
            or not isinstance(value['repo_id'], str)
            or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*', value['repo_id'])
            or not isinstance(value['revision'], str) or not re.fullmatch('[0-9a-f]{40}', value['revision'])
            or not isinstance(value['manifest_sha256'], str) or not re.fullmatch('[0-9a-f]{64}', value['manifest_sha256'])
            or type(value['manifest_bytes']) is not int or not 0 < value['manifest_bytes'] <= 16 * 1024**2):
        raise DataError('invalid pinned inference release')
    return value


def _open(repo_id, revision, name):
    # urllib does not discover stored Hub credentials or execute repository code.
    request = urllib.request.Request(
        f'https://huggingface.co/{repo_id}/resolve/{revision}/{name}',
        headers={'User-Agent': 'MeetTrace-model-acquisition/1', 'Accept-Encoding': 'identity'})
    return urllib.request.urlopen(request, timeout=5)


def _copy(response, destination, expected, context):
    size = 0
    digest = hashlib.sha256()
    with destination.open('xb') as output:
        while True:
            context.check()
            block = response.read(1024 * 1024)
            if not block:
                break
            size += len(block)
            if size > expected['bytes']:
                raise DataError('download exceeds selected asset size')
            digest.update(block)
            output.write(block)
        context.check()
        if size != expected['bytes'] or digest.hexdigest() != expected['sha256']:
            raise DataError('download asset size/hash differs')
        output.flush()
        os.fsync(output.fileno())


def ensure_bundle(root, context, *, _transport=None):
    """Use existing bundles without network; acquire only an absent directory.

    Existing partial/corrupt bundles are never repaired or silently replaced.
    A concurrent initializer receives Busy and may retry after the owner finishes.
    Locks left by a killed process require operator inspection, never stealing.
    """
    context.check()
    root = secure_path(root)
    if root.exists():
        validate(root, context)
        return root
    pin = release()
    assets = {relative_name(name): expected for name, expected in selection()['files'].items()}
    assets['bundle.json'] = {'bytes': pin['manifest_bytes'], 'sha256': pin['manifest_sha256']}
    root.parent.mkdir(parents=True, exist_ok=True)
    secure_path(root.parent)
    lock = secure_path(root.parent / (root.name + '.download.lock'))
    try:
        descriptor = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        raise Busy('model bundle initialization already owned') from None
    created = os.fstat(descriptor)
    owned_identity = (created.st_dev, created.st_ino)
    token = uuid.uuid4().hex
    descriptor_owned = True
    temporary = None
    temporary_identity = None
    try:
        stream = os.fdopen(descriptor, 'w', encoding='utf8', newline='\n')
        descriptor_owned = False
        with stream:
            json.dump({'pid': os.getpid(), 'token': token, 'operation': 'inference-bundle-download'}, stream)
            stream.flush()
            os.fsync(stream.fileno())
        context.check()
        if root.exists():
            validate(root, context)
            return root
        temporary = Path(tempfile.mkdtemp(prefix='.' + root.name + '.download-', dir=root.parent))
        status = temporary.stat()
        temporary_identity = (status.st_dev, status.st_ino)
        transport = _transport or _open
        # Publish the success manifest inside the temporary tree only after all
        # assets have passed their independently frozen size and hash checks.
        for name, expected in assets.items():
            context.check()
            destination = secure_path(temporary / name)
            if not destination.is_relative_to(temporary):
                raise DataError('unsafe downloaded asset path')
            destination.parent.mkdir(parents=True, exist_ok=True)
            with transport(pin['repo_id'], pin['revision'], name) as response:
                _copy(response, destination, expected, context)
        validate(temporary, context)
        context.check()
        if root.exists():
            raise DataError('bundle destination appeared during initialization')
        temporary.rename(root)
        temporary = None
        return root
    finally:
        try:
            if temporary is not None:
                target = secure_path(temporary)
                status = target.stat()
                if (target != temporary or target.parent != secure_path(root.parent)
                        or not target.name.startswith('.' + root.name + '.download-')
                        or (status.st_dev, status.st_ino) != temporary_identity):
                    raise DataError('temporary download directory ownership changed')
                shutil.rmtree(target)
        finally:
            if descriptor_owned:
                os.close(descriptor)
            # A cleanup failure must not skip lock release; a substituted lock
            # belongs to its new owner and must never be removed by this call.
            secure_path(lock)
            if lock.is_file():
                try:
                    owner = (json.loads(lock.read_text(encoding='utf8'))
                             if lock.stat().st_size <= 4096 else {})
                except (OSError, ValueError):
                    owner = {}
                status = lock.stat()
                same_file = (status.st_dev, status.st_ino) == owned_identity
                same_token = isinstance(owner, dict) and owner.get('token') == token and owner.get('pid') == os.getpid()
                if same_file and (same_token or not owner):
                    lock.unlink()
