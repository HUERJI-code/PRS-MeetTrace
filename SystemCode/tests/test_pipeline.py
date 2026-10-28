"""Behavioral adapter, publication, recovery and explicit-demo regressions."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import io
import json
import logging
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import threading
import time
from urllib.request import urlopen, Request
from urllib.error import HTTPError, URLError
import socket
import pytest
from meettrace_backend.persistence import Database, Repository, FileStore, Conflict, PersistenceError
from meettrace_backend.persistence.database import MIGRATIONS
from meettrace_backend.audio.runner import AudioRunner
from meettrace_backend.pipeline import Pipeline, Versions
from meettrace_backend.pipeline.demo import mock_services, synthetic_wav
from meettrace_contracts import TranscriptResult, WordTimeline


@pytest.fixture
def prepared(tmp_path):
    db = Database(tmp_path / 'runtime.sqlite3'); repo = Repository(db)
    files = FileStore(tmp_path / 'meetings', repo)
    mid, _ = files.create_uploaded('[MOCK] Test', 'synthetic.wav', io.BytesIO(synthetic_wav()), _demo_generator='synthetic-pcm-demo-v1')
    runner = AudioRunner(repo, files, logging.getLogger('pipeline.tests'))
    assert runner.run_one() and repo.get_status(mid).stage == 'vad'
    try:
        yield mid, db, repo, files, runner
    finally:
        runner.close(); db.close()


def counts(db):
    return dict(db.connection.execute('SELECT kind,count(*) FROM results GROUP BY kind').fetchall())


def counted(services, calls):
    def wrap(name):
        def call(*args):
            calls.append(name)
            return getattr(services, name)(*args)
        return call
    return replace(services, **{name: wrap(name) for name in Versions.model_fields})


def test_order_versions_bundle_and_completed_idempotency(prepared):
    mid, db, repo, files, runner = prepared
    calls = []; services = counted(mock_services(), calls)
    pipeline = Pipeline(repo, runner, services)
    assert pipeline.run(mid).status == 'completed'
    assert calls == ['vad', 'asr', 'alignment', 'speaker', 'transcript', 'summary']
    assert repo.get_meeting(mid)['audio'].is_demo
    assert counts(db) == dict(vad=1, words=1, speaker=1, transcript=1, summary=1)
    job = db.connection.execute('SELECT * FROM pipeline_jobs').fetchone()
    assert json.loads(job['versions_json']) == services.versions.model_dump()
    assert repo.get_result(mid, 'words').transcript_revision == repo.get_result(mid, 'transcript').transcript_revision == 1
    assert pipeline.run(mid).status == 'completed' and len(calls) == 6


def test_native_asr_version_cannot_reuse_legacy_pipeline_checkpoint(prepared):
    from meettrace_asr.config import Config
    from meettrace_asr.native import NativeRuntime, NativeWhisperAsrService
    from meettrace_asr.runtime import WhisperAsrService
    from meettrace_backend.pipeline.store import Store
    mid, db, repo, files, runner = prepared
    native_runtime = NativeRuntime.__new__(NativeRuntime)
    native_runtime.config = Config()
    old, new = WhisperAsrService(native_runtime), NativeWhisperAsrService(native_runtime)
    versions = Versions(**{name: 'test-v1' for name in Versions.model_fields}).model_copy(update={'asr':old.version})
    store = Store(repo)
    job, token = store.claim(mid, 'same-request', 'full', 'same-audio', versions.model_dump_json())
    try:
        store.abandon(job, token)
    finally:
        store.release_local(token)
    changed = versions.model_copy(update={'asr':new.version})
    with pytest.raises(Conflict):
        store.claim(mid, 'same-request', 'full', 'same-audio', changed.model_dump_json())


def test_silence_skips_models_and_summary(prepared):
    mid, db, repo, files, runner = prepared
    calls = []
    assert Pipeline(repo, runner, counted(mock_services('silence'), calls)).run(mid).status == 'completed'
    assert calls == ['vad']
    assert not repo.get_result(mid, 'vad').intervals
    assert not repo.get_result(mid, 'words').words
    assert not repo.get_result(mid, 'speaker').speakers
    assert not repo.get_result(mid, 'transcript').segments
    summary = repo.get_result(mid, 'summary')
    assert not summary.key_points and not summary.decisions and not summary.action_items


def test_summary_failure_retry_only_summary_and_exact_idempotency(prepared):
    mid, db, repo, files, runner = prepared
    calls = []; services = counted(mock_services('summary-failure'), calls)
    status = Pipeline(repo, runner, services).run(mid)
    assert (status.status, status.stage, status.summary_status) == ('partial_success', 'summary', 'failed')
    before = repo.get_result(mid, 'transcript').model_dump_json(); before_counts = counts(db)
    assert repo.get_result(mid, 'summary') is None
    with pytest.raises(Conflict):
        Pipeline(repo, runner, services).run(mid)
    calls.clear()
    retry = Pipeline(repo, runner, counted(mock_services(), calls))
    with pytest.raises(Conflict): retry.retry_summary(mid, 2, request_key='wrong')
    assert retry.retry_summary(mid, 1, request_key='retry-1').status == 'completed'
    assert calls == ['summary']
    assert retry.retry_summary(mid, 1, request_key='retry-1').status == 'completed'
    assert calls == ['summary'] and repo.get_result(mid, 'transcript').model_dump_json() == before
    assert counts(db) == dict(before_counts, summary=1)


def test_failed_stage_resume_checkpoints_without_word_revision_drift(prepared):
    mid, db, repo, files, runner = prepared
    base = mock_services(); calls = []
    def fail(*args):
        calls.append('speaker'); raise RuntimeError('SECRET path body')
    services = replace(counted(base, calls), speaker=fail)
    status = Pipeline(repo, runner, services).run(mid)
    assert status.stage == 'speaker' and status.status == 'failed'
    assert 'SECRET' not in status.model_dump_json() and counts(db) == {}
    assert db.connection.execute("SELECT count(*) FROM pipeline_checkpoints WHERE stage='alignment'").fetchone()[0] == 1
    calls.clear()
    assert Pipeline(repo, runner, counted(base, calls)).run(mid).status == 'completed'
    assert calls == ['speaker', 'transcript', 'summary']
    assert repo.get_result(mid, 'words').transcript_revision == 1


@pytest.mark.parametrize('stage, mutation', [
    ('vad', {'meeting_id': 'other'}), ('vad', {'duration_sec': 3.0}),
    ('vad', {'model_version': 'mock-wrong-v1'}),
    ('asr', {'words': [{'word_id': 'duplicate', 'text': 'one'}, {'word_id': 'duplicate', 'text': 'two'}]}),
    ('alignment', {'transcript_revision': 2}), ('alignment', {'alignment_version': 'wrong'}),
    ('transcript', {'transcript_revision': 2}), ('summary', {'summary_revision': 2}),
    ('summary', {'transcript_revision': 2}),
    ('summary', {'key_points': [{'item_id': 'bad', 'text': 'mock', 'source_segment_ids': ['missing']}]}),
])
def test_invalid_or_mismatched_adapter_outputs_fail_safely(prepared, stage, mutation):
    mid, db, repo, files, runner = prepared
    base = mock_services(); original = getattr(base, stage)
    def changed(*args):
        result = original(*args)
        # model_copy can bypass validation; the runner must not trust instances.
        return result.model_copy(update=mutation)
    status = Pipeline(repo, runner, replace(base, **{stage: changed})).run(mid)
    assert status.status == ('partial_success' if stage == 'summary' else 'failed')
    assert status.error.code == ('summary_failed' if stage == 'summary' else 'processing_failed')
    assert repo.get_result(mid, 'summary') is None
    assert (repo.get_result(mid, 'transcript') is not None) == (stage == 'summary')


def test_merge_preserves_partial_alignment_and_rejects_fabricated_times(prepared):
    mid, db, repo, files, runner = prepared
    base = mock_services()
    def alignment(*args):
        result = base.alignment(*args); data = result.model_dump()
        data['words'][1].update(start_sec=None, end_sec=None, alignment_status='failed')
        return WordTimeline.model_validate(data)
    def merge(recording, words, speakers, revision, context):
        return TranscriptResult(meeting_id=mid, duration_sec=recording.duration_sec, model_version=base.versions.transcript,
            transcript_revision=revision, speakers=speakers.speakers, segments=[
                dict(segment_id='s' + str(i), speaker_id='demo_speaker_1', needs_review=w.alignment_status == 'failed',
                    **{k: v for k, v in w.model_dump().items() if k != 'word_id'}) for i, w in enumerate(words.words)])
    pipeline = Pipeline(repo, runner, replace(base, alignment=alignment, transcript=merge))
    assert pipeline.run(mid).status == 'completed'
    transcript = repo.get_result(mid, 'transcript')
    assert transcript.segments[0].start_sec is not None and transcript.segments[1].start_sec is None
    def moved(*args):
        result = merge(*args); data = result.model_dump(); data['segments'][0]['start_sec'] += .01
        return TranscriptResult.model_validate(data)
    assert Pipeline(repo, runner, replace(base, alignment=alignment, transcript=moved)).run(mid, request_key='moved').status == 'failed'
    assert repo.get_result(mid, 'transcript').transcript_revision == 1


def test_independent_connections_cannot_double_process_or_hold_write_lock(prepared):
    mid, db, repo, files, runner = prepared
    other = Database(db.path); second_repo = Repository(other)
    second_runner = AudioRunner(second_repo, FileStore(files.root, second_repo), logging.getLogger('pipeline.test.second'))
    entered = threading.Event(); release = threading.Event(); base = mock_services(); calls = []
    def wait_vad(*args):
        entered.set(); assert release.wait(10); return base.vad(*args)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(Pipeline(repo, runner, replace(base, vad=wait_vad)).run, mid)
            assert entered.wait(10)
            with other.transaction() as c:
                c.execute("INSERT INTO metadata VALUES('parallel-write','works')")
            with pytest.raises(Conflict): Pipeline(second_repo, second_runner, counted(base, calls)).run(mid)
            assert not calls
            release.set(); assert future.result(10).status == 'completed'
    finally:
        release.set(); second_runner.close(); other.close()


def test_stale_summary_cannot_publish_and_owner_releases_for_other_process(prepared):
    mid, db, repo, files, runner = prepared
    Pipeline(repo, runner, mock_services('summary-failure')).run(mid)
    original = repo.get_result(mid, 'transcript')
    entered = threading.Event(); release = threading.Event(); base = mock_services()
    def wait_summary(*args):
        entered.set(); assert release.wait(10); return base.summary(*args)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(Pipeline(repo, runner, replace(base, summary=wait_summary)).retry_summary,
                mid, 1, request_key='old-retry')
            assert entered.wait(10)
            repo.save_result('transcript', original.model_copy(update={'transcript_revision': 2}), expected_transcript=1, expected_summary=None)
            release.set()
            with pytest.raises(Conflict): future.result(10)
        assert repo.get_status(mid).transcript_revision == 2
        assert repo.get_result(mid, 'summary') is None
        old_job = db.connection.execute("SELECT * FROM pipeline_jobs WHERE request_key='old-retry'").fetchone()
        assert old_job['state'] == 'paused'
        assert old_job['token'] is None and old_job['owner_pid'] is None and old_job['owner_stamp'] is None
        assert Pipeline(repo, runner, base).retry_summary(mid, 2, request_key='new-retry').status == 'completed'
        assert repo.get_result(mid, 'transcript', 1) == original
    finally:
        release.set()


def test_replacement_invalidates_summary_preserves_history_and_uses_next_numbers(prepared):
    mid, db, repo, files, runner = prepared
    Pipeline(repo, runner, mock_services()).run(mid)
    old_summary = repo.get_result(mid, 'summary')
    status = Pipeline(repo, runner, mock_services('summary-failure')).run(mid, request_key='replacement')
    assert status.transcript_revision == 2 and status.summary_revision is None and status.status == 'partial_success'
    assert repo.get_result(mid, 'summary', 1) == old_summary
    assert Pipeline(repo, runner, mock_services()).retry_summary(mid, 2, request_key='retry-2').summary_revision == 2
    assert repo.get_result(mid, 'words').transcript_revision == 2


def test_cancelled_callback_cannot_publish_and_resume_retains_earned_stages(prepared):
    mid, db, repo, files, runner = prepared
    stop = threading.Event(); base = mock_services(); calls = []
    def cancelled(*args):
        result = base.alignment(*args); stop.set(); return result
    status = Pipeline(repo, runner, replace(base, alignment=cancelled), stop=stop).run(mid)
    assert status.status == 'queued' and not counts(db)
    assert Pipeline(repo, runner, counted(base, calls)).run(mid).status == 'completed'
    assert calls == ['alignment', 'speaker', 'transcript', 'summary']


def test_deadline_expires_without_stop_event_and_discards_late_callback(prepared):
    mid, db, repo, files, runner = prepared
    base = mock_services(); stop = threading.Event(); called = []
    def late(*args):
        called.append('asr')
        result = base.asr(*args)
        context = args[-1]
        time.sleep(max(0, context.deadline - time.monotonic()) + .02)
        return result
    status = Pipeline(repo, runner, replace(base, asr=late), timeout=1.0, stop=stop).run(mid)
    assert called == ['asr'] and not stop.is_set() and status.status == 'queued'
    assert not counts(db)
    assert not db.connection.execute("SELECT 1 FROM pipeline_checkpoints WHERE stage='asr'").fetchall()
    assert Pipeline(repo, runner, base).run(mid).status == 'completed'


@pytest.mark.parametrize('stage', ['alignment', 'transcript'])
def test_cross_object_failure_is_not_a_reusable_checkpoint(prepared, stage):
    mid, db, repo, files, runner = prepared
    base = mock_services()
    def wrong(*args):
        result = getattr(base, stage)(*args); data = result.model_dump()
        if stage == 'alignment': data['words'][0]['text'] = 'invented'
        else: data['segments'][0]['start_sec'] += .01
        return type(result).model_validate(data)
    assert Pipeline(repo, runner, replace(base, **{stage: wrong})).run(mid).status == 'failed'
    assert not db.connection.execute('SELECT 1 FROM pipeline_checkpoints WHERE stage=?', (stage,)).fetchall()
    assert Pipeline(repo, runner, base).run(mid).status == 'completed'


def test_pipeline_logs_only_fixed_stage_outcomes_and_generated_job_id(prepared):
    mid, db, repo, files, runner = prepared
    output = io.StringIO(); handler = logging.StreamHandler(output)
    logger = logging.Logger('test.safe.pipeline', logging.INFO); logger.addHandler(handler)
    runner.logger = logger
    base = mock_services()
    def secret(*args): raise RuntimeError('SECRET body /private/path')
    assert Pipeline(repo, runner, replace(base, asr=secret)).run(mid).status == 'failed'
    text = output.getvalue()
    assert 'SECRET' not in text and '/private/path' not in text and '[MOCK]' not in text
    events = [json.loads(line) for line in text.splitlines()]
    assert all(set(event) == {'event', 'job_id', 'stage', 'outcome'} for event in events)
    assert events[0]['stage'] == 'vad' and events[-1]['outcome'] == 'failed'


def test_publication_bundle_rolls_back_all_current_results(prepared):
    mid, db, repo, files, runner = prepared
    with db.transaction() as c:
        c.execute("CREATE TRIGGER reject_transcript BEFORE INSERT ON results WHEN NEW.kind='transcript' BEGIN SELECT RAISE(FAIL,'SECRET'); END")
    status = Pipeline(repo, runner, mock_services()).run(mid)
    assert status.status == 'failed' and counts(db) == {}
    assert 'SECRET' not in status.model_dump_json()
    with db.transaction() as c: c.execute('DROP TRIGGER reject_transcript')
    assert Pipeline(repo, runner, mock_services()).run(mid).status == 'completed'


def test_normal_upload_in_demo_database_never_becomes_mock(prepared):
    mid, db, repo, files, runner = prepared
    real_mid, _ = files.create_uploaded('Real upload', 'real.wav', io.BytesIO(synthetic_wav()))
    assert runner.run_one()
    assert not repo.get_meeting(real_mid)['audio'].is_demo
    with pytest.raises(Conflict): Pipeline(repo, runner, mock_services()).run(real_mid)
    assert repo.get_status(real_mid).stage == 'vad' and repo.get_result(real_mid, 'transcript') is None


def test_checkpoint_restart_recovery_and_configuration_binding(prepared):
    mid, db, repo, files, runner = prepared
    base = mock_services('processing-failure')
    assert Pipeline(repo, runner, base).run(mid).status == 'failed'
    path, root = db.path, files.root
    db.close()
    reopened = Database(path); fresh = Repository(reopened)
    audio = AudioRunner(fresh, FileStore(root, fresh), logging.getLogger('restart'))
    try:
        changed = replace(mock_services(), versions=base.versions.model_copy(update={'vad': 'mock-vad-v2'}))
        with pytest.raises(Conflict): Pipeline(fresh, audio, changed).run(mid)
        # Simulate process death while the existing private checkpoint is retained.
        with reopened.transaction() as c:
            c.execute("UPDATE pipeline_jobs SET state='processing',token='dead',owner_pid=2147483647,owner_stamp='dead'")
        calls = []
        assert Pipeline(fresh, audio, counted(mock_services(), calls)).run(mid).status == 'completed'
        assert calls == ['asr', 'alignment', 'speaker', 'transcript', 'summary']
    finally:
        audio.close(); reopened.close()


def test_demo_provenance_registration_rolls_back_with_original(prepared):
    mid, db, repo, files, runner = prepared
    before = db.connection.execute('SELECT count(*) FROM demo_provenance').fetchone()[0]
    with pytest.raises(ValueError): files.create_uploaded('Bad', 'bad.wav', io.BytesIO(b''), _demo_generator='synthetic-pcm-demo-v1')
    assert db.connection.execute('SELECT count(*) FROM demo_provenance').fetchone()[0] == before
    assert db.connection.execute('SELECT count(*) FROM meetings').fetchone()[0] == 1


def test_schema_v2_upgrade_and_failed_v3_rollback(prepared, monkeypatch):
    mid, db, repo, files, runner = prepared
    # Preserve genuine v2 prepared pointers and existing public result history.
    transcript = TranscriptResult(meeting_id=mid, duration_sec=2.0, model_version='legacy', transcript_revision=1, speakers=[], segments=[])
    repo.save_result('transcript', transcript, expected_transcript=None, expected_summary=None)
    queued, _ = files.create_uploaded('Queued', 'queued.wav', io.BytesIO(synthetic_wav()))
    with db.transaction() as c:
        c.execute('DROP TABLE summary_calls'); c.execute('DROP TABLE summary_tasks')
        c.execute('DROP TABLE model_gpu_leases'); c.execute('DROP TABLE model_workers'); c.execute('DROP TABLE model_queue')
        c.execute('DROP TABLE pipeline_checkpoints'); c.execute('DROP TABLE pipeline_jobs'); c.execute('DROP TABLE demo_provenance')
        c.execute('PRAGMA user_version=2')
    path = db.path; db.close()
    original = MIGRATIONS[3]
    monkeypatch.setitem(MIGRATIONS, 3, original + ('INVALID SQL',))
    with pytest.raises(PersistenceError): Database(path)
    with sqlite3.connect(path) as c:
        assert c.execute('PRAGMA user_version').fetchone()[0] == 2
        assert not c.execute("SELECT name FROM sqlite_master WHERE name='pipeline_jobs'").fetchall()
        assert c.execute('SELECT count(*) FROM normalized_audio').fetchone()[0] == 1
    monkeypatch.setitem(MIGRATIONS, 3, original)
    upgraded = Database(path)
    try:
        fresh = Repository(upgraded)
        assert upgraded.ready() and fresh.get_result(mid, 'transcript', 1) == transcript
        assert fresh.get_meeting(queued)['audio'] is None and fresh.get_status(queued).status == 'queued'
        assert upgraded.connection.execute('SELECT count(*) FROM normalized_audio').fetchone()[0] == 1
    finally: upgraded.close()


@pytest.mark.parametrize('value', ['../bad', 'NUL', '', True])
def test_invalid_pipeline_ids_rejected_before_adapters(prepared, value):
    mid, db, repo, files, runner = prepared
    calls = []
    with pytest.raises((ValueError, TypeError)):
        Pipeline(repo, runner, counted(mock_services(), calls)).run(value)
    assert not calls


def test_mock_adapters_require_explicit_version_and_provenance(prepared):
    mid, db, repo, files, runner = prepared
    with pytest.raises(ValueError): replace(mock_services(), demo=False)
    with pytest.raises(ValueError): replace(mock_services(), versions=Versions(**{k: 'real-v1' for k in Versions.model_fields}))
    with db.transaction() as c: c.execute('DELETE FROM demo_provenance WHERE meeting_id=?', (mid,))
    with pytest.raises(Conflict): Pipeline(repo, runner, mock_services()).run(mid)


def test_real_cross_cwd_demo_cli_existing_server_queries_restart_and_retry(tmp_path):
    root = Path(__file__).resolve().parents[2]
    script = root / 'SystemCode/backend/run_pipeline_demo.py'
    server_script = root / 'SystemCode/backend/run.py'
    database = tmp_path / 'demo.sqlite3'; storage = tmp_path / 'meetings'
    env = {k: v for k, v in os.environ.items() if not k.startswith('MEETTRACE_')}
    env.update(MEETTRACE_DATABASE_PATH=str(database), MEETTRACE_STORAGE_PATH=str(storage), PYTHONIOENCODING='utf8')
    flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
    def cli(*arguments):
        result = subprocess.run([sys.executable, str(script), '--database', str(database), '--storage', str(storage), *arguments],
            cwd=tmp_path, env=env, capture_output=True, text=True, timeout=30, creationflags=flags)
        assert result.returncode == 0, result.stderr
        return json.loads(result.stdout)
    demos = {scenario: cli('create', '--scenario', scenario) for scenario in
        ('success', 'silence', 'processing-failure', 'summary-failure')}
    with socket.socket() as reserved:
        reserved.bind(('127.0.0.1', 0)); port = reserved.getsockname()[1]
    base = f'http://127.0.0.1:{port}/api/v1'
    logfiles = []
    def start():
        logfile = tmp_path / ('server-' + str(len(logfiles)) + '.log')
        logfiles.append(logfile)
        output = logfile.open('wb')
        process = subprocess.Popen([sys.executable, str(server_script), '--port', str(port)], cwd=tmp_path,
            env=env, stdout=output, stderr=output, creationflags=flags)
        process.demo_output = output
        process.demo_logfile = logfile
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            try:
                with urlopen(base + '/health', timeout=.5) as response:
                    assert not json.load(response)['processing_ready']
                return process
            except (OSError, URLError):
                if process.poll() is not None: break
                time.sleep(.05)
        stop(process)
        pytest.fail('Existing backend did not become ready.')
    def get(path):
        with urlopen(base + path, timeout=5) as response: return json.load(response)
    def stop(process):
        try:
            if process.poll() is None:
                if os.name == 'nt':
                    # The venv executable may be a launcher. Stop the exact owned
                    # tree so its real Python/uvicorn child cannot outlive the test.
                    subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'],
                        capture_output=True, timeout=10, creationflags=flags, check=True)
                else:
                    process.terminate()
            process.wait(timeout=15)
        finally:
            process.demo_output.close()
        log = process.demo_logfile.read_text(encoding='utf-8')
        assert 'Traceback' not in log and 'SECRET' not in log
    process = start()
    try:
        assert get('/meetings')['total'] == 4
        for scenario, payload in demos.items():
            mid = payload['meeting_id']; path = '/meetings/' + mid
            assert get(path)['audio']['is_demo']
            status = get(path + '/status')
            assert status == payload['processing']
            with urlopen(Request(base + path + '/audio', headers={'Range': 'bytes=0-43'}), timeout=5) as response:
                assert response.status == 206 and len(response.read()) == 44
            if scenario == 'processing-failure':
                with pytest.raises(HTTPError) as error: get(path + '/transcript')
                assert error.value.code == 422
            else:
                transcript = get(path + '/transcript')
                assert transcript['model_version'].startswith('mock-')
                if scenario == 'silence': assert not transcript['segments']
            if scenario == 'summary-failure':
                with pytest.raises(HTTPError) as error: get(path + '/summary')
                assert error.value.code == 502
            elif scenario != 'processing-failure': get(path + '/summary')
        # A normal upload on this explicitly selected demo database still follows
        # the real preparation-only path and cannot acquire mock provenance.
        boundary = 'meettrace-demo-test'
        body = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="normal.wav"\r\nContent-Type: audio/wav\r\n\r\n'.encode()
            + synthetic_wav() + f'\r\n--{boundary}--\r\n'.encode())
        with urlopen(Request(base + '/meetings', data=body, headers={'Content-Type': 'multipart/form-data; boundary=' + boundary}), timeout=5) as response:
            assert response.status == 202; real_mid = json.load(response)['meeting_id']
        deadline = time.monotonic() + 15
        while get('/meetings/' + real_mid + '/status')['stage'] != 'vad':
            assert time.monotonic() < deadline; time.sleep(.05)
        assert not get('/meetings/' + real_mid)['audio']['is_demo']
    finally: stop(process)
    mid = demos['summary-failure']['meeting_id']
    retried = cli('retry-summary', mid, '--transcript-revision', '1', '--request-key', 'standalone-retry')
    assert retried['processing']['status'] == 'completed'
    assert cli('retry-summary', mid, '--transcript-revision', '1', '--request-key', 'standalone-retry') == retried
    process = start()
    try:
        assert get('/meetings/' + mid + '/summary')['transcript_revision'] == 1
        assert get('/meetings/' + real_mid + '/status')['stage'] == 'vad'
        assert get('/meetings')['total'] == 5
    finally: stop(process)


@pytest.mark.parametrize('exception_type,reason,expected', [
    ('summary', 'summary_provider_unavailable', 'summary_provider_unavailable'),
    ('summary', 'summary_response_incomplete', 'summary_response_incomplete'),
    ('summary', 'summary_output_invalid_shape', 'summary_output_invalid_shape'),
    ('summary', 'summary_output_invalid_quote', 'summary_output_invalid_quote'),
    ('summary', 'SECRET private response transcript credential', None),
    ('runtime', 'summary_provider_unavailable', None),
])
def test_full_and_summary_retry_publish_only_fixed_safe_summary_reasons(prepared, exception_type, reason, expected):
    from meettrace_backend.summary.service import SummaryFailure
    from meettrace_backend.pipeline.summary import SummaryPipeline
    mid, db, repo, files, runner = prepared
    error_type = SummaryFailure if exception_type == 'summary' else RuntimeError
    def fail(*args):
        raise error_type(reason)
    services = replace(mock_services(), summary=fail)
    pipeline = Pipeline(repo, runner, services)
    first = pipeline.run(mid)
    original = repo.get_result(mid, 'transcript').model_dump_json()
    # SummaryPipeline inherits the same completion method used by the real child;
    # claim ownership here through the demo-capable fixture's ordinary pipeline.
    claimed = pipeline.claim_summary(mid, 1, request_key='safe-reason-retry')
    retry = SummaryPipeline(repo, services.versions.summary, fail)
    second = retry.finish_summary(*claimed)
    for status in (first, second):
        assert status.status == 'partial_success' and status.error.code == 'summary_failed'
        assert status.error.details == ({'reason': expected} if expected else None)
        assert 'SECRET' not in status.model_dump_json()
    assert repo.get_result(mid, 'transcript').model_dump_json() == original
    assert repo.get_result(mid, 'summary') is None
