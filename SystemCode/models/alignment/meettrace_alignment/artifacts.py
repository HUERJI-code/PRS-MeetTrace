"""Independent immutable model cache using the reviewed ASR HTTPS machinery."""
import os
from pathlib import Path
import shutil
import tempfile
import time
import urllib.request
from meettrace_asr.artifacts import Redirect, check_url, validate_file
from meettrace_data.io import DataError, publish, secure_path
from .config import LOCK, model_path


def validate(root=None):
    root = secure_path(root or model_path())
    for name, spec in LOCK['files'].items():
        validate_file(root / name, spec)
    for path in root.iterdir():
        secure_path(path)
        if not path.is_file() or (path.name not in LOCK['files'] and not path.name.startswith('.alignment-download-')):
            raise DataError('unexpected alignment model artifact')
    return root


def acquire(stop, *, root=None, opener=None):
    root = secure_path(root or model_path())
    root.mkdir(parents=True, exist_ok=True)
    missing = sum(s['bytes'] for n, s in LOCK['files'].items() if not (root/n).exists())
    if shutil.disk_usage(root).free < missing + 64 * 1024**2:
        raise DataError('insufficient alignment model storage')
    open_url = opener or urllib.request.build_opener(Redirect()).open
    for name, spec in LOCK['files'].items():
        if stop.is_set():
            raise InterruptedError('alignment acquisition cancelled')
        dest = root / name
        if dest.exists():
            validate_file(dest, spec)
            continue
        url = f"https://huggingface.co/{LOCK['model_id']}/resolve/{LOCK['revision']}/{name}"
        check_url(url)
        fd, tempname = tempfile.mkstemp(prefix='.alignment-download-', dir=root)
        temp = Path(tempname)
        try:
            started = time.monotonic()
            with os.fdopen(fd, 'wb') as out, open_url(url, timeout=30) as response:
                length = response.headers.get('Content-Length')
                if length is not None and int(length) != spec['bytes']:
                    raise DataError('alignment download size changed')
                size = 0
                while True:
                    if stop.is_set():
                        raise InterruptedError('alignment acquisition cancelled')
                    if time.monotonic() - started > 1800:
                        raise TimeoutError('alignment transfer deadline')
                    block = response.read(1024**2)
                    if not block:
                        break
                    size += len(block)
                    if size > spec['bytes']:
                        raise DataError('alignment transfer exceeds size')
                    out.write(block)
                out.flush()
                os.fsync(out.fileno())
            validate_file(temp, spec)
            if stop.is_set():
                raise InterruptedError('alignment acquisition cancelled')
            publish(temp, dest)
        finally:
            temp.unlink(missing_ok=True)
    return validate(root)
