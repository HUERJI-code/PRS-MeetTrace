"""Summary-only ownership without loading or declaring any speech services."""
import hashlib
import json
import logging
import threading
from types import SimpleNamespace

from pydantic import TypeAdapter
from .contracts import Version
from .runner import Pipeline
from .store import Store
from ..persistence.database import Conflict


class SummaryPipeline(Pipeline):
    def __init__(self, repository, summary_version, summary=None, *, timeout=120.0, stop=None):
        if type(timeout) not in (int, float) or not 0 < timeout <= 21600:
            raise ValueError('Summary deadline must be within 21600 seconds.')
        TypeAdapter(Version).validate_python(summary_version, strict=True)
        self.repo = repository
        self.store = Store(repository)
        self.versions = SimpleNamespace(summary=summary_version)
        self.services = SimpleNamespace(summary=summary, demo=False)
        self.timeout = timeout
        self.stop = stop if stop is not None else threading.Event()
        logger = logging.getLogger('meettrace-summary-worker')
        logger.addHandler(logging.NullHandler())
        logger.propagate = False
        self.audio = SimpleNamespace(logger=logger)

    def _input(self, meeting_id):
        with self.repo.db.read() as c:
            audio = self.repo._audio(c, meeting_id)
            transcript = self.repo._result(c, meeting_id, 'transcript')
            if audio is None or audio.is_demo or transcript is None:
                raise Conflict('A real saved transcript is required.')
            fingerprint = hashlib.sha256(json.dumps({
                'audio': audio.model_dump(mode='json'),
                'transcript': transcript.model_dump(mode='json'),
            }, sort_keys=True).encode('utf8')).hexdigest()
            return audio, fingerprint

    def run(self, *args, **kwargs):
        raise TypeError('SummaryPipeline supports summary-only claims and completion.')
