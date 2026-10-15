"""Only the single authorized, pinned official safetensors model."""
import os
import shutil
import tempfile
import time
import urllib.request
from meettrace_asr.artifacts import Redirect,check_url,validate_file
from meettrace_data.io import DataError,publish,secure_path
from .config import LOCK,model_path


def validate(root=None):
    root=secure_path(root or model_path())
    for name,spec in LOCK['files'].items():validate_file(root/name,spec)
    for path in root.iterdir():
        secure_path(path)
        if not path.is_file() or (path.name not in LOCK['files'] and not path.name.startswith('.robust-download-')):
            raise DataError('unexpected Robust-Libri artifact')
    return root


def acquire(stop,*,root=None,opener=None):
    root=secure_path(root or model_path());root.mkdir(parents=True,exist_ok=True)
    missing=sum(s['bytes'] for n,s in LOCK['files'].items() if not (root/n).exists())
    if shutil.disk_usage(root).free<missing+64*1024**2:raise DataError('insufficient Robust-Libri storage')
    open_url=opener or urllib.request.build_opener(Redirect()).open
    for name,spec in LOCK['files'].items():
        if stop.is_set():raise InterruptedError('Robust-Libri download cancelled')
        dest=root/name
        if dest.exists():validate_file(dest,spec);continue
        url=f"https://huggingface.co/{LOCK['model_id']}/resolve/{LOCK['revision']}/{name}"
        check_url(url);fd,filename=tempfile.mkstemp(prefix='.robust-download-',dir=root);temp=secure_path(filename)
        try:
            started=time.monotonic()
            with os.fdopen(fd,'wb') as stream,open_url(url,timeout=60) as response:
                length=response.headers.get('Content-Length')
                if length is not None and int(length)!=spec['bytes']:raise DataError('Robust-Libri size header differs')
                size=0
                while True:
                    if stop.is_set():raise InterruptedError('Robust-Libri download cancelled')
                    if time.monotonic()-started>1800:raise TimeoutError('Robust-Libri transfer deadline')
                    block=response.read(1024**2)
                    if not block:break
                    size+=len(block)
                    if size>spec['bytes']:raise DataError('Robust-Libri transfer exceeds lock')
                    stream.write(block)
                stream.flush();os.fsync(stream.fileno())
            validate_file(temp,spec)
            if stop.is_set():raise InterruptedError('Robust-Libri download cancelled')
            publish(temp,dest)
        finally:temp.unlink(missing_ok=True)
    return validate(root)
