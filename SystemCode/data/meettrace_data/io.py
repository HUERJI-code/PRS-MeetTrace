"""Bounded official downloads and immutable, collision-safe local publication."""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import stat
import tempfile
import time
import urllib.error
import urllib.request
import zipfile


class DataError(ValueError):
    """Invalid or incomplete data. CLI reports failure without skipping labels."""


def secure_path(path):
    """Reject existing symlink and Windows junction/reparse components."""
    path = Path(path).absolute()
    for component in [*reversed(path.parents), path]:
        if component.exists() or component.is_symlink():
            status = component.lstat()
            if component.is_symlink() or getattr(status, 'st_file_attributes', 0) & 0x400:
                raise DataError('data path contains an unsafe link')
    return path.resolve()


def make_parent(path):
    path = secure_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    return secure_path(path)


def digest(path):
    h = hashlib.sha256()
    with secure_path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(block)
    return h.hexdigest()


def publish(temp, destination):
    """Hard-link is atomic and refuses to replace another writer's artifact."""
    destination = secure_path(destination)
    secure_path(temp)
    if destination.is_symlink():
        raise DataError('symlink destination')
    try:
        os.link(temp, destination)
    except OSError:
        # Windows can report ERROR_ACCESS_DENIED for an existing hard-link
        # destination. Never remove/replace it; equality is the sole reuse case.
        secure_path(destination)
        if not destination.exists():
            raise
        if not destination.is_file() or digest(temp) != digest(destination):
            raise DataError(f'immutable artifact collision: {destination.name}') from None


def write_json(destination, value):
    destination = make_parent(destination)
    fd, name = tempfile.mkstemp(prefix='.ami-', dir=destination.parent)
    temp = Path(name)
    try:
        with os.fdopen(fd, 'w', encoding='utf8', newline='\n') as f:
            json.dump(value, f, ensure_ascii=False, indent=2, allow_nan=False)
            f.write('\n')
            f.flush()
            os.fsync(f.fileno())
        publish(temp, destination)
    finally:
        temp.unlink(missing_ok=True)


class OfficialRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def check_url(url):
    from urllib.parse import urlsplit
    parsed = urlsplit(url)
    if (parsed.scheme != 'https' or parsed.netloc != 'groups.inf.ed.ac.uk'
            or not parsed.path.startswith('/ami/') or parsed.query or parsed.fragment):
        raise DataError('only fixed official HTTPS AMI sources are allowed')


def download(source, destination, stop, *, opener=None, attempts=3, timeout=30, deadline=900):
    """Restart interrupted transfers; only complete hash-checked objects are reused.

    Network bytes are bounded even when Content-Length is missing. Hashes are
    locally observed unless the manifest explicitly calls them upstream hashes.
    """
    check_url(source['url'])
    destination = make_parent(destination)
    if destination.is_symlink():
        raise DataError('symlink cache')
    expected = source.get('sha256')
    expected_bytes = source.get('bytes')
    limit = source['max_bytes']
    if destination.exists():
        size = destination.stat().st_size
        sha = digest(destination)
        if not expected or sha != expected or (expected_bytes is not None and size != expected_bytes):
            raise DataError(f'unverified or changed cache: {destination.name}')
        if not 0 < size <= limit:
            raise DataError('cache exceeds bound')
        return {'bytes': size, 'sha256': sha, 'url': source['url']}
    open_url = opener or urllib.request.build_opener(OfficialRedirect()).open
    for attempt in range(attempts):
        fd, name = tempfile.mkstemp(prefix='.ami-download-', dir=destination.parent)
        temp = Path(name)
        try:
            with os.fdopen(fd, 'wb') as f:
                if stop.is_set():
                    raise InterruptedError('download cancelled')
                started = time.monotonic()
                response = open_url(source['url'], timeout=timeout)
                with response:
                    _receive(response, f, source, stop, started, deadline, limit)
            size, sha = temp.stat().st_size, digest(temp)
            publish(temp, destination)
            return {'bytes': size, 'sha256': sha, 'url': source['url']}
        except (urllib.error.URLError, TimeoutError, ConnectionError, OSError) as exc:
            if isinstance(exc, InterruptedError) or attempt + 1 == attempts:
                raise
            if stop.wait(min(2 ** attempt, 4)):
                raise InterruptedError('download cancelled') from None
        finally:
            # Only this invocation's unique temporary path is removed.
            temp.unlink(missing_ok=True)
    raise DataError('transfer failed')


def _receive(response, f, source, stop, started, deadline, limit):
    length = response.headers.get('Content-Length')
    length = int(length) if length is not None else None
    if length is not None and not 0 < length <= limit:
        raise DataError('source Content-Length exceeds bound')
    size = 0
    h = hashlib.sha256()
    while True:
        if stop.is_set():
            raise InterruptedError('download cancelled')
        if time.monotonic() - started > deadline:
            raise TimeoutError('transfer deadline')
        block = response.read(1024 * 1024)
        if not block:
            break
        size += len(block)
        if size > limit:
            raise DataError('source byte limit exceeded')
        h.update(block)
        f.write(block)
    if not size or (length is not None and size != length):
        raise DataError('empty or truncated transfer')
    if source.get('bytes') is not None and size != source['bytes']:
        raise DataError('source byte size changed')
    sha = h.hexdigest()
    if source.get('sha256') and sha != source['sha256']:
        raise DataError('source checksum mismatch')
    f.flush()
    os.fsync(f.fileno())

def archive_entries(z):
    names = set()
    folded = set()
    total = 0
    entries = {}
    if len(z.infolist()) > 10000:
        raise DataError('archive entry bound')
    for info in z.infolist():
        if info.orig_filename != info.filename or '\\' in info.orig_filename or '\x00' in info.orig_filename:
            raise DataError('noncanonical archive path')
        path = PurePosixPath(info.filename)
        parts = path.parts
        if (not parts or path.is_absolute() or '\\' in info.filename
                    or any(p in ('', '.', '..') or ':' in p or p.endswith((' ', '.'))
                       or p.split('.')[0].upper() in {'CON', 'PRN', 'AUX', 'NUL',
                           *('COM' + str(i) for i in range(1, 10)), *('LPT' + str(i) for i in range(1, 10))}
                       for p in info.filename.rstrip('/').split('/'))
                or info.filename.startswith('/') or '\x00' in info.filename):
            raise DataError('unsafe archive path')
        normalized = path.as_posix().rstrip('/')
        if normalized in names or normalized.casefold() in folded:
            raise DataError('duplicate archive path')
        names.add(normalized)
        folded.add(normalized.casefold())
        mode = info.external_attr >> 16
        if stat.S_ISLNK(mode) or (stat.S_IFMT(mode) not in (0, stat.S_IFREG, stat.S_IFDIR)):
            raise DataError('archive special file')
        if info.flag_bits & 1:
            raise DataError('encrypted archive')
        total += info.file_size
        if (info.file_size > 8 * 1024 * 1024 or total > 512 * 1024 * 1024
                or (info.file_size > 1024 * 1024 and info.file_size > 300 * max(info.compress_size, 1))):
            raise DataError('archive expansion bound')
        entries[normalized] = info
    return entries


def extract_selected(archive, destination, wanted):
    """Validate all ZIP names/metadata first, then extract only required entries."""
    destination = secure_path(destination)
    wanted = set(wanted)
    with zipfile.ZipFile(secure_path(archive)) as z:
        entries = archive_entries(z)
        if wanted - entries.keys():
            raise DataError('missing annotation entries: ' + ', '.join(sorted(wanted - entries.keys())))
        results = {}
        for name in sorted(wanted):
            info = entries[name]
            if info.is_dir():
                raise DataError('expected file is directory')
            target = destination.joinpath(*PurePosixPath(name).parts)
            target = make_parent(target)
            if any(p.is_symlink() for p in (target, *target.parents)):
                raise DataError('symlink extraction destination')
            fd, tmpname = tempfile.mkstemp(prefix='.ami-extract-', dir=target.parent)
            temp = Path(tmpname)
            try:
                size = 0
                with os.fdopen(fd, 'wb') as f, z.open(info) as stream:
                    while block := stream.read(65536):
                        size += len(block)
                        if size > info.file_size or size > 8 * 1024 * 1024:
                            raise DataError('archive member size mismatch')
                        f.write(block)
                if size != info.file_size:
                    raise DataError('archive member truncated')
                publish(temp, target)
                results[name] = {'bytes': size, 'sha256': digest(target)}
            finally:
                temp.unlink(missing_ok=True)
        return results


def verify_extracted(archive, destination, wanted):
    destination = secure_path(destination)
    results = {}
    with zipfile.ZipFile(secure_path(archive)) as z:
        entries = archive_entries(z)
        for name in wanted:
            if name not in entries or entries[name].is_dir():
                raise DataError('missing required archive member')
            info = entries[name]
            h, size = hashlib.sha256(), 0
            with z.open(info) as stream:
                while block := stream.read(65536):
                    size += len(block)
                    if size > info.file_size or size > 8 * 1024 * 1024:
                        raise DataError('archive member size mismatch')
                    h.update(block)
            target = secure_path(destination / name)
            if size != info.file_size or target.stat().st_size != size or digest(target) != h.hexdigest():
                raise DataError('extracted annotation changed')
            results[name] = {'bytes': size, 'sha256': h.hexdigest()}
    return results
