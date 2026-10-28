"""Real summary wiring with C's actual service and offline HTTP transports."""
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
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from fastapi.testclient import TestClient
from meettrace_backend import create_app
from meettrace_backend.settings import RuntimeSettings
from meettrace_backend.audio.process import WindowsJob
from meettrace_backend.audio.runner import process_stamp
from meettrace_backend.persistence import Database, Repository, FileStore
from meettrace_backend.pipeline.store import ACTIVE as PIPELINE_ACTIVE
from meettrace_backend.summary.config import SummaryServiceConfig
from meettrace_backend.summary.retries import RealSummaryRetries
from meettrace_contracts import AudioRecord, TranscriptResult, ProcessingStatus
from meettrace_contracts.examples import examples


def wait_until(test, timeout=12):
    deadline = time.monotonic()+timeout
    while time.monotonic()<deadline:
        result = test()
        if result:
            return result
        time.sleep(.03)
    raise AssertionError('Bounded summary test wait expired.')


def config(timeout=10):
    return SummaryServiceConfig(enabled=True, endpoint='https://summary.invalid/v1/chat/completions',
                                model='offline-fixture', timeout_seconds=timeout)


def settings(tmp_path):
    return RuntimeSettings(database_path=tmp_path/'summary.sqlite3', storage_path=tmp_path/'meetings')


def saved(client, *, empty=False):
    response = client.post('/api/v1/meetings', files={'file':('fixture.wav', b'fixture', 'audio/wav')})
    assert response.status_code == 202
    mid = response.json()['meeting_id']
    repo = client.app.state.repository
    template = examples()['summary_failed']
    audio = template.audio.model_dump()
    audio.update(meeting_id=mid, title='fixture', original_filename='fixture.wav', upload_bytes=7,
                 audio_url=f'/api/v1/meetings/{mid}/audio', is_demo=False)
    # Upload's default title comes from its filename.
    audio['title'] = repo.get_meeting(mid)['title']
    repo.save_audio(AudioRecord.model_validate(audio))
    transcript = template.transcript.model_dump()
    transcript.update(meeting_id=mid, model_version='fixture-transcript')
    if empty:
        transcript.update(speakers=[],segments=[])
    repo.save_result('transcript', TranscriptResult.model_validate(transcript), expected_transcript=None, expected_summary=None)
    status = template.processing.model_dump(); status['meeting_id']=mid
    repo.save_status(ProcessingStatus.model_validate(status), expected_transcript=1, expected_summary=None)
    return mid


def spawn_fixture(mode):
    def spawn(arguments):
        env = dict(os.environ, PYTHONPATH=str(Path(__file__).resolve().parents[1]/'backend'))
        child = subprocess.Popen([sys.executable,str(Path(__file__).resolve()),'--summary-fixture',mode,*arguments],
                                  env=env,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                                  creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
        return child, WindowsJob(child,None,active_process_limit=8)
    return spawn


def patch_retries(monkeypatch, mode):
    import meettrace_backend.summary.retries as module
    class FixtureRetries(RealSummaryRetries):
        def __init__(self, repository, config):
            super().__init__(repository,config,_spawn=spawn_fixture(mode))
    monkeypatch.setattr(module,'RealSummaryRetries',FixtureRetries)


def fixture_child(mode, arguments):
    from meettrace_backend.summary import runtime
    if mode.startswith('full-'):
        from meettrace_backend.processing.worker import main
    else:
        from meettrace_backend.summary.worker import main
    db = Database(Path(arguments[4]))
    original = runtime.create_summary_service
    def transport(request):
        if mode.startswith('full-'):
            with db.read() as c:
                assert c.execute("SELECT 1 FROM current_results WHERE kind='transcript'").fetchone()
                assert c.execute("SELECT 1 FROM pipeline_checkpoints WHERE stage='published'").fetchone()
        with db.transaction() as c:
            c.execute("INSERT INTO metadata VALUES('provider_calls','1') ON CONFLICT(key) DO UPDATE SET value=CAST(CAST(value AS INTEGER)+1 AS TEXT)")
        if mode=='hang':
            if os.name!='nt':
                signal.signal(signal.SIGTERM,signal.SIG_IGN)
            while True:
                time.sleep(.1)
        if mode=='reject':
            return httpx.Response(503)
        payload = json.loads(request.content)
        supplied = json.loads(payload['messages'][1]['content'])
        segment = supplied['segments'][0]
        source = segment['segment_id'] if mode!='bad-source' else 'not-supplied'
        draft = dict(key_points=[dict(text='Prepare the demo.',source_segment_ids=[source],
                                    owner=None,due_date=None)],
                     decisions=[],action_items=[])
        return httpx.Response(200,json={'choices':[{'finish_reason':'stop','message':{'content':json.dumps(draft)}}]})
    class DeferredFixture:
        def __init__(self,cfg):
            self.cfg,self.version,self.timeout_seconds=cfg,cfg.version,cfg.timeout_seconds
        def __call__(self,*args):
            return original(self.cfg,_transport=httpx.MockTransport(transport))(*args)
    runtime.create_deferred_summary_service = DeferredFixture
    if mode.startswith('full-'):
        from meettrace_backend.processing import services
        from test_model_queue import fixture_services
        def assembled(cfg,context,*,summary_config=None):
            if mode=='full-missing-key':
                os.environ.pop('MEETTRACE_SUMMARY_API_KEY',None)
            speech=fixture_services(db)
            return replace(speech,summary=runtime.create_deferred_summary_service(summary_config),
                           versions=speech.versions.model_copy(update={'summary':summary_config.version}))
        services.create_model_services=assembled
        services.close_model_services=lambda value:None
    try:
        raise SystemExit(main(arguments))
    finally:
        db.close()


@pytest.fixture(autouse=True)
def fake_key(monkeypatch):
    monkeypatch.setenv('MEETTRACE_SUMMARY_API_KEY','offline-test-key')


def retry(client,mid,revision=1):
    return client.post(f'/api/v1/meetings/{mid}/summary/retry',json={'transcript_revision':revision})


def provider_calls(repo):
    with repo.db.read() as c:
        row=c.execute("SELECT value FROM metadata WHERE key='provider_calls'").fetchone()
        return int(row[0]) if row else 0


def test_summary_only_http_actual_child_no_models_no_startup_call(tmp_path,monkeypatch):
    patch_retries(monkeypatch,'success')
    with TestClient(create_app(settings(tmp_path),summary_config=config(),_audio_enabled=False)) as client:
        repo=client.app.state.repository
        assert provider_calls(repo)==0
        health=client.get('/api/v1/health').json()
        assert health['capabilities']['summary']['state']=='ready'
        assert health['processing_ready'] is False
        mid=saved(client)
        before=client.get(f'/api/v1/meetings/{mid}/transcript').json()
        response=retry(client,mid)
        assert response.status_code==202
        wait_until(lambda: repo.get_status(mid).status=='completed')
        summary=client.get(f'/api/v1/meetings/{mid}/summary').json()
        assert summary['model_version']==config().version and summary['key_points'][0]['source_segment_ids']==['seg_1']
        assert client.get(f'/api/v1/meetings/{mid}/transcript').json()==before
        assert provider_calls(repo)==1
        assert retry(client,mid).status_code==409
        with repo.db.read() as c:
            assert c.execute("SELECT count(*) FROM pipeline_jobs WHERE mode='full'").fetchone()[0]==0
            assert c.execute('SELECT count(*) FROM normalized_audio').fetchone()[0]==0
            assert c.execute('SELECT count(*) FROM model_queue').fetchone()[0]==0
            assert c.execute('SELECT count(*) FROM summary_calls').fetchone()[0]==0
            versions=json.loads(c.execute('SELECT versions_json FROM pipeline_jobs').fetchone()[0])
            assert versions=={'summary':config().version}
        assert 'offline-test-key' not in client.get(f'/api/v1/meetings/{mid}').text


@pytest.mark.parametrize('mode,expected',[('full-success','completed'),('full-missing-key','partial_success')])
def test_full_production_worker_calls_summary_after_transcript_publish(tmp_path,monkeypatch,mode,expected):
    from meettrace_backend.processing import runner as module
    from meettrace_backend.processing.config import ModelServiceConfig
    from meettrace_backend.pipeline.demo import synthetic_wav
    static={name:True for name in ('processing_ready','asr_ready','alignment_ready','vad_ready','speaker_ready','transcript_ready')}
    static.update(summary_ready=False,detail='Offline full worker fixture.')
    monkeypatch.setattr(module,'inspect_model_readiness',lambda cfg:dict(static))
    monkeypatch.setattr(module,'prepare_model_bundle',lambda *args:None)
    original=module.ModelRunner
    class FixtureRunner(original):
        def __init__(self,repo,files,logger,cfg,*,summary_config=None):
            super().__init__(repo,files,logger,cfg,summary_config=summary_config,
                             _probe=lambda *args:True,_spawn=spawn_fixture(mode))
    monkeypatch.setattr(module,'ModelRunner',FixtureRunner)
    models=ModelServiceConfig(enabled=True,job_timeout=30,gpu_lease_directory=tmp_path/'leases')
    summaries=config(10)
    with TestClient(create_app(settings(tmp_path),model_config=models,summary_config=summaries)) as client:
        response=client.post('/api/v1/meetings',files={'file':('synthetic.wav',synthetic_wav(),'audio/wav')})
        assert response.status_code==202
        mid=response.json()['meeting_id']; repo=client.app.state.repository
        wait_until(lambda:repo.get_status(mid).status==expected)
        assert repo.get_result(mid,'transcript').segments
        summary=repo.get_result(mid,'summary')
        if mode=='full-success':
            assert summary is not None and summary.model_version==summaries.version
            assert provider_calls(repo)==1
            assert repo.get_status(mid).summary_revision==1
        else:
            assert summary is None and repo.get_status(mid).error.code=='summary_failed'
            assert provider_calls(repo)==0


@pytest.mark.parametrize('mode,attempts',[('reject',2),('bad-source',1)])
def test_provider_failure_or_bad_source_preserves_transcript_without_replay(tmp_path,monkeypatch,mode,attempts):
    patch_retries(monkeypatch,mode)
    with TestClient(create_app(settings(tmp_path),summary_config=config(),_audio_enabled=False)) as client:
        mid=saved(client); repo=client.app.state.repository
        before=repo.get_result(mid,'transcript').model_dump_json()
        assert retry(client,mid).status_code==202
        wait_until(lambda: repo.get_status(mid).status=='partial_success')
        assert repo.get_status(mid).summary_status=='failed'
        assert repo.get_result(mid,'transcript').model_dump_json()==before
        assert repo.get_result(mid,'summary') is None and provider_calls(repo)==attempts
        time.sleep(.3)
        assert provider_calls(repo)==attempts


def test_empty_transcript_has_no_provider_call_and_missing_key_not_ready(tmp_path,monkeypatch):
    patch_retries(monkeypatch,'success')
    with TestClient(create_app(settings(tmp_path),summary_config=config(),_audio_enabled=False)) as client:
        mid=saved(client,empty=True); repo=client.app.state.repository
        assert retry(client,mid).status_code==202
        wait_until(lambda: repo.get_status(mid).status=='completed')
        assert provider_calls(repo)==0
        monkeypatch.delenv('MEETTRACE_SUMMARY_API_KEY')
        another=saved(client)
        assert client.get('/api/v1/health').json()['capabilities']['summary']['state']=='not_ready'
        assert retry(client,another).status_code==409


def test_active_summary_cancel_is_bounded_serializes_retry_and_retains_transcript(tmp_path,monkeypatch):
    patch_retries(monkeypatch,'hang')
    with TestClient(create_app(settings(tmp_path),summary_config=config(30),_audio_enabled=False)) as client:
        mid=saved(client); repo=client.app.state.repository
        another=saved(client)
        assert retry(client,mid).status_code==202
        wait_until(lambda: provider_calls(repo)==1)
        with repo.db.read() as c:
            child=dict(c.execute("SELECT * FROM summary_tasks WHERE state='running'").fetchone())
        assert retry(client,mid).status_code==409 and retry(client,another).status_code==409
        response=client.post(f'/api/v1/meetings/{mid}/cancel')
        assert response.status_code==202 and response.json()['status']['status']=='processing'
        wait_until(lambda: repo.get_status(mid).status=='partial_success')
        assert repo.get_status(mid).error.details=={'reason':'processing_cancelled'}
        assert process_stamp(child['child_pid'])!=child['child_stamp']
        assert repo.get_result(mid,'transcript') is not None and provider_calls(repo)==1


def test_summary_child_hard_timeout_and_shutdown_do_not_automatically_retry(tmp_path,monkeypatch):
    patch_retries(monkeypatch,'hang')
    with TestClient(create_app(settings(tmp_path),summary_config=config(3),_audio_enabled=False)) as client:
        mid=saved(client); repo=client.app.state.repository
        assert retry(client,mid).status_code==202
        wait_until(lambda: repo.get_status(mid).status=='partial_success')
        assert repo.get_status(mid).error.details=={'reason':'processing_timeout'}
        assert provider_calls(repo)==1
    with TestClient(create_app(settings(tmp_path),_audio_enabled=False)) as client:
        assert client.app.state.repository.get_status(mid).status=='partial_success'
        assert retry(client,mid).status_code==409
        assert provider_calls(client.app.state.repository)==1


def test_lifespan_shutdown_kills_active_provider_child_and_restart_never_replays(tmp_path,monkeypatch):
    patch_retries(monkeypatch,'hang')
    with TestClient(create_app(settings(tmp_path),summary_config=config(30),_audio_enabled=False)) as client:
        mid=saved(client); repo=client.app.state.repository
        assert retry(client,mid).status_code==202
        wait_until(lambda:provider_calls(repo)==1)
        assert repo.get_status(mid).status=='processing'
        with repo.db.read() as c:
            task=dict(c.execute("SELECT * FROM summary_tasks WHERE state='running'").fetchone())
        assert process_stamp(task['child_pid'])==task['child_stamp']
        started=time.monotonic()
    assert time.monotonic()-started<12
    assert process_stamp(task['child_pid'])!=task['child_stamp']
    with TestClient(create_app(settings(tmp_path),_audio_enabled=False)) as client:
        repo=client.app.state.repository
        assert repo.get_status(mid).status=='partial_success'
        assert repo.get_status(mid).error.details=={'reason':'summary_interrupted'}
        assert repo.get_result(mid,'transcript') is not None and repo.get_result(mid,'summary') is None
        time.sleep(.3)
        assert provider_calls(repo)==1


def test_spawn_and_thread_start_failures_release_claim_tokens(tmp_path,monkeypatch):
    with TestClient(create_app(settings(tmp_path),_audio_enabled=False)) as client:
        mid=saved(client); repo=client.app.state.repository
        def fail_spawn(arguments):
            raise RuntimeError('Synthetic spawn failure.')
        manager=RealSummaryRetries(repo,config(),_spawn=fail_spawn)
        try:
            assert manager.start(mid,1).status=='processing'
            wait_until(lambda: repo.get_status(mid).status=='partial_success')
            with repo.db.read() as c:
                token=c.execute('SELECT token FROM summary_tasks').fetchone()[0]
            assert token not in PIPELINE_ACTIVE
            original=threading.Thread.start
            def fail_summary_thread(thread):
                if thread.name=='meettrace-real-summary':
                    raise RuntimeError('Synthetic thread failure.')
                return original(thread)
            monkeypatch.setattr(threading.Thread,'start',fail_summary_thread)
            with pytest.raises(RuntimeError,match='Synthetic thread failure'):
                manager.start(mid,1)
            assert not manager.threads
        finally:
            manager.close()


def test_provider_gate_serializes_connections_and_waiting_consumes_summary_budget(tmp_path):
    from meettrace_backend.summary.calls import SerializedSummary
    from meettrace_backend.pipeline.contracts import Context
    from meettrace_backend.pipeline.runner import SummaryTimedOut
    with TestClient(create_app(settings(tmp_path),_audio_enabled=False)) as client:
        mid=saved(client); repo=client.app.state.repository
        transcript=repo.get_result(mid,'transcript')
        entered=threading.Event(); release=threading.Event(); second_calls=[]
        class Holding:
            version=config().version
            def __call__(self,*args):
                entered.set()
                assert release.wait(3)
        class Waiting:
            version=config().version
            def __call__(self,*args):second_calls.append(True)
        other=Database(repo.db.path)
        try:
            first=SerializedSummary(repo.db,Holding(),2)
            second=SerializedSummary(other,Waiting(),.03)
            with ThreadPoolExecutor(1) as pool:
                future=pool.submit(first,transcript,1,Context(threading.Event(),time.monotonic()+3))
                assert entered.wait(2)
                with pytest.raises(SummaryTimedOut):
                    second(transcript,1,Context(threading.Event(),time.monotonic()+3))
                assert not second_calls
                release.set(); future.result(timeout=3)
            with repo.db.read() as c:assert c.execute('SELECT count(*) FROM summary_calls').fetchone()[0]==0
        finally:
            release.set(); other.close()


def test_cooperative_independent_summary_deadline_is_terminal_partial_success(tmp_path):
    from meettrace_backend.pipeline.summary import SummaryPipeline
    from meettrace_backend.summary.calls import SerializedSummary
    with TestClient(create_app(settings(tmp_path),_audio_enabled=False)) as client:
        mid=saved(client); repo=client.app.state.repository
        class Expiring:
            version=config().version
            def __call__(self,transcript,revision,context):
                while True:
                    time.sleep(.005); context.check()
        service=SerializedSummary(repo.db,Expiring(),.02)
        result=SummaryPipeline(repo,service.version,service,timeout=2).retry_summary(mid,1,request_key='explicit-deadline-test')
        assert result.status=='partial_success' and result.error.details=={'reason':'processing_timeout'}
        assert repo.get_result(mid,'transcript') is not None and repo.get_result(mid,'summary') is None


def test_parent_death_default_restart_marks_interrupted_without_paid_replay(tmp_path,monkeypatch):
    with TestClient(create_app(settings(tmp_path),_audio_enabled=False)) as client:
        mid=saved(client)
    cfg=config(30)
    env=dict(os.environ,PYTHONPATH=str(Path(__file__).resolve().parents[1]/'backend'))
    owner=subprocess.Popen([sys.executable,str(Path(__file__).resolve()),'--summary-owner',str(settings(tmp_path).persistence_paths()[0]),json.dumps(cfg.to_dict()),mid],
                            env=env,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                            creationflags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0)
    db=Database(settings(tmp_path).persistence_paths()[0]); repo=Repository(db)
    actual=None
    try:
        wait_until(lambda: provider_calls(repo)==1)
        with db.read() as c:
            task=dict(c.execute("SELECT * FROM summary_tasks WHERE state='running'").fetchone())
        actual=task['owner_pid']
        os.kill(actual,signal.SIGTERM if os.name=='nt' else signal.SIGKILL)
        owner.wait(timeout=8)
        wait_until(lambda: process_stamp(task['child_pid']) is None,timeout=8)
        with TestClient(create_app(settings(tmp_path),_audio_enabled=False)) as client:
            wait_until(lambda: client.app.state.repository.get_status(mid).status=='partial_success')
            assert client.app.state.repository.get_status(mid).error.details=={'reason':'summary_interrupted'}
            time.sleep(.3)
            assert provider_calls(repo)==1
    finally:
        db.close()
        if actual is not None and process_stamp(actual) is not None:
            os.kill(actual,signal.SIGTERM if os.name=='nt' else signal.SIGKILL)
        if owner.poll() is None:owner.kill()
        owner.wait(timeout=8)


@pytest.mark.parametrize('summary_enabled',[False,True])
@pytest.mark.parametrize('live_owner',[False,True])
def test_full_worker_summary_crash_passively_recovers_without_models_or_paid_calls(tmp_path,summary_enabled,live_owner):
    from meettrace_backend.processing.queue import ACTIVE, LOCK
    with TestClient(create_app(settings(tmp_path),_audio_enabled=False)) as client:
        mid=saved(client); repo=client.app.state.repository
        dead_pid=2147483000
        token='live-full-token' if live_owner else 'dead-full-token'
        owner=os.getpid() if live_owner else dead_pid
        stamp=process_stamp(os.getpid()) if live_owner else 'dead-parent'
        with repo.db.transaction() as c:
            c.execute("INSERT INTO pipeline_jobs VALUES(?,?,?,'full','processing',?,?,?,'fixture','{}',1,NULL,1,'summary')",
                      ('job_'+mid,mid,'http-initial',token,dead_pid,'dead-child'))
            c.execute("INSERT INTO model_queue(meeting_id,request_key,state,token,owner_pid,owner_stamp,child_pid,child_stamp) VALUES(?,'http-initial','running',?,?,?,?,?)",
                      (mid,token,owner,stamp,dead_pid,'dead-child'))
            value=repo._status(c,mid).model_dump()
            value.update(status='processing',summary_status='processing',error=None)
            repo._save_status(c,ProcessingStatus.model_validate(value))
        if live_owner:
            with LOCK:ACTIVE.add(token)
    try:
        with TestClient(create_app(settings(tmp_path),summary_config=config() if summary_enabled else SummaryServiceConfig(),_audio_enabled=False)) as client:
            repo=client.app.state.repository
            if live_owner:
                time.sleep(.3)
                assert repo.get_status(mid).status=='processing'
            else:
                wait_until(lambda: repo.get_status(mid).status=='partial_success')
                assert repo.get_status(mid).error.details=={'reason':'processing_interrupted'}
            assert client.app.state.model_runner is None and provider_calls(repo)==0
    finally:
        with LOCK:ACTIVE.discard(token)


if __name__=='__main__' and sys.argv[1]=='--summary-fixture':
    fixture_child(sys.argv[2],sys.argv[3:])
elif __name__=='__main__' and sys.argv[1]=='--summary-owner':
    _db=Database(Path(sys.argv[2])); _repo=Repository(_db)
    _manager=RealSummaryRetries(_repo,SummaryServiceConfig.from_dict(json.loads(sys.argv[3])),_spawn=spawn_fixture('hang'))
    _manager.start(sys.argv[4],1)
    while True:time.sleep(.1)
