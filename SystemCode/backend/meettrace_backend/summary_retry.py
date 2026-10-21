"""HTTP summary retry: synchronous claim, background summary-only run.

Normal serving has no summary service, so the route answers 409 result_not_ready.
Services are attached only by an explicit opt-in (run.py --demo-services).
"""
import threading
from uuid import uuid4
from .api_errors import ApiError
from .persistence import Conflict
from .pipeline import Pipeline

JOIN_SECONDS = 125.0  # Pipeline deadline (<=120 s) plus publication margin.


class SummaryRetries:
    def __init__(self, repository, audio_runner, services=None):
        self.repo = repository
        self.services = services
        self.pipeline = None if services is None or audio_runner is None else Pipeline(repository, audio_runner, services)
        self.threads = set()
        self.lock = threading.Lock()
        self.closed = False

    def start(self, meeting_id, transcript_revision):
        """Claim a retry for the exact current transcript and run it in the background."""
        status = self.repo.get_status(meeting_id)
        if status.transcript_revision is None:
            raise ApiError(409, 'result_not_ready')
        if transcript_revision != status.transcript_revision:
            raise ApiError(409, 'version_conflict')
        audio = self.repo.get_meeting(meeting_id)['audio']
        if self.pipeline is None or self.closed or audio is None or audio.is_demo != self.services.demo:
            raise ApiError(409, 'result_not_ready')
        try:
            # The store decides "already running" (recovering dead owners) and "already complete".
            # A fresh key per request: earlier failed attempts stay in history and never block a new one.
            claimed = self.pipeline.claim_summary(meeting_id, transcript_revision, request_key='http_summary_' + uuid4().hex)
        except Conflict:
            raise ApiError(409, 'version_conflict') from None
        if claimed is None:  # Unreachable with a fresh key; kept for the claim contract.
            return self.repo.get_status(meeting_id)
        thread = threading.Thread(target=self._run, args=claimed, name='meettrace-summary', daemon=False)
        with self.lock:
            self.threads.add(thread)
        # The claim already moved the status to summary/processing; report that, not the race-prone later state.
        accepted = self.repo.get_status(meeting_id)
        thread.start()
        return accepted

    def _run(self, job, token, recording):
        try:
            self.pipeline.finish_summary(job, token, recording)
        except Conflict:
            pass  # Fenced by a newer revision or owner; that owner's state stands.
        finally:
            with self.lock:
                self.threads.discard(threading.current_thread())

    def close(self):
        self.closed = True
        if self.pipeline is not None:
            self.pipeline.stop.set()  # cooperative: the running service sees Cancelled at its next check
        with self.lock:
            threads = list(self.threads)
        for thread in threads:
            thread.join(JOIN_SECONDS)
