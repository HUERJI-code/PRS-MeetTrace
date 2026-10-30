"""Measured startup state; no paths, provider errors or credentials are exposed."""
import threading
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ModelStartupStatus(BaseModel):
    """Additive startup telemetry, separate from the frozen model contracts."""
    model_config = ConfigDict(extra='forbid', strict=True)
    state: Literal['preparing', 'downloading', 'verifying', 'loading', 'ready', 'disabled', 'failed']
    downloaded_bytes: int = Field(ge=0)
    total_bytes: int | None = Field(default=None, gt=0)


class ModelStatus:
    def __init__(self, enabled):
        self._lock = threading.Lock()
        self._value = dict(state='preparing' if enabled else 'disabled', downloaded_bytes=0, total_bytes=None)

    def update(self, **changes):
        with self._lock:
            self._value.update(changes)

    def snapshot(self):
        with self._lock:
            return dict(self._value)

    def add_bytes(self, count):
        with self._lock:
            self._value['downloaded_bytes'] += count


def prepare_bundle(config, stop, status):
    import time
    from pathlib import Path
    from meettrace_inference.acquisition import ensure_bundle, release, _open
    from meettrace_inference.bundle import selection
    from ..pipeline.contracts import Context

    # Existing bundles are verified entirely offline by the frozen implementation.
    if Path(config.bundle_path).exists():
        status.update(state='verifying')
        return ensure_bundle(config.bundle_path, Context(stop, time.monotonic() + 21600))
    pin = release()
    total = sum(asset['bytes'] for asset in selection()['files'].values()) + pin['manifest_bytes']
    status.update(state='downloading', total_bytes=total)

    class Response:
        def __init__(self, response):
            self.response = response

        def __enter__(self):
            self.response.__enter__()
            return self

        def __exit__(self, *args):
            return self.response.__exit__(*args)

        def read(self, size):
            block = self.response.read(size)
            status.add_bytes(len(block))
            if status.snapshot()['downloaded_bytes'] == total:
                status.update(state='verifying')
            return block

    def transport(repo, revision, name):
        return Response(_open(repo, revision, name))

    return ensure_bundle(config.bundle_path, Context(stop, time.monotonic() + 21600), _transport=transport)
