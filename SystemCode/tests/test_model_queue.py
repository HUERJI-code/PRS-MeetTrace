"""Offline durable queue and real subprocess lifecycle regression tests.

The private subprocess fixture uses declared synthetic adapters, never a model,
GPU or paid provider. Real model smoke acceptance is a separate local check.
"""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import io
import json
import logging
import os
from pathlib import Path
import signal
import subprocess
import sys
import threading
import time

import pytest
from fastapi.testclient import TestClient
from meettrace_backend import create_app
from meettrace_backend.settings import RuntimeSettings
from meettrace_backend.persistence import Database, Repository, FileStore, Conflict
from meettrace_backend.audio.runner import AudioRunner, process_stamp
from meettrace_backend.audio.process import WindowsJob
from meettrace_backend.pipeline import Pipeline, Services, Versions
from meettrace_backend.pipeline.demo import mock_services, synthetic_wav
from meettrace_backend.processing.config import ModelServiceConfig
from meettrace_backend.processing.queue import ModelQueue, ACTIVE, LOCK
from meettrace_backend.processing.runner import ModelRunner
from meettrace_backend.processing.process import cleanup_gpu_lease, observe_gpu_lease, malformed_gpu_lease


@pytest.fixture
def prepared(tmp_path):
    db = Database(tmp_path / 'runtime.sqlite3'); repo = Repository(db)
    files = FileStore(tmp_path / 'meetings', repo)
    mid, _ = files.create_uploaded('Synthetic queue test', 'test.wav', io.BytesIO(synthetic_wav()))
    audio = AudioRunner(repo, files, logging.getLogger('queue.tests'))
    assert audio.run_one()
    try:
        yield mid, db, repo, files, audio
    finally:
        audio.close(); db.close()


def fixture_services(db=None, mode='complete'):
    base = mock_services()
    versions = Versions(**{key: 'fixture-' + key for key in Versions.model_fields})
    def wrap(name):
        def call(*args):
            if name == 'vad' and db is not None:
                with db.transaction() as c:
                    c.execute("INSERT INTO metadata VALUES('vad_calls','1') ON CONFLICT(key) DO UPDATE SET value=CAST(CAST(value AS INTEGER)+1 AS TEXT)")
            if name == 'asr' and mode == 'hang':
                with db.transaction() as c:
                    c.execute("INSERT OR REPLACE INTO metadata VALUES('fixture_entered','1')")
                if os.name != 'nt':
                    signal.signal(signal.SIGTERM, signal.SIG_IGN)
                while True:
                    time.sleep(.1)
            value = getattr(base, name)(*args)
            updates = {'model_version': versions.asr if name == 'alignment' else getattr(versions, name)}
            if name == 'alignment':
                updates['alignment_version'] = versions.alignment
            return value.model_copy(update=updates)
        return call
    return Services(versions=versions, **{key: wrap(key) for key in ('vad','asr','alignment','speaker','transcript')}, summary=None)


def wait_until(test, timeout=12):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = test()
        if result:
            return result
        time.sleep(.03)
    raise AssertionError('Bounded wait expired.')


def spawn_fixture(mode):
    def spawn(arguments):
        env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / 'backend'))
        process = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), '--fixture-worker', mode, *arguments],
                                   env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE if arguments[0] == '--probe' else subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
        return process, WindowsJob(process, None, active_process_limit=8)
    return spawn


def fixture_worker(mode, args):
    if mode.startswith('actual-'):
        from meettrace_backend.processing import services
        from meettrace_backend.processing.worker import main
        fixture_db = Database(Path(args[4]))
        services.create_model_services = lambda config, context: fixture_services(fixture_db)
        services.close_model_services = lambda services: None
        def noisy_probe(config, context):
            print('third-party noise ' * 10000)
            return Versions(**{key:'fixture-'+key for key in Versions.model_fields})
        services.preflight = noisy_probe
        try:
            raise SystemExit(main(args))
        finally:
            fixture_db.close()
    from meettrace_backend.processing.worker import parent_guard
    parent_guard(int(args[2]))
    config = ModelServiceConfig.from_dict(json.loads(args[1]))
    db = Database(Path(args[4])); repo = Repository(db)
    token, storage, mid = args[5:8]
    while True:
        with db.transaction() as c:
            row = c.execute('SELECT * FROM model_workers WHERE token=?', (token,)).fetchone()
            if row['launch_allowed']:
                c.execute('UPDATE model_workers SET pid=?,stamp=? WHERE token=?', (os.getpid(), process_stamp(os.getpid()), token))
                c.execute('UPDATE model_queue SET child_pid=?,child_stamp=? WHERE token=?', (os.getpid(), process_stamp(os.getpid()), token))
                break
        time.sleep(.02)
    files = object.__new__(FileStore); files.root = Path(storage); files.repository = repo; files.db = db
    audio = object.__new__(AudioRunner); audio.repository = repo; audio.files = files; audio.db = db
    audio.logger = logging.getLogger('fixture')
    if mode == 'gpu-hang':
        config.gpu_lease_directory.mkdir(parents=True, exist_ok=True)
        (config.gpu_lease_directory / 'cuda0.lock').write_text(json.dumps(dict(
            schema='meettrace-gpu-lease-v1',pid=os.getpid(),token='b'*32,created_unix=time.time())), encoding='utf8')
        mode = 'hang'
    try:
        Pipeline(repo, audio, fixture_services(db, mode), timeout=config.job_timeout, max_timeout=21600).run(mid, request_key='http-initial')
    finally:
        db.close()


def configured(prepared, timeout=30):
    _, _, repo, files, _ = prepared
    return ModelServiceConfig(enabled=True, job_timeout=timeout, gpu_lease_directory=files.root / 'leases')


def runner_for(prepared, mode='complete', timeout=30):
    _, _, repo, files, _ = prepared
    runner = ModelRunner(repo, files, logging.getLogger('model.tests'), configured(prepared, timeout), _spawn=spawn_fixture(mode))
    runner.available = True
    return runner


def test_pipeline_explicit_real_bound_and_no_summary_preserves_transcript(prepared):
    mid, db, repo, files, audio = prepared
    services = fixture_services()
    with pytest.raises(ValueError):
        Pipeline(repo, audio, services, timeout=1800)
    with pytest.raises(ValueError):
        Pipeline(repo, audio, services, timeout=float('inf'), max_timeout=21600)
    status = Pipeline(repo, audio, services, timeout=1800, max_timeout=21600).run(mid)
    assert status.status == 'partial_success' and status.error.code == 'summary_failed'
    assert status.error.details == {'reason': 'summary_not_configured'}
    assert repo.get_result(mid, 'transcript').segments and repo.get_result(mid, 'summary') is None


def test_queue_two_connections_single_claim_and_terminal_not_retried(prepared):
    mid, db, repo, files, audio = prepared
    other = Database(db.path)
    try:
        queues = [ModelQueue(repo), ModelQueue(Repository(other))]
        with ThreadPoolExecutor(2) as pool:
            claims = list(pool.map(lambda q: q.claim(), queues))
        assert sum(job is not None for job in claims) == 1
        job = next(job for job in claims if job)
        queues[0].finish(job, 'timeout')
        assert repo.get_status(mid).error.details == {'reason':'processing_timeout'}
        assert queues[0].claim() is None and queues[1].claim() is None
    finally:
        other.close()


def test_queue_skips_demo_and_known_failed_jobs(prepared):
    mid, db, repo, files, audio = prepared
    demo, _ = files.create_uploaded('Demo', 'demo.wav', io.BytesIO(synthetic_wav()), _demo_generator='synthetic-pcm-demo-v1')
    assert audio.run_one()
    failed, _ = files.create_uploaded('Failed', 'failed.wav', io.BytesIO(synthetic_wav()))
    assert audio.run_one()
    Pipeline(repo, audio, fixture_services(mode='complete')).run(failed)
    q = ModelQueue(repo)
    assert q.claim()['meeting_id'] == mid
    with db.read() as c:
        assert {row[0] for row in c.execute('SELECT meeting_id FROM model_queue')} == {mid}
    q.cancel(mid)
    job = dict(db.connection.execute('SELECT * FROM model_queue WHERE meeting_id=?',(mid,)).fetchone())
    q.finish(job, 'cancelled')
    assert q.claim() is None


def test_subprocess_pipeline_publishes_once_and_no_fake_summary(prepared):
    mid, db, repo, files, audio = prepared
    runner = runner_for(prepared)
    assert runner.run_one()
    assert repo.get_status(mid).status == 'partial_success'
    assert repo.get_result(mid, 'transcript').transcript_revision == 1
    assert repo.get_result(mid, 'summary') is None
    assert not runner.run_one()


def test_production_worker_entrypoint_and_bounded_probe_protocol(prepared, monkeypatch):
    from meettrace_backend.processing import process
    mid, db, repo, files, audio = prepared
    monkeypatch.setattr(process, 'spawn', spawn_fixture('actual-probe'))
    assert process.probe(configured(prepared), threading.Event(), db, timeout=10)
    assert db.connection.execute('SELECT count(*) FROM model_workers').fetchone()[0] == 0
    runner = runner_for(prepared, 'actual-run')
    assert runner.run_one()
    assert repo.get_result(mid, 'transcript').segments
    assert repo.get_status(mid).error.details == {'reason':'summary_not_configured'}


def test_http_upload_auto_processes_exports_and_restart_keeps_saved_transcript(tmp_path, monkeypatch):
    import meettrace_backend.processing.runner as module
    static = {name:True for name in ('processing_ready','asr_ready','alignment_ready','vad_ready','speaker_ready','transcript_ready')}
    static.update(summary_ready=False, detail='Offline test fixture runtime.')
    monkeypatch.setattr(module, 'inspect_model_readiness', lambda config: dict(static))
    monkeypatch.setattr(module, 'prepare_model_bundle', lambda *args: None)
    real_runner = module.ModelRunner
    class FixtureRunner(real_runner):
        def __init__(self, repository, files, logger, config):
            super().__init__(repository, files, logger, config, _probe=lambda *args:True, _spawn=spawn_fixture('actual-run'))
    monkeypatch.setattr(module, 'ModelRunner', FixtureRunner)
    settings = RuntimeSettings(database_path=tmp_path/'http.sqlite3', storage_path=tmp_path/'http-storage')
    config = ModelServiceConfig(enabled=True, gpu_lease_directory=tmp_path/'leases')
    with TestClient(create_app(settings, model_config=config)) as client:
        wait_until(lambda: client.get('/api/v1/health').json()['processing_ready'])
        response = client.post('/api/v1/meetings', files={'file':('synthetic.wav', synthetic_wav(), 'audio/wav')})
        assert response.status_code == 202
        mid = response.json()['meeting_id']
        wait_until(lambda: client.get('/api/v1/meetings/'+mid+'/status').json()['status'] == 'partial_success')
        detail = client.get('/api/v1/meetings/'+mid).json()
        assert detail['audio']['is_demo'] is False and detail['transcript']['segments']
        assert detail['summary'] is None
        assert client.post('/api/v1/meetings/'+mid+'/summary/retry', json={'transcript_revision':1}).status_code == 409
        exported = client.get('/api/v1/meetings/'+mid+'/export?format=json&transcript_revision=1')
        assert exported.status_code == 200
        assert client.get(exported.json()['download_url']).status_code == 200
        before = detail['transcript']
    with TestClient(create_app(settings)) as client:
        assert client.get('/api/v1/meetings/'+mid+'/transcript').json() == before
        assert client.get('/api/v1/health').json()['processing_ready'] is False


def test_active_cancel_cross_connection_waits_for_real_child_exit(prepared):
    mid, db, repo, files, audio = prepared
    runner = runner_for(prepared, 'hang')
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(runner.run_one)
        wait_until(lambda: db.connection.execute("SELECT 1 FROM metadata WHERE key='fixture_entered'").fetchone())
        with db.read() as c:
            child = dict(c.execute('SELECT * FROM model_workers').fetchone())
        other = Database(db.path)
        try:
            status = ModelQueue(Repository(other)).cancel(mid)
            assert status.status == 'processing'  # no phantom terminal before kill
        finally:
            other.close()
        assert future.result(timeout=10)
    status = repo.get_status(mid)
    assert status.status == 'failed' and status.error.details == {'reason':'processing_cancelled'}
    assert process_stamp(child['pid']) != child['stamp']
    assert not runner.run_one()


def test_subprocess_hard_timeout_terminal_and_shutdown_resumes_checkpoint(prepared):
    mid, db, repo, files, audio = prepared
    runner = runner_for(prepared, 'hang', timeout=3)
    started = time.monotonic()
    assert runner.run_one()
    assert time.monotonic() - started < 10
    status = repo.get_status(mid)
    assert status.status == 'failed' and status.error.details == {'reason':'processing_timeout'}
    assert not runner.run_one()


def test_shutdown_requeues_and_resumes_same_checkpoint(prepared):
    mid, db, repo, files, audio = prepared
    runner = runner_for(prepared, 'hang')
    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(runner.run_one)
        wait_until(lambda: db.connection.execute("SELECT 1 FROM metadata WHERE key='fixture_entered'").fetchone())
        runner.stop.set()
        assert future.result(timeout=10)
    assert repo.get_status(mid).status == 'queued'
    resumed = runner_for(prepared)
    assert resumed.run_one()
    assert repo.get_status(mid).status == 'partial_success'
    assert db.connection.execute("SELECT value FROM metadata WHERE key='vad_calls'").fetchone()[0] == '1'
    assert db.connection.execute('SELECT count(*) FROM pipeline_jobs').fetchone()[0] == 1


def test_supervisor_process_death_recovers_actual_child_and_its_gpu_lease(prepared):
    mid, db, repo, files, audio = prepared
    env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1] / 'backend'))
    owner = subprocess.Popen([sys.executable, str(Path(__file__).resolve()), '--fixture-owner', str(db.path), str(files.root)],
                             env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
    owner_pid = None
    try:
        wait_until(lambda: db.connection.execute("SELECT 1 FROM metadata WHERE key='fixture_entered'").fetchone())
        with db.read() as c:
            job = dict(c.execute('SELECT * FROM model_queue').fetchone())
            child = dict(c.execute('SELECT * FROM model_workers').fetchone())
        owner_pid = job['owner_pid']
        os.kill(owner_pid, signal.SIGTERM if os.name == 'nt' else signal.SIGKILL)
        owner.wait(timeout=8)
        wait_until(lambda: process_stamp(child['pid']) is None, timeout=8)
        assert (files.root / 'leases' / 'cuda0.lock').exists()
        resumed = runner_for(prepared)
        assert resumed.run_one()
        assert not (files.root / 'leases' / 'cuda0.lock').exists()
        assert repo.get_status(mid).status == 'partial_success'
        assert db.connection.execute("SELECT value FROM metadata WHERE key='vad_calls'").fetchone()[0] == '1'
    finally:
        if owner_pid is not None and process_stamp(owner_pid) is not None:
            os.kill(owner_pid, signal.SIGTERM if os.name == 'nt' else signal.SIGKILL)
        if owner.poll() is None:
            owner.kill()
        owner.wait(timeout=8)


def test_queued_cancel_and_missing_disabled_http(prepared):
    mid, db, repo, files, audio = prepared
    q = ModelQueue(repo)
    assert q.cancel(mid).error.details == {'reason':'processing_cancelled'}
    assert q.claim() is None
    settings = RuntimeSettings(database_path=db.path, storage_path=files.root)
    with TestClient(create_app(settings, _audio_enabled=False)) as client:
        assert client.post('/api/v1/meetings/missing/cancel').status_code == 404
        assert client.post('/api/v1/meetings/'+mid+'/cancel').status_code == 409
        assert client.post('/api/v1/meetings/'+mid+'/cancel?x=1').status_code == 422


def test_exact_dead_owned_gpu_lease_cleanup_and_external_lock_preserved(prepared):
    _, db, repo, files, audio = prepared
    directory = files.root / 'leases'; directory.mkdir()
    token = 'fixture-worker'; dead_pid = 2147483000
    with db.transaction() as c:
        c.execute('INSERT INTO model_workers(token,pid,stamp,owner_pid,owner_stamp,started_unix) VALUES(?,?,?,?,?,?)',
                  (token, dead_pid, 'dead-identity', os.getpid(), process_stamp(os.getpid()), time.time()-1))
    path = directory / 'cuda0.lock'
    value = dict(schema='meettrace-gpu-lease-v1', pid=dead_pid, token='a'*32, created_unix=time.time())
    path.write_text(json.dumps(value), encoding='utf8')
    observe_gpu_lease(db, directory, token)
    cleanup_gpu_lease(db, directory, token)
    assert not path.exists()
    path.write_text('{}', encoding='utf8')
    assert malformed_gpu_lease(directory)
    cleanup_gpu_lease(db, directory, 'not-our-worker')
    assert path.read_text() == '{}'


def test_gpu_lease_cleanup_accepts_unsigned_64_bit_file_identity(prepared, monkeypatch):
    # Windows reports volume serials above SQLite's signed INTEGER range.
    _, db, repo, files, audio = prepared
    directory = files.root / 'leases'; directory.mkdir()
    token = 'fixture-worker'; dead_pid = 2147483000
    with db.transaction() as c:
        c.execute('INSERT INTO model_workers(token,pid,stamp,owner_pid,owner_stamp,started_unix) VALUES(?,?,?,?,?,?)',
                  (token, dead_pid, 'dead-identity', os.getpid(), process_stamp(os.getpid()), time.time()-1))
    path = directory / 'cuda0.lock'
    path.write_text(json.dumps(dict(schema='meettrace-gpu-lease-v1', pid=dead_pid, token='a'*32,
                                    created_unix=time.time())), encoding='utf8')
    real_stat = Path.stat

    def large_identity(self, *args, **kwargs):
        value = real_stat(self, *args, **kwargs)
        if self.name != 'cuda0.lock' or not kwargs.get('follow_symlinks', True):
            return value
        fields = list(value[:10]); fields[1], fields[2] = (1 << 64) - 5, 17298341712486068608
        return os.stat_result(fields)

    monkeypatch.setattr(Path, 'stat', large_identity)
    cleanup_gpu_lease(db, directory, token)
    assert not path.exists()
    with db.read() as c:
        assert c.execute('SELECT COUNT(*) FROM model_workers WHERE token=?', (token,)).fetchone()[0] == 0


def test_failed_model_process_job_setup_preserves_failure_with_devnull_stdout(monkeypatch):
    from meettrace_backend.processing import process
    class Child:
        stdout = None
        killed = False
        waited = False
        def kill(self):
            self.killed = True
        def wait(self, *, timeout):
            assert timeout == 3
            self.waited = True
    child = Child()
    monkeypatch.setattr(process.subprocess, 'Popen', lambda *args, **kwargs: child)
    def failed_job(*args, **kwargs):
        raise RuntimeError('Job setup failed.')
    monkeypatch.setattr(process, 'WindowsJob', failed_job)
    with pytest.raises(RuntimeError, match='Job setup failed'):
        process.spawn(['--run'])
    assert child.killed and child.waited


if __name__ == '__main__' and sys.argv[1] == '--fixture-worker':
    fixture_worker(sys.argv[2], sys.argv[3:])
elif __name__ == '__main__' and sys.argv[1] == '--fixture-owner':
    _db = Database(Path(sys.argv[2])); _repo = Repository(_db)
    _files = object.__new__(FileStore); _files.root = Path(sys.argv[3]); _files.db = _db; _files.repository = _repo
    _config = ModelServiceConfig(enabled=True, gpu_lease_directory=_files.root / 'leases')
    _runner = ModelRunner(_repo, _files, logging.getLogger('owner'), _config, _spawn=spawn_fixture('gpu-hang'))
    _runner.available = True
    _runner.run_one()
