"""Pinned HTTPS acquisition; immutable files, restart partials, reuse verified files."""
import os
from pathlib import Path
import shutil
import tempfile
import time
import urllib.request
from urllib.parse import urlsplit
from meettrace_data.io import DataError, digest, make_parent, publish, secure_path
from .config import LOCK, model_path


def check_url(url):
    parsed = urlsplit(url)
    host = parsed.hostname or ''
    if (parsed.scheme != 'https' or parsed.username or parsed.password
            or parsed.port not in (None, 443)
            or not (host == 'huggingface.co' or host.endswith('.huggingface.co')
                    or host.endswith('.hf.co') or host.endswith('.xethub.hf.co'))):
        raise DataError('unexpected model download host')


class Redirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def validate_file(path, spec):
    path = secure_path(path)
    if (not path.is_file() or path.stat().st_size != spec['bytes']
            or digest(path) != spec['sha256']):
        raise DataError('missing or changed model artifact: ' + path.name)


def validate(root=None):
    root = secure_path(root or model_path())
    for name, spec in LOCK['files'].items():
        validate_file(root / name, spec)
    # Never allow alternate executable/pickle weights beside reviewed safetensors.
    allowed = set(LOCK['files'])
    for path in root.iterdir():
        secure_path(path)
        if not path.is_file() or (path.name not in allowed and not path.name.startswith('.asr-download-')):
            raise DataError('unexpected file in immutable model directory')
    return root


def acquire(stop, *, root=None, opener=None):
    root = secure_path(root or model_path())
    root.mkdir(parents=True, exist_ok=True)
    missing = sum(s['bytes'] for n, s in LOCK['files'].items() if not (root/n).exists())
    if shutil.disk_usage(root).free < missing + 64 * 1024**2:
        raise DataError('insufficient model download storage')
    open_url = opener or urllib.request.build_opener(Redirect()).open
    for name, spec in LOCK['files'].items():
        if stop.is_set():
            raise InterruptedError('model acquisition cancelled')
        dest = make_parent(root / name)
        if dest.exists():
            validate_file(dest, spec)
            continue
        url = f"https://huggingface.co/{LOCK['model_id']}/resolve/{LOCK['revision']}/{name}"
        check_url(url)
        fd, tempname = tempfile.mkstemp(prefix='.asr-download-', dir=root)
        temp = Path(tempname)
        try:
            started = time.monotonic()
            with os.fdopen(fd, 'wb') as out, open_url(url, timeout=30) as response:
                length = response.headers.get('Content-Length')
                if length is not None and int(length) != spec['bytes']:
                    raise DataError('model download size header changed')
                size = 0
                while True:
                    if stop.is_set():
                        raise InterruptedError('model acquisition cancelled')
                    if time.monotonic() - started > 1800:
                        raise TimeoutError('model transfer deadline')
                    block = response.read(1024**2)
                    if not block:
                        break
                    size += len(block)
                    if size > spec['bytes']:
                        raise DataError('model download exceeds locked size')
                    out.write(block)
                out.flush()
                os.fsync(out.fileno())
            validate_file(temp, spec)
            if stop.is_set():
                raise InterruptedError('model acquisition cancelled')
            publish(temp, dest)
        finally:
            temp.unlink(missing_ok=True)
    return validate(root)
