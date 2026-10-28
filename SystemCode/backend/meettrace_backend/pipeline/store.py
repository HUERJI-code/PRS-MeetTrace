"""Short transactions fence owners, checkpoints and atomic publication bundles."""
import json
import os
import threading
from uuid import uuid4
from meettrace_contracts import ProcessingStatus, ErrorResponse, validate_summary
from ..audio.runner import process_stamp
from ..persistence.database import Conflict, Corrupt
from ..persistence.repository import KINDS, identifier

ACTIVE = set()
LOCK = threading.Lock()


class Store:
    def __init__(self, repository):
        self.repo = repository
        self.db = repository.db

    def _recover(self, c, meeting_id):
        rows = c.execute("SELECT * FROM pipeline_jobs WHERE meeting_id=? AND state='processing'", (meeting_id,)).fetchall()
        for row in rows:
            with LOCK:
                inactive = row['owner_pid'] == os.getpid() and row['token'] not in ACTIVE
            if process_stamp(row['owner_pid']) != row['owner_stamp'] or inactive:
                c.execute("UPDATE pipeline_jobs SET state='paused',token=NULL,owner_pid=NULL,owner_stamp=NULL WHERE job_id=?", (row['job_id'],))

    def claim(self, meeting_id, key, mode, fingerprint, versions, transcript_revision=None):
        identifier(meeting_id); identifier(key)
        stamp = process_stamp(os.getpid())
        if stamp is None:
            raise Conflict('Process ownership is unavailable.')
        token = uuid4().hex
        with LOCK:
            ACTIVE.add(token)
        try:
            with self.db.transaction() as c:
                self.repo._meeting(c, meeting_id)
                self._recover(c, meeting_id)
                if c.execute("SELECT 1 FROM pipeline_jobs WHERE meeting_id=? AND state='processing'", (meeting_id,)).fetchone():
                    raise Conflict('Meeting processing is already owned.')
                current_t = self.repo._current(c, meeting_id, 'transcript')
                current_s = self.repo._current(c, meeting_id, 'summary')
                row = c.execute('SELECT * FROM pipeline_jobs WHERE meeting_id=? AND request_key=? AND mode=?', (meeting_id, key, mode)).fetchone()
                if row is not None:
                    if row['input_hash'] != fingerprint or row['versions_json'] != versions:
                        raise Conflict('Request input or adapter configuration changed.')
                    if row['state'] == 'completed':
                        if mode == 'summary' and (type(transcript_revision) is not int or current_t != transcript_revision or current_t != row['expected_transcript'] or current_s != row['target_revision']):
                            raise Conflict('Completed retry is not the current transcript and summary.')
                        return dict(row), None
                if mode == 'summary' and (type(transcript_revision) is not int or current_t != transcript_revision or current_s is not None):
                    raise Conflict('Summary retry requires the exact current transcript without a current summary.')
                if row is not None:
                    self.repo._cas(c, meeting_id, row['expected_transcript'], row['expected_summary'])
                    # A full attempt which already published its transcript must use
                    # summary retry. It cannot replay early stages on a new revision.
                    published = c.execute("SELECT 1 FROM pipeline_checkpoints WHERE job_id=? AND stage='published'", (row['job_id'],)).fetchone()
                    if mode == 'full' and published:
                        raise Conflict('Transcript is saved; retry summary explicitly.')
                    job_id = row['job_id']
                    c.execute("UPDATE pipeline_jobs SET state='processing',token=?,owner_pid=?,owner_stamp=? WHERE job_id=?", (token, os.getpid(), stamp, job_id))
                else:
                    job_id = 'job_' + uuid4().hex
                    previous = c.execute("SELECT max(revision) FROM results WHERE meeting_id=? AND kind=?", (meeting_id, 'summary' if mode == 'summary' else 'transcript')).fetchone()[0] or 0
                    target = previous + 1
                    c.execute('INSERT INTO pipeline_jobs VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                        (job_id, meeting_id, key, mode, 'processing', token, os.getpid(), stamp, fingerprint, versions,
                         current_t, current_s, target, 'summary' if mode == 'summary' else 'vad'))
                row = dict(c.execute('SELECT * FROM pipeline_jobs WHERE job_id=?', (job_id,)).fetchone())
                self._stage(c, row, row['stage'])
                return row, token
        except BaseException:
            with LOCK:
                ACTIVE.discard(token)
            raise
        finally:
            # Completed jobs return no owner token.
            if 'row' in locals() and row is not None and row['state'] == 'completed':
                with LOCK:
                    ACTIVE.discard(token)

    def owns(self, c, job, token):
        row = c.execute('SELECT * FROM pipeline_jobs WHERE job_id=?', (job['job_id'],)).fetchone()
        if row is None or row['state'] != 'processing' or row['token'] != token or row['owner_pid'] != os.getpid() or row['owner_stamp'] != process_stamp(os.getpid()):
            raise Conflict('Processing ownership changed.')
        self.repo._cas(c, row['meeting_id'], row['expected_transcript'], row['expected_summary'])
        return dict(row)

    def _stage(self, c, job, stage):
        status = self.repo._status(c, job['meeting_id']).model_dump()
        status.update(stage=stage, status='processing', error=None, progress_percent=None)
        if stage == 'summary' and status['summary_revision'] is None:
            status['summary_status'] = 'processing'
        self.repo._save_status(c, ProcessingStatus.model_validate(status))
        c.execute('UPDATE pipeline_jobs SET stage=? WHERE job_id=?', (stage, job['job_id']))

    def stage(self, job, token, stage):
        with self.db.transaction() as c:
            owned = self.owns(c, job, token)
            self._stage(c, owned, stage)

    def checkpoint(self, job, token, stage, result):
        with self.db.transaction() as c:
            self.owns(c, job, token)
            c.execute('INSERT INTO pipeline_checkpoints VALUES(?,?,?)', (job['job_id'], stage, result.model_dump_json()))

    def load(self, job, stage, model):
        with self.db.read() as c:
            row = c.execute('SELECT payload_json FROM pipeline_checkpoints WHERE job_id=? AND stage=?', (job['job_id'], stage)).fetchone()
            if row is None:
                return None
            try:
                return model.model_validate_json(row[0])
            except ValueError:
                raise Corrupt('Processing checkpoint failed validation.') from None

    def _insert(self, c, meeting_id, kind, result, revision=None):
        result = KINDS[kind].model_validate_json(result.model_dump_json())
        self.repo._check_audio(c, meeting_id, result)
        previous = c.execute('SELECT max(revision) FROM results WHERE meeting_id=? AND kind=?', (meeting_id, kind)).fetchone()[0] or 0
        revision = previous + 1 if revision is None else revision
        if revision != previous + 1:
            raise Conflict('Result revision changed.')
        c.execute('INSERT INTO results VALUES(?,?,?,?)', (meeting_id, kind, revision, result.model_dump_json()))
        c.execute('INSERT INTO current_results VALUES(?,?,?) ON CONFLICT(meeting_id,kind) DO UPDATE SET revision=excluded.revision', (meeting_id, kind, revision))

    def publish_transcript(self, job, token, vad, words, speaker, transcript):
        with self.db.transaction() as c:
            owned = self.owns(c, job, token)
            mid = owned['meeting_id']; target = owned['target_revision']
            if transcript.transcript_revision != target or words.transcript_revision != target:
                raise Conflict('Transcript bundle revision differs.')
            # Word and transcript histories advance together; stage checkpoints are
            # private until this transaction commits the complete bundle.
            for kind, result, revision in [('vad', vad, None), ('words', words, target),
                                           ('speaker', speaker, None), ('transcript', transcript, target)]:
                self._insert(c, mid, kind, result, revision)
            c.execute("DELETE FROM current_results WHERE meeting_id=? AND kind='summary'", (mid,))
            status = ProcessingStatus(meeting_id=mid, stage='summary', status='processing',
                summary_status='stale' if owned['expected_transcript'] is not None else 'not_started',
                transcript_revision=target, summary_revision=None)
            self.repo._save_status(c, status)
            c.execute('UPDATE pipeline_jobs SET expected_transcript=?,expected_summary=NULL,stage=? WHERE job_id=?', (target, 'summary', owned['job_id']))
            c.execute('INSERT INTO pipeline_checkpoints VALUES(?,?,?)', (owned['job_id'], 'published', json.dumps({'transcript_revision': target})))

    def next_summary(self, job, token):
        with self.db.read() as c:
            owned = self.owns(c, job, token)
            return (c.execute("SELECT max(revision) FROM results WHERE meeting_id=? AND kind='summary'", (owned['meeting_id'],)).fetchone()[0] or 0) + 1

    def publish_summary(self, job, token, result):
        with self.db.transaction() as c:
            owned = self.owns(c, job, token)
            mid = owned['meeting_id']
            transcript = self.repo._result(c, mid, 'transcript')
            validate_summary(transcript, result)
            if owned['mode'] == 'summary' and result.summary_revision != owned['target_revision']:
                raise Conflict('Summary revision differs.')
            self._insert(c, mid, 'summary', result, result.summary_revision)
            self.repo._save_status(c, ProcessingStatus(meeting_id=mid, stage='done', status='completed',
                summary_status='completed', transcript_revision=transcript.transcript_revision, summary_revision=result.summary_revision))
            c.execute("UPDATE pipeline_jobs SET state='completed',stage='done',token=NULL,owner_pid=NULL,owner_stamp=NULL WHERE job_id=?", (owned['job_id'],))

    def finish_failure(self, job, token, *, cancelled=False, code=None):
        with self.db.transaction() as c:
            owned = self.owns(c, job, token)
            status = self.repo._status(c, owned['meeting_id']).model_dump()
            summary = owned['stage'] == 'summary' and status['transcript_revision'] is not None
            if cancelled:
                status.update(status='queued', error=None)
            else:
                status.update(status='partial_success' if summary else 'failed',
                    error=ErrorResponse(code='summary_failed' if summary else 'processing_failed',
                        details={'reason':code} if code else None,
                        message='Summary service is not configured.' if code == 'summary_not_configured' else ('Summary generation failed.' if summary else 'Processing stage failed.')).model_dump())
                if summary:
                    status.update(summary_status='failed', summary_revision=None)
            self.repo._save_status(c, ProcessingStatus.model_validate(status))
            c.execute('UPDATE pipeline_jobs SET state=?,token=NULL,owner_pid=NULL,owner_stamp=NULL WHERE job_id=?',
                      ('paused' if cancelled else 'failed', owned['job_id']))

    @staticmethod
    def release_local(token):
        with LOCK:
            ACTIVE.discard(token)

    def abandon(self, job, token):
        """Release this exact owner even after external CAS invalidates its work.

        Never update meeting status/results here: those may belong to a newer
        revision. Other processes can immediately acquire a fresh request key.
        """
        with self.db.transaction() as c:
            c.execute("UPDATE pipeline_jobs SET state='paused',token=NULL,owner_pid=NULL,owner_stamp=NULL WHERE job_id=? AND token=? AND owner_pid=? AND owner_stamp=? AND state='processing'",
                (job['job_id'], token, os.getpid(), process_stamp(os.getpid())))
