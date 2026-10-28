"""Explicit durable summary retries with bounded isolated process ownership.

Interrupted calls are terminal: startup recovery never resends transcript data
or replays a possibly charged provider request.
"""
import json
import os
import threading
import time
from uuid import uuid4

from meettrace_contracts import ErrorResponse, ProcessingStatus
from ..api_errors import ApiError
from ..audio.runner import process_stamp
from ..persistence import Conflict
from ..pipeline.summary import SummaryPipeline
from ..pipeline.store import Store
from ..processing.process import spawn, stop_process
from .runtime import inspect_summary_readiness

ACTIVE = set()
ACTIVE_LOCK = threading.Lock()


class RealSummaryRetries:
    def __init__(self, repository, config, *, _spawn=spawn):
        self.repo, self.db, self.config = repository, repository.db, config
        self.readiness = inspect_summary_readiness(config)
        self.stop = threading.Event()
        self.closed = False
        self.lock = threading.RLock()
        self.threads = set()
        self._spawn = _spawn
        self.pipeline = SummaryPipeline(repository, config.version, timeout=config.timeout_seconds)
        self.recover()
        self.reaper = threading.Thread(target=self._reap, name='meettrace-summary-recovery', daemon=False)
        self.reaper.start()

    @property
    def available(self):
        return self.readiness['ready'] and not self.closed and self.reaper.is_alive()

    def _reap(self):
        while not self.stop.wait(.2):
            try:
                self.recover()
            except Exception:
                # No raw provider, transcript or secret diagnostics.
                pass

    @staticmethod
    def _alive(pid, stamp):
        return stamp is not None and process_stamp(pid) == stamp

    def _finish(self, c, task, reason, *, own=False):
        if self._alive(task['child_pid'], task['child_stamp']):
            return False
        job = c.execute('SELECT * FROM pipeline_jobs WHERE job_id=?', (task['job_id'],)).fetchone() if task['job_id'] else c.execute(
            "SELECT * FROM pipeline_jobs WHERE meeting_id=? AND request_key=? AND mode='summary'", (task['meeting_id'], task['task_id'])).fetchone()
        state = 'cancelled' if reason == 'processing_cancelled' else 'failed'
        if job is not None:
            if job['state'] == 'completed':
                state = 'completed'
            else:
                live = self._alive(job['owner_pid'], job['owner_stamp'])
                own_parent = own and job['owner_pid'] == os.getpid() and job['owner_stamp'] == process_stamp(os.getpid()) and job['token'] == task['token']
                if live and not own_parent:
                    return False
                other = c.execute("SELECT 1 FROM pipeline_jobs WHERE meeting_id=? AND state='processing' AND job_id<>?", (task['meeting_id'], job['job_id'])).fetchone()
                try:
                    self.repo._cas(c, task['meeting_id'], job['expected_transcript'], job['expected_summary'])
                except Conflict:
                    other = True
                if not other:
                    status = self.repo._status(c, task['meeting_id'])
                    if status.status not in ('completed', 'partial_success') or reason != 'summary_failed':
                        value = status.model_dump()
                        value.update(stage='summary', status='partial_success', summary_status='failed', summary_revision=None,
                                     progress_percent=None, error=ErrorResponse(code='summary_failed',
                                     message='Summary generation was interrupted.' if reason != 'summary_failed' else 'Summary generation failed.',
                                     details={'reason':reason}).model_dump())
                        self.repo._save_status(c, ProcessingStatus.model_validate(value))
                    c.execute("UPDATE pipeline_jobs SET state='failed',token=NULL,owner_pid=NULL,owner_stamp=NULL WHERE job_id=?", (job['job_id'],))
        c.execute('UPDATE summary_tasks SET state=?,launch_allowed=0 WHERE task_id=?', (state, task['task_id']))
        return True

    def recover(self):
        with self.db.transaction() as c:
            for task in c.execute("SELECT * FROM summary_tasks WHERE state IN ('starting','running')").fetchall():
                with ACTIVE_LOCK:
                    inactive = task['owner_pid'] == os.getpid() and task['task_id'] not in ACTIVE
                if self._alive(task['owner_pid'], task['owner_stamp']) and not inactive:
                    continue
                if self._finish(c, task, 'processing_cancelled' if task['cancel_requested'] else 'summary_interrupted'):
                    with ACTIVE_LOCK:
                        ACTIVE.discard(task['task_id'])
            lease = c.execute('SELECT * FROM summary_calls WHERE slot=1').fetchone()
            if lease is not None and not self._alive(lease['owner_pid'], lease['owner_stamp']):
                c.execute('DELETE FROM summary_calls WHERE slot=1 AND token=?', (lease['token'],))
            # A full model worker may have died during its paid summary stage.
            # Recover its state even when this restart disables model services;
            # this performs no seeding, claim, spawn or provider invocation.
            from ..processing.queue import ModelQueue
            ModelQueue(self.repo)._recover(c)

    def start(self, meeting_id, transcript_revision):
        status = self.repo.get_status(meeting_id)
        if status.transcript_revision is None:
            raise ApiError(409, 'result_not_ready')
        if status.transcript_revision != transcript_revision:
            raise ApiError(409, 'version_conflict')
        if not self.available or not inspect_summary_readiness(self.config)['ready']:
            raise ApiError(409, 'result_not_ready')
        task_id = 'http_summary_' + uuid4().hex
        with self.lock:
            if self.closed:
                raise ApiError(409, 'result_not_ready')
            self.recover()
            with ACTIVE_LOCK:
                ACTIVE.add(task_id)
            claimed = None
            thread = None
            try:
                with self.db.transaction() as c:
                    if c.execute("SELECT 1 FROM summary_tasks WHERE state IN ('starting','running')").fetchone():
                        raise Conflict('A summary retry is already active.')
                    c.execute("INSERT INTO summary_tasks(task_id,meeting_id,state,owner_pid,owner_stamp) VALUES(?,?,'starting',?,?)",
                              (task_id, meeting_id, os.getpid(), process_stamp(os.getpid())))
                claimed = self.pipeline.claim_summary(meeting_id, transcript_revision, request_key=task_id)
                if claimed is None:
                    raise Conflict('Summary retry did not claim an attempt.')
                job, token, recording = claimed
                with self.db.transaction() as c:
                    c.execute('UPDATE summary_tasks SET job_id=?,token=? WHERE task_id=?', (job['job_id'], token, task_id))
                accepted = self.repo.get_status(meeting_id)
                thread = threading.Thread(target=self._run, args=(task_id,), name='meettrace-real-summary', daemon=False)
                self.threads.add(thread)
                thread.start()
                return accepted
            except BaseException as exc:
                if thread is not None:
                    self.threads.discard(thread)
                with self.db.transaction() as c:
                    task = c.execute('SELECT * FROM summary_tasks WHERE task_id=?', (task_id,)).fetchone()
                    if task is not None:
                        if claimed is not None and task['token'] is None:
                            c.execute('UPDATE summary_tasks SET job_id=?,token=? WHERE task_id=?', (claimed[0]['job_id'], claimed[1], task_id))
                            task = c.execute('SELECT * FROM summary_tasks WHERE task_id=?', (task_id,)).fetchone()
                        self._finish(c, task, 'summary_failed', own=True)
                if claimed is not None:
                    Store.release_local(claimed[1])
                with ACTIVE_LOCK:
                    ACTIVE.discard(task_id)
                if isinstance(exc, Conflict):
                    raise ApiError(409, 'version_conflict') from None
                raise

    def _run(self, task_id):
        process = handle = None
        reason = 'summary_failed'
        token = None
        try:
            deadline = time.monotonic() + self.config.timeout_seconds
            process, handle = self._spawn(['--summary', json.dumps(self.config.to_dict()), str(os.getpid()),
                                           process_stamp(os.getpid()), str(self.db.path), task_id])
            handed_off = False
            while process.poll() is None:
                if self.stop.is_set():
                    reason = 'summary_interrupted'
                    break
                with self.db.transaction() as c:
                    task = c.execute('SELECT * FROM summary_tasks WHERE task_id=?', (task_id,)).fetchone()
                    token = task['token']
                    if task['cancel_requested']:
                        reason = 'processing_cancelled'
                        break
                    if not handed_off and task['child_pid'] is not None:
                        job = c.execute('SELECT * FROM pipeline_jobs WHERE job_id=?', (task['job_id'],)).fetchone()
                        Store(self.repo).owns(c, job, token)
                        if not self._alive(task['child_pid'], task['child_stamp']):
                            break
                        c.execute('UPDATE pipeline_jobs SET owner_pid=?,owner_stamp=? WHERE job_id=? AND token=?',
                                  (task['child_pid'], task['child_stamp'], task['job_id'], token))
                        c.execute("UPDATE summary_tasks SET state='running',launch_allowed=1 WHERE task_id=?", (task_id,))
                        handed_off = True
                if handed_off:
                    Store.release_local(token)
                if time.monotonic() >= deadline:
                    reason = 'processing_timeout'
                    break
                self.stop.wait(.02)
            else:
                if time.monotonic() >= deadline:
                    reason = 'processing_timeout'
        except BaseException:
            reason = 'summary_failed'
        finally:
            try:
                if process is not None:
                    stop_process(process, handle)
                end = time.monotonic()+3
                while time.monotonic() < end:
                    with self.db.read() as c:
                        task = c.execute('SELECT * FROM summary_tasks WHERE task_id=?', (task_id,)).fetchone()
                    token = token or task['token']
                    if not self._alive(task['child_pid'], task['child_stamp']):
                        break
                    time.sleep(.02)
                with self.db.transaction() as c:
                    task = c.execute('SELECT * FROM summary_tasks WHERE task_id=?', (task_id,)).fetchone()
                    self._finish(c, task, reason, own=True)
            finally:
                if token is not None:
                    Store.release_local(token)
                with ACTIVE_LOCK:
                    ACTIVE.discard(task_id)
                with self.lock:
                    self.threads.discard(threading.current_thread())

    def cancel(self, meeting_id):
        with self.db.transaction() as c:
            self.repo._meeting(c, meeting_id)
            task = c.execute("SELECT * FROM summary_tasks WHERE meeting_id=? AND state IN ('starting','running')", (meeting_id,)).fetchone()
            if task is None:
                return None
            if self.repo._status(c, meeting_id).status in ('completed','failed','partial_success'):
                raise Conflict('Summary processing is already terminal.')
            c.execute('UPDATE summary_tasks SET cancel_requested=1 WHERE task_id=?', (task['task_id'],))
            return self.repo._status(c, meeting_id)

    def close(self):
        with self.lock:
            self.closed = True
            self.stop.set()
            threads = list(self.threads)
        for thread in threads:
            thread.join(timeout=12)
            if thread.is_alive():
                raise RuntimeError('Summary worker did not stop within its bound.')
        self.reaper.join(timeout=3)
        if self.reaper.is_alive():
            raise RuntimeError('Summary recovery did not stop within its bound.')


class SummaryRecovery:
    """Passive recovery also runs when real summaries are disabled on restart."""
    def __init__(self, repository):
        # Reuse the exact recovery/fencing implementation without constructing
        # a summary service, provider configuration or a summary-only pipeline.
        self.recovery = object.__new__(RealSummaryRetries)
        self.recovery.repo, self.recovery.db = repository, repository.db
        self.stop = threading.Event()
        self.recovery.recover()
        def loop():
            while not self.stop.wait(.2):
                try:
                    self.recovery.recover()
                except Exception:
                    pass
        self.thread = threading.Thread(target=loop, name='meettrace-summary-recovery', daemon=False)
        self.thread.start()

    def close(self):
        self.stop.set()
        self.thread.join(timeout=3)
        if self.thread.is_alive():
            raise RuntimeError('Summary recovery did not stop within its bound.')
