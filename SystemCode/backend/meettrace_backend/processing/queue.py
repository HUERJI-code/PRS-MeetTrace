"""Short SQLite transactions own one subprocess across all server instances.

Pipeline checkpoints retain their own child-process fencing. This queue owns the
supervisor separately; recovery never steals a live supervisor or live child.
"""
import os
import threading
import time
from uuid import uuid4

from meettrace_contracts import ErrorResponse, ProcessingStatus
from ..audio.runner import process_stamp
from ..persistence.database import Conflict

ACTIVE = set()
LOCK = threading.Lock()


class ModelQueue:
    def __init__(self, repository):
        self.repo = repository
        self.db = repository.db

    @staticmethod
    def _alive(pid, stamp):
        return stamp is not None and process_stamp(pid) == stamp

    def _seed(self, c):
        rows = c.execute("SELECT m.meeting_id,m.status_json FROM meetings m JOIN normalized_audio n ON n.meeting_id=m.meeting_id WHERE NOT EXISTS(SELECT 1 FROM demo_provenance d WHERE d.meeting_id=m.meeting_id) AND NOT EXISTS(SELECT 1 FROM model_queue q WHERE q.meeting_id=m.meeting_id) AND NOT EXISTS(SELECT 1 FROM pipeline_jobs p WHERE p.meeting_id=m.meeting_id)").fetchall()
        for row in rows:
            status = ProcessingStatus.model_validate_json(row['status_json'])
            if status.status == 'queued' and status.stage == 'vad' and status.transcript_revision is None:
                c.execute("INSERT INTO model_queue(meeting_id,request_key,state) VALUES(?,'http-initial','queued')", (row['meeting_id'],))

    def _pause_pipeline(self, c, mid):
        # Only call after both the owning supervisor and child have stopped, or
        # from that supervisor after its child has exited and been reaped.
        rows = c.execute("SELECT * FROM pipeline_jobs WHERE meeting_id=? AND state='processing'", (mid,)).fetchall()
        if any(self._alive(row['owner_pid'], row['owner_stamp']) for row in rows):
            return False
        for row in rows:
            c.execute("UPDATE pipeline_jobs SET state='paused',token=NULL,owner_pid=NULL,owner_stamp=NULL WHERE job_id=?", (row['job_id'],))
        return True

    def _status_failure(self, c, mid, code):
        status = self.repo._status(c, mid)
        if status.status in ('completed', 'failed', 'partial_success'):
            return
        saved = status.transcript_revision is not None
        value = status.model_dump()
        value.update(status='partial_success' if saved else 'failed', progress_percent=None,
                     error=ErrorResponse(code='summary_failed' if saved else 'processing_failed', details={'reason': code}, message={
                         'processing_cancelled': 'Processing was cancelled.',
                         'processing_timeout': 'Processing exceeded its time limit.',
                         'processing_interrupted': 'Processing was interrupted after the transcript was saved.',
                     }.get(code, 'Processing stage failed.')).model_dump())
        if saved:
            value.update(stage='summary', summary_status='failed', summary_revision=None)
        self.repo._save_status(c, ProcessingStatus.model_validate(value))

    def _clear(self, c, mid, state):
        c.execute("UPDATE model_queue SET state=?,token=NULL,owner_pid=NULL,owner_stamp=NULL,child_pid=NULL,child_stamp=NULL,launch_allowed=0 WHERE meeting_id=?", (state, mid))

    def _recover(self, c):
        for row in c.execute("SELECT * FROM model_queue WHERE state='running'").fetchall():
            with LOCK:
                local_inactive = row['owner_pid'] == os.getpid() and row['token'] not in ACTIVE
            if self._alive(row['owner_pid'], row['owner_stamp']) and not local_inactive:
                continue
            if self._alive(row['child_pid'], row['child_stamp']):
                continue
            mid = row['meeting_id']
            if not self._pause_pipeline(c, mid):
                self._clear(c, mid, 'failed')
                continue
            status = self.repo._status(c, mid)
            if row['cancel_requested']:
                self._status_failure(c, mid, 'processing_cancelled')
                state = 'cancelled'
            elif status.status in ('completed', 'failed', 'partial_success'):
                state = 'failed' if status.status == 'failed' else 'completed'
            elif status.transcript_revision is not None:
                self._status_failure(c, mid, 'processing_interrupted')
                state = 'failed'
            else:
                status.status = 'queued'
                status.error = None
                self.repo._save_status(c, status)
                state = 'queued'
            self._clear(c, mid, state)

    def claim(self):
        token = uuid4().hex
        with LOCK:
            ACTIVE.add(token)
        claimed = False
        try:
            with self.db.transaction() as c:
                self._recover(c)
                self._seed(c)
                if c.execute("SELECT 1 FROM model_queue WHERE state='running'").fetchone():
                    return None
                row = None
                for candidate in c.execute("SELECT q.* FROM model_queue q JOIN meetings m ON m.meeting_id=q.meeting_id WHERE q.state='queued' ORDER BY m.created_at,m.meeting_id").fetchall():
                    status = self.repo._status(c, candidate['meeting_id'])
                    if status.status in ('completed', 'failed', 'partial_success') or status.transcript_revision is not None:
                        self._clear(c, candidate['meeting_id'], 'failed' if status.status == 'failed' else 'completed')
                        continue
                    row = candidate
                    break
                if row is None:return None
                stamp = process_stamp(os.getpid())
                if stamp is None:
                    raise Conflict('Process identity unavailable.')
                c.execute("UPDATE model_queue SET state='running',token=?,owner_pid=?,owner_stamp=?,child_pid=NULL,child_stamp=NULL,launch_allowed=0 WHERE meeting_id=?", (token, os.getpid(), stamp, row['meeting_id']))
                c.execute('INSERT INTO model_workers(token,owner_pid,owner_stamp,started_unix) VALUES(?,?,?,?)', (token, os.getpid(), stamp, time.time()))
                claimed = True
                return dict(c.execute('SELECT * FROM model_queue WHERE meeting_id=?', (row['meeting_id'],)).fetchone())
        finally:
            if not claimed:
                with LOCK:
                    ACTIVE.discard(token)

    def _owned(self, c, job):
        row = c.execute('SELECT * FROM model_queue WHERE meeting_id=?', (job['meeting_id'],)).fetchone()
        if row is None or row['state'] != 'running' or row['token'] != job['token'] or row['owner_pid'] != os.getpid() or row['owner_stamp'] != process_stamp(os.getpid()):
            raise Conflict('Model queue ownership changed.')
        return row

    def allow_launch(self, job):
        with self.db.transaction() as c:
            self._owned(c, job)
            c.execute('UPDATE model_queue SET launch_allowed=1 WHERE meeting_id=?', (job['meeting_id'],))
            c.execute('UPDATE model_workers SET launch_allowed=1 WHERE token=?', (job['token'],))

    def cancelled(self, job):
        with self.db.read() as c:
            return bool(self._owned(c, job)['cancel_requested'])

    def cancel(self, mid):
        with self.db.transaction() as c:
            self.repo._meeting(c, mid)
            self._recover(c)
            self._seed(c)
            row = c.execute('SELECT * FROM model_queue WHERE meeting_id=?', (mid,)).fetchone()
            status = self.repo._status(c, mid)
            if row is None or row['state'] not in ('queued', 'running') or status.status in ('completed', 'failed', 'partial_success'):
                raise Conflict('There is no active model task to cancel.')
            c.execute('UPDATE model_queue SET cancel_requested=1 WHERE meeting_id=?', (mid,))
            if row['state'] == 'queued':
                self._status_failure(c, mid, 'processing_cancelled')
                self._clear(c, mid, 'cancelled')
            return self.repo._status(c, mid)

    def finish(self, job, outcome):
        """Publish terminal/paused status only after the subprocess is gone."""
        try:
            with self.db.transaction() as c:
                row = self._owned(c, job)
                if self._alive(row['child_pid'], row['child_stamp']):
                    raise Conflict('Worker has not stopped.')
                if not self._pause_pipeline(c, job['meeting_id']):
                    self._clear(c, job['meeting_id'], 'failed')
                    return
                mid = job['meeting_id']
                status = self.repo._status(c, mid)
                if row['cancel_requested']:
                    self._status_failure(c, mid, 'processing_cancelled')
                    state = 'cancelled' if status.status not in ('completed', 'partial_success', 'failed') else 'completed'
                elif status.status in ('completed', 'failed', 'partial_success'):
                    state = 'failed' if status.status == 'failed' else 'completed'
                elif outcome == 'shutdown' and status.transcript_revision is None:
                    status.status = 'queued'
                    status.error = None
                    self.repo._save_status(c, status)
                    state = 'queued'
                else:
                    code = 'processing_timeout' if outcome == 'timeout' else ('processing_interrupted' if status.transcript_revision else 'processing_failed')
                    self._status_failure(c, mid, code)
                    state = 'failed'
                self._clear(c, mid, state)
        finally:
            with LOCK:
                ACTIVE.discard(job['token'])
