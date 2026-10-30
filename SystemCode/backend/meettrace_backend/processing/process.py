"""Bounded worker process trees and conservative cleanup of owned GPU leases."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from uuid import uuid4

from ..audio.process import WindowsJob
from ..audio.runner import process_stamp
from ..persistence.database import secure_path


def spawn(arguments):
    env = dict(os.environ, OPENBLAS_NUM_THREADS='1', OMP_NUM_THREADS='1', MKL_NUM_THREADS='1')
    env['PYTHONPATH'] = str(Path(__file__).resolve().parents[2])
    flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
    module = 'meettrace_backend.summary.worker' if arguments[0] == '--summary' else 'meettrace_backend.processing.worker'
    process = subprocess.Popen([sys.executable, '-m', module, *arguments],
                               env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE if arguments[0] == '--probe' else subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, creationflags=flags)
    try:
        # Kill-on-close contains the Windows venv launcher and actual Python;
        # model memory needs the runtime's own bound, not the decoder's 512MiB.
        job = WindowsJob(process, None, active_process_limit=8)
    except BaseException:
        process.kill()
        process.wait(timeout=3)
        if process.stdout:
            process.stdout.close()
        raise
    return process, job


def stop_process(process, job):
    # Closing the Windows Job first kills descendants as well as its redirector.
    if job is not None:
        job.close()
    if process.poll() is None:
        process.terminate()
    try:
        process.wait(timeout=3)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=3)
    if process.stdout:
        process.stdout.close()


def _file_identity(stat):
    # Windows volume serials and file IDs are unsigned 64-bit; SQLite INTEGER
    # is signed. Two's complement keeps the stored identity exact and unique.
    return tuple(value - (1 << 64) if value >= 1 << 63 else value for value in (stat.st_dev, stat.st_ino))


def observe_gpu_lease(db, directory, queue_token):
    """Journal an exact lease belonging to our registered actual Python PID."""
    with db.transaction() as c:
        worker = c.execute('SELECT * FROM model_workers WHERE token=?', (queue_token,)).fetchone()
        if worker is None or worker['pid'] is None or worker['stamp'] is None:
            return
        path = secure_path(Path(directory) / 'cuda0.lock')
        if path.exists():
            try:
                stat = path.stat()
                if stat.st_size > 4096:
                    return
                owner = json.loads(path.read_text(encoding='utf8'))
                if (owner.get('schema') != 'meettrace-gpu-lease-v1' or owner.get('pid') != worker['pid']
                        or type(owner.get('created_unix')) not in (float, int)
                        or owner['created_unix'] < worker['started_unix']
                        or type(owner.get('token')) is not str or len(owner['token']) != 32):
                    return
                c.execute('INSERT OR REPLACE INTO model_gpu_leases VALUES(?,?,?,?,?,?)',
                          (queue_token, worker['pid'], worker['stamp'], owner['token'], *_file_identity(stat)))
            except (OSError, ValueError):
                return


def cleanup_gpu_lease(db, directory, queue_token):
    """Remove only the confirmed-exited worker's exact observed lease."""
    with db.read() as c:
        worker = c.execute('SELECT * FROM model_workers WHERE token=?', (queue_token,)).fetchone()
    if worker is None:
        return
    if worker['pid'] is None:
        with db.transaction() as c:
            c.execute('DELETE FROM model_workers WHERE token=? AND pid IS NULL', (queue_token,))
        return
    if process_stamp(worker['pid']) is not None:
        return
    # Also catches a supervisor crash before its next observation tick. Durable
    # actual PID/stamp + claim start time establish provenance before journaling.
    # A single worker acquires successive stage leases. Its latest complete
    # lease may have appeared between the last observation and hard kill. After
    # confirming the actual PID is gone, refresh only a fresh complete lease
    # with that durable PID, then compare its exact token/inode below.
    observe_gpu_lease(db, directory, queue_token)
    with db.transaction() as c:
        row = c.execute('SELECT * FROM model_gpu_leases WHERE queue_token=?', (queue_token,)).fetchone()
        if process_stamp(worker['pid']) is not None:
            return  # PID reuse is conservatively treated as live ownership.
        path = secure_path(Path(directory) / 'cuda0.lock')
        if row is not None and path.exists():
            try:
                stat = path.stat()
                if stat.st_size > 4096:
                    return
                owner = json.loads(path.read_text(encoding='utf8'))
                if (_file_identity(stat) != (row['device'], row['inode'])
                        or owner.get('pid') != row['pid'] or owner.get('token') != row['lease_token']):
                    return
                path.unlink()
            except (OSError, ValueError):
                return
        c.execute('DELETE FROM model_gpu_leases WHERE queue_token=?', (queue_token,))
        c.execute('DELETE FROM model_workers WHERE token=?', (queue_token,))


def recover_gpu_leases(db, directory):
    from .queue import ACTIVE, LOCK
    with db.read() as c:
        rows = c.execute('SELECT * FROM model_workers').fetchall()
    for row in rows:
        with LOCK:
            inactive_here = row['owner_pid'] == os.getpid() and row['token'] not in ACTIVE and row['pid'] is not None
        if process_stamp(row['owner_pid']) != row['owner_stamp'] or inactive_here:
            cleanup_gpu_lease(db, directory, row['token'])


def malformed_gpu_lease(directory):
    # O_EXCL creation and JSON/fsync are separate operations in the shared
    # frozen lease. Give a cooperating caller's brief publication window time.
    for attempt in range(3):
        if not _malformed_gpu_lease(directory):
            return False
        if attempt < 2:
            time.sleep(.05)
    return True


def _malformed_gpu_lease(directory):
    path = secure_path(Path(directory) / 'cuda0.lock')
    if not path.exists():
        return False
    try:
        if path.stat().st_size > 4096:
            return True
        value = json.loads(path.read_text(encoding='utf8'))
        return not (value.get('schema') == 'meettrace-gpu-lease-v1' and type(value.get('pid')) is int
                    and value['pid'] > 0 and type(value.get('token')) is str and len(value['token']) == 32
                    and type(value.get('created_unix')) in (int, float))
    except (OSError, ValueError):
        return True


def probe(config, stop, db, timeout=120):
    process = job = None
    token = 'probe_' + uuid4().hex
    try:
        stamp = process_stamp(os.getpid())
        with db.transaction() as c:
            c.execute('INSERT INTO model_workers(token,owner_pid,owner_stamp,started_unix) VALUES(?,?,?,?)', (token, os.getpid(), stamp, time.time()))
        process, job = spawn(['--probe', json.dumps(config.to_dict()), str(os.getpid()), stamp, str(db.path), token])
        with db.transaction() as c:
            c.execute('UPDATE model_workers SET launch_allowed=1 WHERE token=?', (token,))
        deadline = time.monotonic() + timeout
        while process.poll() is None:
            if stop.wait(.05) or time.monotonic() >= deadline:
                return False
            observe_gpu_lease(db, config.gpu_lease_directory, token)
        raw = process.stdout.read(4097)
        return process.returncode == 0 and len(raw) <= 4096 and json.loads(raw).get('ready') is True
    except Exception:
        return False
    finally:
        if process is not None:
            stop_process(process, job)
        cleanup_gpu_lease(db, config.gpu_lease_directory, token)
