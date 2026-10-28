from contextlib import closing
import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3
from concurrent.futures import ThreadPoolExecutor
import threading
import time
import pytest
from fastapi.testclient import TestClient
from meettrace_backend import create_app
from meettrace_backend.settings import RuntimeSettings, StartupConfigurationError
from meettrace_backend.persistence import Database, Repository, FileStore, PersistenceError, Conflict, Missing, Corrupt
from meettrace_backend.persistence.database import MIGRATIONS, SCHEMA_VERSION
from meettrace_contracts import AudioRecord, SpeechIntervals, WordTimeline, SpeakerTimeline
from meettrace_contracts.examples import examples

@pytest.fixture
def persistence(tmp_path):
    db=Database(tmp_path/'runtime.sqlite3');repo=Repository(db);store=FileStore(tmp_path/'meetings',repo)
    try:
        yield db,repo,store
    finally:
        db.close()


def meeting(repo,store,meeting_id='mt_demo'):
    original=examples()['normal'].audio
    repo.create_meeting(original.title,original.original_filename,meeting_id)
    payload=b'tiny synthetic audio bytes'
    record=store.save_file(meeting_id,'original',io.BytesIO(payload))
    p=original.model_dump();p.update(meeting_id=meeting_id,upload_bytes=len(payload),audio_url=f'/api/v1/meetings/{meeting_id}/audio')
    audio=AudioRecord.model_validate(p);repo.save_audio(audio)
    return record,audio


def save_transcript(repo):
    transcript=examples()['normal'].transcript
    repo.save_result('transcript',transcript,expected_transcript=None,expected_summary=None)
    return transcript


def save_summary(repo):
    summary=examples()['normal'].summary
    repo.save_result('summary',summary,expected_transcript=1,expected_summary=None)
    return summary


def test_v1_upgrade_preserves_audio_files_and_result_history(tmp_path):
    path=tmp_path/'v1.sqlite3'
    with closing(sqlite3.connect(path)) as c:
        for statement in MIGRATIONS[1]:c.execute(statement)
        c.execute('PRAGMA user_version=1');c.commit()
    db=Database(path);repo=Repository(db);store=FileStore(tmp_path/'meetings',repo)
    record,audio=meeting(repo,store);transcript=save_transcript(repo);summary=save_summary(repo)
    # Recreate the exact old v1 schema around persisted v1 content, then migrate it.
    with db.transaction() as c:
        c.execute('DROP TABLE summary_calls');c.execute('DROP TABLE summary_tasks')
        c.execute('DROP TABLE model_gpu_leases');c.execute('DROP TABLE model_workers');c.execute('DROP TABLE model_queue')
        c.execute('DROP TABLE pipeline_checkpoints');c.execute('DROP TABLE pipeline_jobs');c.execute('DROP TABLE demo_provenance')
        c.execute('DROP TABLE normalized_audio');c.execute('DROP TABLE audio_jobs');c.execute('PRAGMA user_version=1')
    db.close();upgraded=Database(path)
    try:
        fresh=Repository(upgraded);files=FileStore(store.root,fresh)
        assert upgraded.ready() and upgraded.connection.execute('PRAGMA user_version').fetchone()[0]==SCHEMA_VERSION
        assert fresh.get_meeting('mt_demo')['audio']==audio
        assert files.get_file('mt_demo',record['file_id'])==record
        assert fresh.get_result('mt_demo','transcript',1)==transcript
        assert fresh.get_result('mt_demo','summary',1)==summary
    finally:upgraded.close()


def test_v2_migration_failure_rolls_back_ddl_and_version(tmp_path,monkeypatch):
    path=tmp_path/'v1.sqlite3'
    with closing(sqlite3.connect(path)) as c:
        for statement in MIGRATIONS[1]:c.execute(statement)
        c.execute("INSERT INTO metadata VALUES('preserved','value')")
        c.execute('PRAGMA user_version=1');c.commit()
    monkeypatch.setitem(MIGRATIONS,2,(*MIGRATIONS[2], 'invalid migration SQL'))
    with pytest.raises(PersistenceError):Database(path)
    with closing(sqlite3.connect(path)) as c:
        assert c.execute('PRAGMA user_version').fetchone()[0]==1
        assert c.execute("SELECT value FROM metadata WHERE key='preserved'").fetchone()[0]=='value'
        assert not c.execute("SELECT name FROM sqlite_master WHERE name IN ('audio_jobs','normalized_audio')").fetchall()


def test_persist_restart_bytes_hash_no_blob(persistence):
    db,repo,store=persistence
    record,audio=meeting(repo,store);save_transcript(repo);save_summary(repo)
    assert store.get_file('mt_demo',record['file_id'])==record
    with store.open_file('mt_demo',record['file_id']) as file:
        assert hashlib.sha256(file.read()).hexdigest()==record['sha256']
    assert not Path(record['relative_path']).is_absolute()
    for table in ('meetings','files','results'):
        assert all(r['type'].upper()!='BLOB' for r in db.connection.execute(f'PRAGMA table_info({table})'))
    path=db.path;root=store.root;db.close()
    reopened=Database(path)
    try:
        fresh=Repository(reopened);files=FileStore(root,fresh)
        assert fresh.get_meeting('mt_demo')['audio']==audio
        assert fresh.get_status('mt_demo').status=='completed'
        assert fresh.get_result('mt_demo','summary').summary_revision==1
        assert files.get_file('mt_demo',record['file_id'])==record
    finally:
        reopened.close()


def test_raw_record_has_no_faked_audio(persistence):
    db,repo,store=persistence
    repo.create_meeting('Raw','../../PRIVATE.wav','raw')
    store.save_file('raw','original',io.BytesIO(b'raw'))
    assert repo.get_meeting('raw')['audio'] is None
    assert repo.get_status('raw').transcript_revision is None
    assert {p.name for p in (store.root/'raw').iterdir()}=={'original','processed','exports'}
    assert not (store.root.parent/'PRIVATE.wav').exists()

@pytest.mark.parametrize('identifier', ['../evil','..','a/b','a\\b','CON','NUL','com1','x'*129,'',True])
def test_invalid_ids_never_create_paths(persistence,identifier):
    db,repo,store=persistence
    before=set(store.root.iterdir())
    with pytest.raises((ValueError,TypeError)):repo.create_meeting('Test','name',identifier)
    assert set(store.root.iterdir())==before


def test_case_alias_cannot_create_cross_meeting_paths(persistence):
    db,repo,store=persistence
    repo.create_meeting('Test','same','Meeting')
    with pytest.raises(Conflict):repo.create_meeting('Other','same','meeting')
    with pytest.raises(Missing):store.save_file('meeting','original',io.BytesIO(b'bad'))
    assert not (store.root/'meeting').exists()


def test_file_meeting_isolation_and_immutable_original(persistence):
    db,repo,store=persistence
    first,_=meeting(repo,store)
    meeting(repo,store,'other')
    with pytest.raises(Missing):store.get_file('other',first['file_id'])
    with pytest.raises(Conflict):store.save_file('mt_demo','original',io.BytesIO(b'replacement'))
    assert store.get_file('mt_demo',first['file_id'])==first
    assert list((store.root/'mt_demo/original').iterdir())==[store.root/first['relative_path']]

@pytest.mark.parametrize('payload,limit', [(b'',2),(b'123',2)])
def test_file_limits_cleanup_only_new_files(persistence,payload,limit):
    db,repo,store=persistence
    record,_=meeting(repo,store)
    with pytest.raises(ValueError):store.save_file('mt_demo','processed',io.BytesIO(payload),max_bytes=limit)
    assert not list((store.root/'mt_demo/processed').iterdir())
    assert store.get_file('mt_demo',record['file_id'])==record


def test_stream_failure_and_db_registration_failure_cleanup(persistence):
    db,repo,store=persistence;record,_=meeting(repo,store)
    class Broken:
        def read(self,size):raise OSError('PRIVATE_SECRET')
    with pytest.raises(OSError):store.save_file('mt_demo','processed',Broken())
    db.connection.execute("CREATE TRIGGER reject_file BEFORE INSERT ON files BEGIN SELECT RAISE(FAIL,'test failure'); END")
    with pytest.raises(sqlite3.IntegrityError):store.save_file('mt_demo','processed',io.BytesIO(b'payload'))
    assert not list((store.root/'mt_demo/processed').iterdir())
    assert store.get_file('mt_demo',record['file_id'])==record


def test_publication_collision_does_not_replace_existing(persistence,monkeypatch):
    import meettrace_backend.persistence.files as files
    db,repo,store=persistence;meeting(repo,store)
    token='a'*32
    old=store.root/f'mt_demo/processed/{token}.bin';old.write_bytes(b'previous')
    class Token:hex=token
    monkeypatch.setattr(files,'uuid4',lambda:Token())
    with pytest.raises(FileExistsError):store.save_file('mt_demo','processed',io.BytesIO(b'new'))
    assert old.read_bytes()==b'previous'
    assert not (old.parent/('.part_'+token)).exists()


def test_corrupt_file_metadata_and_content_rejected(persistence):
    db,repo,store=persistence;record,_=meeting(repo,store)
    db.connection.execute('UPDATE files SET relative_path=? WHERE file_id=?',('../evil',record['file_id']))
    with pytest.raises(Corrupt):store.get_file('mt_demo',record['file_id'])
    db.connection.execute('UPDATE files SET relative_path=? WHERE file_id=?',(record['relative_path'],record['file_id']))
    (store.root/record['relative_path']).write_bytes(b'changed')
    with pytest.raises(Corrupt):store.get_file('mt_demo',record['file_id'])
    with pytest.raises(Corrupt):store.reconcile()


def symlink(target,link):
    try:link.symlink_to(target,target_is_directory=target.is_dir())
    except OSError:pytest.skip('Host does not permit creating symlinks.')


def test_symlink_root_and_meeting_escape_rejected(persistence,tmp_path):
    db,repo,store=persistence
    outside=tmp_path/'outside';outside.mkdir();sentinel=outside/'keep';sentinel.write_text('keep')
    linked=tmp_path/'linked';symlink(outside,linked)
    with pytest.raises(PersistenceError):FileStore(linked,repo)
    repo.create_meeting('Linked','metadata','linked_meeting')
    symlink(outside,store.root/'linked_meeting')
    with pytest.raises(PersistenceError):store.save_file('linked_meeting','original',io.BytesIO(b'bad'))
    assert sentinel.read_text()=='keep' and len(list(outside.iterdir()))==1


def test_storage_cannot_be_reconciled_by_another_database(persistence,tmp_path):
    db,repo,store=persistence;meeting(repo,store)
    other=Database(tmp_path/'other.sqlite3')
    try:
        with pytest.raises(PersistenceError):FileStore(store.root,Repository(other))
    finally:other.close()


def test_reconcile_crash_orphans_preserves_unknown_files(persistence):
    db,repo,store=persistence;record,_=meeting(repo,store)
    directory=store.root/'mt_demo/processed'
    part=directory/('.part_'+'a'*32);part.write_bytes(b'partial')
    orphan=directory/('b'*32+'.bin');orphan.write_bytes(b'unregistered')
    unknown=directory/'keep.txt';unknown.write_bytes(b'manual')
    assert len(store.reconcile())==2
    assert unknown.exists() and store.get_file('mt_demo',record['file_id'])==record


def test_reconcile_waits_for_another_connection_active_writer(persistence):
    db,repo,store=persistence;meeting(repo,store)
    other=Database(db.path);second=FileStore(store.root,Repository(other))
    writing=threading.Event();release=threading.Event();started=threading.Event()
    class Paused(io.BytesIO):
        def read(self,size):
            writing.set();assert release.wait(5)
            return super().read(size)
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            future=pool.submit(store.save_file,'mt_demo','processed',Paused(b'new'))
            assert writing.wait(5)
            def recover():
                started.set();return second.reconcile()
            recovery=pool.submit(recover);assert started.wait(5)
            time.sleep(0.1);assert not recovery.done()
            release.set();record=future.result(timeout=5)
            assert recovery.result(timeout=5)==[]
            assert second.get_file('mt_demo',record['file_id'])==record
    finally:
        release.set();other.close()


def test_version_history_cas_and_stale_summary(persistence):
    db,repo,store=persistence;meeting(repo,store);first=save_transcript(repo);summary=save_summary(repo)
    p=first.model_dump();p['transcript_revision']=2
    newer=type(first).model_validate(p)
    with pytest.raises(Conflict):repo.save_result('transcript',newer,expected_transcript=1,expected_summary=None)
    repo.save_result('transcript',newer,expected_transcript=1,expected_summary=1)
    assert repo.get_result('mt_demo','summary') is None
    assert repo.get_result('mt_demo','summary',1)==summary
    assert repo.get_result('mt_demo','transcript',1)==first
    assert repo.get_status('mt_demo').summary_status=='stale'
    with pytest.raises((ValueError,Conflict)):repo.save_result('summary',summary,expected_transcript=2,expected_summary=None)
    p=summary.model_dump();p.update(transcript_revision=2,summary_revision=2)
    repo.save_result('summary',type(summary).model_validate(p),expected_transcript=2,expected_summary=None)
    assert repo.get_status('mt_demo').summary_revision==2
    with pytest.raises(Conflict):repo.save_result('transcript',newer,expected_transcript=2,expected_summary=2)


def test_failure_status_preserves_transcript_and_transaction_rollback(persistence,monkeypatch):
    db,repo,store=persistence;meeting(repo,store);transcript=save_transcript(repo)
    repo.save_status(examples()['summary_failed'].processing,expected_transcript=1,expected_summary=None)
    assert repo.get_result('mt_demo','transcript')==transcript
    assert repo.get_status('mt_demo').status=='partial_success'
    def reject(*args):raise RuntimeError('fail before commit')
    monkeypatch.setattr(repo,'_save_status',reject)
    with pytest.raises(RuntimeError):save_summary(repo)
    assert repo.get_result('mt_demo','summary') is None
    assert repo.get_status('mt_demo').summary_revision is None


def test_concurrent_result_cas_one_winner(persistence):
    db,repo,store=persistence;meeting(repo,store)
    other=Database(db.path);second=Repository(other)
    transcript=examples()['normal'].transcript
    def save(repository):
        try:return repository.save_result('transcript',transcript,expected_transcript=None,expected_summary=None)
        except Conflict:return 'conflict'
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(save,[repo,second]))
        assert sorted(map(str,results))==['1','conflict']
    finally:other.close()


def test_bad_cross_objects_rejected_on_save_and_read(persistence):
    db,repo,store=persistence;record,audio=meeting(repo,store);transcript=save_transcript(repo)
    p=transcript.model_dump();p['duration_sec']=19.0;p['transcript_revision']=2
    with pytest.raises(ValueError):repo.save_result('transcript',type(transcript).model_validate(p),expected_transcript=1,expected_summary=None)
    summary=examples()['normal'].summary;p=summary.model_dump();p['action_items'][0]['source_segment_ids']=['missing']
    with pytest.raises(ValueError):repo.save_result('summary',type(summary).model_validate(p),expected_transcript=1,expected_summary=None)
    db.connection.execute("UPDATE results SET payload_json=? WHERE kind='transcript'",('{"SECRET":1}',))
    with pytest.raises(Corrupt):repo.get_result('mt_demo','transcript')


def test_audio_url_rejected_save_and_corrupt_read(persistence):
    db,repo,store=persistence
    original=examples()['normal'].audio;repo.create_meeting(original.title,original.original_filename,'mt_demo')
    store.save_file('mt_demo','original',io.BytesIO(b'x'))
    p=original.model_dump();p.update(upload_bytes=1,audio_url='/api/v1/meetings/other/audio')
    with pytest.raises(ValueError):repo.save_audio(AudioRecord.model_validate(p))
    p['audio_url']='/api/v1/meetings/mt_demo/audio';repo.save_audio(AudioRecord.model_validate(p))
    p['audio_url']='/api/v1/meetings/other/audio';db.connection.execute('UPDATE meetings SET audio_json=?',(json.dumps(p),))
    with pytest.raises(Corrupt):repo.get_meeting('mt_demo')


def test_intermediate_dtos_and_duration_validation(persistence):
    db,repo,store=persistence;meeting(repo,store)
    objects={'vad':SpeechIntervals(meeting_id='mt_demo',duration_sec=20.0,model_version='mock',intervals=[]),
             'words':WordTimeline(meeting_id='mt_demo',duration_sec=20.0,model_version='mock',alignment_version='mock',transcript_revision=1,words=[]),
             'speaker':SpeakerTimeline(meeting_id='mt_demo',duration_sec=20.0,model_version='mock',speakers=[],intervals=[])}
    for kind,value in objects.items():
        assert repo.save_result(kind,value,expected_transcript=None,expected_summary=None)==1
        assert repo.get_result('mt_demo',kind)==value


def test_stable_pagination_ties(persistence):
    db,repo,store=persistence
    for name in ['c','a','b']:repo.create_meeting(name,'file',name)
    db.connection.execute("UPDATE meetings SET created_at='2026-10-14T00:00:00+00:00'")
    assert [r['meeting_id'] for r in repo.list_meetings(limit=2)['items']]==['a','b']
    assert [r['meeting_id'] for r in repo.list_meetings(offset=2,limit=2)['items']]==['c']

@pytest.mark.parametrize('version,table', [(SCHEMA_VERSION+1,None),(0,'CREATE TABLE unknown(x)'),(1,'CREATE TABLE meetings(meeting_id TEXT)')])
def test_unknown_future_or_partial_schema_never_reset(tmp_path,version,table):
    path=tmp_path/'db.sqlite3'
    with closing(sqlite3.connect(path)) as c:
        if table:c.execute(table)
        c.execute(f'PRAGMA user_version={version}')
    before=path.read_bytes()
    with pytest.raises(PersistenceError):Database(path)
    assert path.read_bytes()==before


def test_migration_rollback_then_retry_and_repeat(tmp_path,monkeypatch):
    path=tmp_path/'db.sqlite3';original=MIGRATIONS[1]
    monkeypatch.setitem(MIGRATIONS,1,original+('INVALID SQL',))
    with pytest.raises(PersistenceError):Database(path)
    with closing(sqlite3.connect(path)) as c:
        assert c.execute('PRAGMA user_version').fetchone()[0]==0
        assert c.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0]==0
    monkeypatch.setitem(MIGRATIONS,1,original)
    first=Database(path);first.close();second=Database(path);assert second.ready();second.close()


def test_concurrent_initialization_and_foreign_keys(tmp_path):
    path=tmp_path/'db.sqlite3'
    with ThreadPoolExecutor(max_workers=2) as pool:databases=list(pool.map(Database,[path,path]))
    try:
        assert all(d.ready() for d in databases)
        with pytest.raises(sqlite3.IntegrityError):databases[0].connection.execute("INSERT INTO files VALUES('file','missing','original','missing',1,?)",('a'*64,))
        databases[0].connection.execute('DROP TABLE metadata');assert not databases[1].ready()
    finally:
        for database in databases:database.close()


def test_lifespan_ready_close_and_safe_startup_error(tmp_path):
    settings=RuntimeSettings(database_path=tmp_path/'db.sqlite3',storage_path=tmp_path/'meetings')
    app=create_app(settings)
    assert app.state.database is None and not (tmp_path/'db.sqlite3').exists()
    with TestClient(app) as client:
        payload=client.get('/api/v1/health').json()
        assert payload['capabilities']['database']['state']=='ready'
        assert not payload['processing_ready']
        db=app.state.database;db.connection.execute('DROP TABLE metadata')
        assert client.get('/api/v1/health').json()['capabilities']['database']['state']=='not_ready'
    assert db.connection is None
    with pytest.raises(StartupConfigurationError) as error:
        with TestClient(create_app(settings)):pass
    assert 'Traceback' not in str(error.value) and str(tmp_path) not in str(error.value)

@pytest.mark.parametrize('key', ['MEETTRACE_DATABASE_PATH','MEETTRACE_STORAGE_PATH'])
def test_empty_persistence_setting_rejected(key):
    with pytest.raises(StartupConfigurationError):RuntimeSettings.from_environment({key:''})

def test_temporary_collision_preserves_other_file(persistence,monkeypatch):
    import meettrace_backend.persistence.files as files
    db,repo,store=persistence;meeting(repo,store)
    token='c'*32
    part=store.root/f'mt_demo/processed/.part_{token}';part.write_bytes(b'existing unfinished writer')
    class Token:hex=token
    monkeypatch.setattr(files,'uuid4',lambda:Token())
    with pytest.raises(FileExistsError):store.save_file('mt_demo','processed',io.BytesIO(b'new'))
    assert part.read_bytes()==b'existing unfinished writer'


def test_current_summary_rejects_old_pointer_but_history_available(persistence):
    db,repo,store=persistence;meeting(repo,store);first=save_transcript(repo);summary=save_summary(repo)
    p=first.model_dump();p['transcript_revision']=2
    repo.save_result('transcript',type(first).model_validate(p),expected_transcript=1,expected_summary=1)
    db.connection.execute("INSERT INTO current_results VALUES('mt_demo','summary',1)")
    with pytest.raises(Corrupt):repo.get_result('mt_demo','summary')
    assert repo.get_result('mt_demo','summary',1)==summary


def test_real_cli_lifespan_failure_is_safe_and_not_listening(tmp_path):
    import subprocess,sys,socket
    from urllib.request import urlopen
    from urllib.error import URLError
    path=tmp_path/'PRIVATE_SECRET.sqlite3'
    with closing(sqlite3.connect(path)) as c:c.execute('PRAGMA user_version=99')
    env={k:v for k,v in os.environ.items() if not k.startswith('MEETTRACE_')}
    env.update(MEETTRACE_DATABASE_PATH=str(path),MEETTRACE_STORAGE_PATH=str(tmp_path/'meetings'))
    with socket.socket() as reserved:
        reserved.bind(('127.0.0.1',0));port=reserved.getsockname()[1]
    script=Path(__file__).resolve().parents[2]/'SystemCode/backend/run.py'
    flags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0
    result=subprocess.run([sys.executable,str(script),'--port',str(port)],cwd=tmp_path,env=env,capture_output=True,text=True,timeout=15,creationflags=flags)
    assert result.returncode!=0
    assert 'database schema' in result.stderr
    assert 'Traceback' not in result.stderr and 'PRIVATE_SECRET' not in result.stderr and str(tmp_path) not in result.stderr
    with pytest.raises((OSError,URLError)):urlopen(f'http://127.0.0.1:{port}/api/v1/health',timeout=.5)

def test_same_database_cannot_bind_two_storage_roots(persistence,tmp_path):
    db,repo,store=persistence
    with pytest.raises(PersistenceError):FileStore(tmp_path/'other-meetings',repo)
    assert not (tmp_path/'other-meetings').exists()


def test_stream_reads_are_bounded(persistence):
    db,repo,store=persistence;meeting(repo,store)
    sizes=[]
    class Input(io.BytesIO):
        def read(self,size):
            sizes.append(size);return super().read(size)
    record=store.save_file('mt_demo','processed',Input(b'x'*140000),max_bytes=140000)
    assert record['byte_size']==140000 and max(sizes)<=65536


def test_read_validation_detects_corrupt_status_and_cross_meeting(persistence):
    db,repo,store=persistence;meeting(repo,store);transcript=save_transcript(repo)
    p=transcript.model_dump();p['meeting_id']='other'
    db.connection.execute("UPDATE results SET payload_json=? WHERE kind='transcript'",(json.dumps(p),))
    with pytest.raises(Corrupt):repo.get_result('mt_demo','transcript')
    db.connection.execute("UPDATE results SET payload_json=? WHERE kind='transcript'",(transcript.model_dump_json(),))
    db.connection.execute("UPDATE meetings SET status_json='{bad JSON'")
    with pytest.raises(Corrupt):repo.get_status('mt_demo')

def test_schema_check_literal_case_change_is_not_equivalent(tmp_path):
    path=tmp_path/'db.sqlite3'
    with closing(sqlite3.connect(path)) as c:
        for statement in MIGRATIONS[1]:
            c.execute(statement.replace("'original'","'ORIGINAL'"))
        c.execute('PRAGMA user_version=1')
    before=path.read_bytes()
    with pytest.raises(PersistenceError):Database(path)
    assert path.read_bytes()==before

@pytest.mark.parametrize('relative', ['../outside','mt_demo/../../outside'])
def test_normalized_path_cannot_leave_storage(persistence,relative):
    db,repo,store=persistence
    with pytest.raises(PersistenceError):store._path(relative)


def test_views_only_unknown_database_not_adopted(tmp_path):
    path=tmp_path/'db.sqlite3'
    with closing(sqlite3.connect(path)) as c:c.execute('CREATE VIEW legacy AS SELECT 1')
    before=path.read_bytes()
    with pytest.raises(PersistenceError):Database(path)
    assert path.read_bytes()==before
