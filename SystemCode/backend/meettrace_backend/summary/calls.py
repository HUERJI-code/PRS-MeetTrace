"""One paid summary call sequence at a time per database, across processes."""
from contextlib import contextmanager
import os
import time
from uuid import uuid4

from ..audio.runner import process_stamp
from ..pipeline.contracts import Context, Cancelled
from ..pipeline.runner import SummaryTimedOut


@contextmanager
def summary_call(db, meeting_id, context):
    token = uuid4().hex
    stamp = process_stamp(os.getpid())
    if stamp is None:
        raise RuntimeError('Summary process identity is unavailable.')
    while True:
        context.check()
        acquired = False
        with db.transaction() as c:
            row = c.execute('SELECT * FROM summary_calls WHERE slot=1').fetchone()
            if row is not None and process_stamp(row['owner_pid']) != row['owner_stamp']:
                c.execute('DELETE FROM summary_calls WHERE slot=1 AND token=?', (row['token'],))
                row = None
            if row is None:
                c.execute('INSERT INTO summary_calls VALUES(1,?,?,?,?)', (token, meeting_id, os.getpid(), stamp))
                acquired = True
        if acquired:
            break
        context.stop.wait(min(.05, max(0, context.deadline-time.monotonic())))
    try:
        context.check()
        yield
    finally:
        with db.transaction() as c:
            c.execute('DELETE FROM summary_calls WHERE slot=1 AND token=? AND owner_pid=? AND owner_stamp=?',
                      (token, os.getpid(), stamp))


class SerializedSummary:
    def __init__(self, db, service, timeout):
        self.db, self.service, self.timeout_seconds = db, service, timeout
        self.version = service.version

    def __call__(self, transcript, revision, context):
        bounded = Context(context.stop, min(context.deadline, time.monotonic()+self.timeout_seconds))
        try:
            with summary_call(self.db, transcript.meeting_id, bounded):
                return self.service(transcript, revision, bounded)
        except Cancelled:
            if not context.stop.is_set() and time.monotonic() >= bounded.deadline:
                raise SummaryTimedOut('Summary exceeded its configured time budget.') from None
            raise
