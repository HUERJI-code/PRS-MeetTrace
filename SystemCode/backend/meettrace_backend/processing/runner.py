"""One bounded subprocess at a time; durable claims survive server restarts."""
import json
import os
import threading
import time

from ..audio.runner import process_stamp
from .queue import ModelQueue
from .process import spawn, stop_process, probe, observe_gpu_lease, cleanup_gpu_lease, recover_gpu_leases, malformed_gpu_lease
from .services import inspect_model_readiness


def prepare_model_bundle(config, stop, status=None):
    if status is not None:
        from .model_status import prepare_bundle
        return prepare_bundle(config, stop, status)
    from meettrace_inference.acquisition import ensure_bundle
    from ..pipeline.contracts import Context
    return ensure_bundle(config.bundle_path, Context(stop, time.monotonic() + 21600))


class ModelRunner:
    def __init__(self, repository, files, logger, config, *, summary_config=None, _probe=probe, _spawn=spawn):
        self.repo, self.files, self.logger, self.config = repository, files, logger, config
        from .model_status import ModelStatus
        self.model_status = ModelStatus(config.enabled)
        self.queue = ModelQueue(repository)
        self.stop = threading.Event()
        self.thread = None
        self.available = False
        self.readiness = inspect_model_readiness(config)
        self._probe, self._spawn = _probe, _spawn
        self.summary_config = summary_config

    def _event(self, outcome):
        self.logger.info(json.dumps({'event': 'model_runner', 'outcome': outcome}))

    def run_one(self):
        if self.stop.is_set() or not self.available:
            return False
        recover_gpu_leases(self.repo.db, self.config.gpu_lease_directory)
        if malformed_gpu_lease(self.config.gpu_lease_directory):
            self.available = False
            self.readiness = {**self.readiness, 'processing_ready': False,
                              'detail': 'Shared GPU lease is malformed; operator inspection and restart are required.'}
            self.model_status.update(state='failed')
            self._event('not_ready')
            return False
        job = self.queue.claim()
        if job is None:
            return False
        process = handle = None
        outcome = 'failed'
        deadline = time.monotonic() + self.config.job_timeout
        summary_deadline = None
        try:
            arguments = ['--run', json.dumps(self.config.to_dict()), str(os.getpid()),
                                          process_stamp(os.getpid()), str(self.repo.db.path), job['token'],
                                          str(self.files.root), job['meeting_id']]
            if self.summary_config is not None:
                arguments.append(json.dumps(self.summary_config.to_dict()))
            process, handle = self._spawn(arguments)
            self.queue.allow_launch(job)
            while process.poll() is None:
                if self.stop.is_set():
                    outcome = 'shutdown'
                    break
                if self.queue.cancelled(job):
                    outcome = 'cancelled'
                    break
                if self.summary_config is not None and self.summary_config.enabled and summary_deadline is None:
                    status = self.repo.get_status(job['meeting_id'])
                    if status.stage == 'summary' and status.transcript_revision is not None:
                        summary_deadline = min(deadline, time.monotonic()+self.summary_config.timeout_seconds)
                if time.monotonic() >= (summary_deadline or deadline):
                    outcome = 'timeout'
                    break
                observe_gpu_lease(self.repo.db, self.config.gpu_lease_directory, job['token'])
                self.stop.wait(.05)
            else:
                outcome = 'timeout' if time.monotonic() >= (summary_deadline or deadline) else 'exited'
        finally:
            if process is not None:
                stop_process(process, handle)
            # Reaping a Windows redirector does not alone prove actual Python
            # exited. Wait a bounded interval for the durable actual PID too.
            end = time.monotonic() + 3
            while time.monotonic() < end:
                with self.repo.db.read() as c:
                    worker = c.execute('SELECT pid,stamp FROM model_workers WHERE token=?', (job['token'],)).fetchone()
                if worker is None or worker['pid'] is None or process_stamp(worker['pid']) != worker['stamp']:
                    break
                time.sleep(.02)
            cleanup_gpu_lease(self.repo.db, self.config.gpu_lease_directory, job['token'])
            self.queue.finish(job, outcome)
        return True

    def start(self):
        if not self.config.enabled:
            return

        def loop():
            try:
                # Only explicit model startup may acquire missing weights.
                # Readiness inspection and ordinary health remain network-free.
                self._event('preparing_model_bundle')
                try:
                    prepare_model_bundle(self.config, self.stop, self.model_status)
                    self.readiness = inspect_model_readiness(self.config)
                except Exception:
                    self.readiness = {**self.readiness, 'processing_ready': False,
                                      'detail': 'Model bundle preparation failed or was cancelled.'}
                    self.model_status.update(state='failed')
                    self._event('not_ready')
                    return
                self.model_status.update(state='loading')
                recover_gpu_leases(self.repo.db, self.config.gpu_lease_directory)
                if not self.readiness['processing_ready'] or not self._probe(self.config, self.stop, self.repo.db):
                    self.readiness = {**self.readiness, 'processing_ready': False,
                                      'detail': 'Real model runtime probe failed or was cancelled.'}
                    self.model_status.update(state='failed')
                    self._event('not_ready')
                    return
                self.available = True
                self.readiness = {**self.readiness, 'detail': 'Real transcription services and isolated worker are ready.'}
                self.model_status.update(state='ready')
                self._event('ready')
                while not self.stop.is_set():
                    try:
                        worked = self.run_one()
                    except Exception:
                        self._event('task_error')
                        worked = False
                    if not worked:
                        self.stop.wait(.1)
            except Exception:
                self.model_status.update(state='failed')
                self._event('not_ready')
            finally:
                self.available = False

        self.thread = threading.Thread(target=loop, name='meettrace-models', daemon=False)
        self.thread.start()

    def close(self):
        self.stop.set()
        if self.thread is not None:
            self.thread.join(timeout=15)
            if self.thread.is_alive():
                raise RuntimeError('Model supervisor did not stop within its bound.')
