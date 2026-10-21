import asyncio
import io
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import os
import socket
import time
from urllib.request import Request,urlopen
from urllib.error import URLError
import pytest
from fastapi.testclient import TestClient
from meettrace_backend import create_app
from meettrace_backend.settings import RuntimeSettings
from meettrace_backend.uploads import UploadLimits
from meettrace_backend.meetings import AudioStream
from meettrace_contracts import AudioRecord, MeetingDetail, MeetingListResponse, AcceptedResponse, ErrorResponse
from meettrace_contracts.examples import examples

@pytest.fixture
def app(tmp_path):
    return create_app(RuntimeSettings(database_path=tmp_path/'db.sqlite3',storage_path=tmp_path/'meetings'),_audio_enabled=False)

@pytest.fixture
def client(app):
    with TestClient(app) as client:yield client


def upload(client,filename='mock.wav',payload=b'0123456789',title=None):
    data={'language':'en'}
    if title is not None:data['title']=title
    return client.post('/api/v1/meetings',files={'file':(filename,payload,'application/octet-stream')},data=data)


def seed(app,meeting_id,scenario='normal'):
    repo=app.state.repository
    raw=repo.get_meeting(meeting_id)
    size=repo.db.connection.execute("SELECT byte_size FROM files WHERE meeting_id=? AND kind='original'",(meeting_id,)).fetchone()[0]
    audio=examples()[scenario].audio.model_dump()
    audio.update(meeting_id=meeting_id,title=raw['title'],original_filename=raw['original_filename'],format=Path(raw['original_filename']).suffix[1:].lower(),upload_bytes=size,audio_url=f'/api/v1/meetings/{meeting_id}/audio')
    repo.save_audio(AudioRecord.model_validate(audio))
    template=examples()[scenario]
    if template.transcript is not None:
        p=template.transcript.model_dump();p['meeting_id']=meeting_id
        repo.save_result('transcript',type(template.transcript).model_validate(p),expected_transcript=None,expected_summary=None)
    if template.summary is not None:
        p=template.summary.model_dump();p['meeting_id']=meeting_id
        repo.save_result('summary',type(template.summary).model_validate(p),expected_transcript=1,expected_summary=None)
    else:
        p=template.processing.model_dump();p['meeting_id']=meeting_id
        repo.save_status(type(template.processing).model_validate(p),expected_transcript=1 if template.transcript else None,expected_summary=None)


def test_actual_upload_queued_raw_file_and_queries(client,app):
    response=upload(client,filename='../../original.wav')
    assert response.status_code==202
    accepted=AcceptedResponse.model_validate_json(response.content)
    mid=accepted.meeting_id
    assert accepted.status.status=='queued'
    assert client.get(accepted.status_url).json()['status']=='queued'
    listing=MeetingListResponse.model_validate_json(client.get('/api/v1/meetings').content)
    assert listing.total==1 and listing.items[0].meeting_id==mid
    assert app.state.repository.get_meeting(mid)['audio'] is None
    for suffix in ['', '/audio','/transcript','/summary']:
        result=client.get('/api/v1/meetings/'+mid+suffix)
        assert result.status_code==409 and result.json()['code']=='result_not_ready'
    file=app.state.database.connection.execute('SELECT * FROM files').fetchone()
    assert 'original.wav' not in file['relative_path'] and Path(file['relative_path']).suffix=='.bin'
    with app.state.files.open_file(mid,file['file_id']) as stream:assert stream.read()==b'0123456789'

@pytest.mark.parametrize('filename', ['mock.wav','mock.FLAC','mock.mp3','mock.m4a'])
def test_extensions_are_prefilter_not_decode_or_mime(client,filename):
    assert upload(client,filename=filename,payload=b'not actually decoded media').status_code==202
    assert client.get('/api/v1/health').json()['capabilities']['audio']['state']=='not_ready'

@pytest.mark.parametrize('files,data,status,code', [
    ({}, {},422,'invalid_request'),
    ({'file':('x.wav',b'')},{},422,'invalid_request'),
    ({'file':('x.exe',b'bytes')},{},415,'unsupported_audio'),
    ({'file':('x.wav',b'bytes')},{'title':''},422,'invalid_request'),
    ({'file':('x.wav',b'bytes')},{'title':'  '},422,'invalid_request'),
    ({'file':('x.wav',b'bytes')},{'title':'x'*201},422,'invalid_request'),
    ({'file':('x.wav',b'bytes')},{'language':'zh'},422,'invalid_request'),
    ({'file':('x.wav',b'bytes')},{'unknown':'value'},422,'invalid_request'),
    ({'wrong':('x.wav',b'bytes')},{},422,'invalid_request'),
    ({'file':('a'*201+'.wav',b'bytes')},{},422,'invalid_request'),
    ({'file':('a'*256+'.wav',b'bytes')},{'title':'short'},422,'invalid_request'),
])
def test_upload_validation_safe_and_no_ghosts(client,app,files,data,status,code):
    response=client.post('/api/v1/meetings',files=files,data=data,headers={'x-request-id':'upload_validation'})
    assert response.status_code==status and response.json()['code']==code
    assert response.json()['request_id']==response.headers['x-request-id']=='upload_validation'
    assert client.get('/api/v1/meetings').json()['total']==0
    assert app.state.database.connection.execute('SELECT count(*) FROM files').fetchone()[0]==0

@pytest.mark.parametrize('entries', [
    [('file',('x.wav',b'a')),('file',('y.wav',b'b'))],
    [('file',('x.wav',b'a')),('title',(None,'one')),('title',(None,'two'))],
    [('file',('x.wav',b'a')),('language',(None,'en')),('language',(None,'en'))],
])
def test_duplicate_multipart_fields_rejected(client,entries):
    assert client.post('/api/v1/meetings',files=entries).status_code==422


def test_filename_default_limit_can_be_resolved_by_explicit_title(client):
    assert upload(client,filename='x'*201+'.wav',title='short').status_code==202


def multipart(file=b'abc',tail=True,title=None):
    body=b'--BOUNDARY\r\nContent-Disposition: form-data; name="file"; filename="mock.wav"\r\n\r\n'+file
    if title is not None:body+=b'\r\n--BOUNDARY\r\nContent-Disposition: form-data; name="title"\r\n\r\n'+title
    if tail:body+=b'\r\n--BOUNDARY--\r\n'
    return body


def asgi_request(app,chunks,disconnect=False,extra_headers=()):
    consumed=[];sent=[]
    async def receive():
        n=len(consumed);consumed.append(n)
        if n<len(chunks):return {'type':'http.request','body':chunks[n],'more_body':n<len(chunks)-1 or disconnect}
        return {'type':'http.disconnect'}
    async def send(message):sent.append(message)
    scope={'type':'http','asgi':{'version':'3.0','spec_version':'2.4'},'method':'POST','scheme':'http','path':'/api/v1/meetings','raw_path':b'/api/v1/meetings','query_string':b'','headers':[(b'content-type',b'multipart/form-data; boundary=BOUNDARY'),*extra_headers],'server':('test',80),'client':('test',1),'root_path':'','http_version':'1.1'}
    asyncio.run(app(scope,receive,send))
    status=next(m['status'] for m in sent if m['type']=='http.response.start')
    body=b''.join(m.get('body',b'') for m in sent if m['type']=='http.response.body')
    return status,json.loads(body),len(consumed)


def track_spools(monkeypatch):
    import starlette.formparsers as formparsers
    original=formparsers.SpooledTemporaryFile;created=[]
    def create(*args,**kwargs):
        kwargs['max_size']=1
        file=original(*args,**kwargs);created.append(file);return file
    monkeypatch.setattr(formparsers,'SpooledTemporaryFile',create)
    return created


def test_file_cap_actual_receive_early_stop_and_close(app,monkeypatch):
    app.state.upload_limits=UploadLimits(file_bytes=4,chunk_bytes=16)
    files=track_spools(monkeypatch)
    header=multipart(file=b'',tail=False)
    with TestClient(app):
        status,body,consumed=asgi_request(app,[header,b'12345',b'\r\n--BOUNDARY--\r\n'])
        assert status==413 and body['code']=='upload_too_large' and consumed==2
        assert files and all(f.closed for f in files)
        assert app.state.repository.list_meetings()['total']==0


def test_at_file_cap_overhead_is_not_charged_to_file(app):
    app.state.upload_limits=UploadLimits(file_bytes=4)
    with TestClient(app):
        status,body,count=asgi_request(app,[multipart(file=b'1234',title=b'test')])
        assert status==202

@pytest.mark.parametrize('limits,body', [
    (UploadLimits(file_bytes=4,overhead_bytes=120),multipart(file=b'a',title=b'x'*200)),
    (UploadLimits(file_bytes=4,text_bytes=10),multipart(file=b'a',title=b'x'*11)),
    (UploadLimits(file_bytes=4,header_bytes=20),multipart(file=b'a')),
])
def test_metadata_header_and_envelope_limit_are_422(app,monkeypatch,limits,body):
    app.state.upload_limits=limits;files=track_spools(monkeypatch)
    with TestClient(app):
        status,error,count=asgi_request(app,[body])
        assert status==422 and error['code']=='invalid_request'
        assert all(f.closed for f in files)
        assert app.state.repository.list_meetings()['total']==0

@pytest.mark.parametrize('body,disconnect', [(multipart(tail=False),False),(multipart(title=b'incomplete',tail=False),False),(multipart(tail=False),True),(b'wrong-boundary',False)])
def test_malformed_truncated_or_disconnected_upload_closes_spool(app,monkeypatch,body,disconnect):
    files=track_spools(monkeypatch)
    with TestClient(app):
        status,error,count=asgi_request(app,[body],disconnect=disconnect)
        assert status==422 and error['code']=='invalid_request'
        assert all(f.closed for f in files)
        assert app.state.repository.list_meetings()['total']==0


def test_atomic_registration_failure_preserves_other_meeting(client,app):
    first=upload(client).json()['meeting_id']
    record=app.state.database.connection.execute('SELECT * FROM files').fetchone()
    app.state.database.connection.execute("CREATE TRIGGER fail_new_file BEFORE INSERT ON files BEGIN SELECT RAISE(FAIL,'PRIVATE_SECRET'); END")
    response=upload(client,filename='SECRET_filename.wav',title='SECRET_title')
    assert response.status_code==500 and response.json()['code']=='internal_error'
    assert 'SECRET' not in response.text
    assert client.get('/api/v1/meetings').json()['total']==1
    assert {p.name for p in app.state.files.root.iterdir()}=={'.owner',first}
    assert app.state.files.get_file(first,record['file_id'])['sha256']==record['sha256']

@pytest.mark.parametrize('query', ['?offset=-1','?offset=01','?offset=+1','?limit=0','?limit=101','?limit=2&limit=3','?unknown=1','?offset=99999999999999999999'])
def test_canonical_query_validation(client,query):
    response=client.get('/api/v1/meetings'+query)
    assert response.status_code==422 and response.json()['code']=='invalid_request'

@pytest.mark.parametrize('suffix', ['', '/status','/transcript','/summary','/audio'])
def test_unknown_record_404_and_query_not_ignored(client,suffix):
    response=client.get('/api/v1/meetings/missing'+suffix)
    assert response.status_code==404 and response.json()['code']=='meeting_not_found'
    assert client.get('/api/v1/meetings/missing'+suffix+'?revision=1').status_code==422


def test_invalid_path_id_and_pagination_ties(client,app):
    assert client.get('/api/v1/meetings/bad$id/status').status_code==422
    ids=[upload(client,title=str(n)).json()['meeting_id'] for n in range(3)]
    app.state.database.connection.execute("UPDATE meetings SET created_at='2026-10-14T00:00:00+00:00'")
    assert [v['meeting_id'] for v in client.get('/api/v1/meetings?limit=2').json()['items']]==sorted(ids)[:2]
    assert [v['meeting_id'] for v in client.get('/api/v1/meetings?offset=2&limit=2').json()['items']]==sorted(ids)[2:]

@pytest.mark.parametrize('scenario', ['normal','silence','processing_failed','summary_failed'])
def test_seeded_results_are_truthful_current_and_demo(client,app,scenario):
    mid=upload(client).json()['meeting_id'];seed(app,mid,scenario)
    result=client.get('/api/v1/meetings/'+mid)
    assert result.status_code==200
    detail=MeetingDetail.model_validate_json(result.content)
    assert detail.audio.is_demo
    assert client.get('/api/v1/meetings/'+mid+'/status').status_code==200
    trans=client.get('/api/v1/meetings/'+mid+'/transcript')
    summary=client.get('/api/v1/meetings/'+mid+'/summary')
    if scenario=='processing_failed':assert trans.status_code==422 and trans.json()['code']=='processing_failed'
    else:assert trans.status_code==200
    if scenario=='summary_failed':assert summary.status_code==502 and summary.json()['code']=='summary_failed'
    elif scenario=='processing_failed':assert summary.status_code==409
    else:assert summary.status_code==200
    if scenario=='silence':assert trans.json()['segments']==[] and summary.json()['action_items']==[]


def test_stale_summary_never_current(client,app):
    mid=upload(client).json()['meeting_id'];seed(app,mid)
    first=app.state.repository.get_result(mid,'transcript');p=first.model_dump();p['transcript_revision']=2
    app.state.repository.save_result('transcript',type(first).model_validate(p),expected_transcript=1,expected_summary=1)
    response=client.get('/api/v1/meetings/'+mid+'/summary')
    assert response.status_code==409 and response.json()['code']=='version_conflict'
    assert client.get('/api/v1/meetings/'+mid).json()['summary'] is None

@pytest.mark.parametrize('extension,mime', [('wav','audio/wav'),('flac','audio/flac'),('mp3','audio/mpeg'),('m4a','audio/mp4')])
def test_audio_serves_original_bytes_and_actual_format(client,app,extension,mime):
    mid=upload(client,filename='mock.'+extension).json()['meeting_id'];seed(app,mid)
    app.state.files.save_file(mid,'processed',io.BytesIO(b'processed different bytes'))
    response=client.get('/api/v1/meetings/'+mid+'/audio')
    assert response.status_code==200 and response.content==b'0123456789'
    assert response.headers['content-type']==mime and response.headers['content-length']=='10'
    assert response.headers['accept-ranges']=='bytes'

@pytest.mark.parametrize('range_value,payload,content_range', [('bytes=2-4',b'234','bytes 2-4/10'),('bytes=7-',b'789','bytes 7-9/10'),('bytes=-3',b'789','bytes 7-9/10'),('bytes=-20',b'0123456789','bytes 0-9/10'),('bytes=8-200',b'89','bytes 8-9/10')])
def test_audio_single_range_bytes(client,app,range_value,payload,content_range):
    mid=upload(client).json()['meeting_id'];seed(app,mid)
    response=client.get('/api/v1/meetings/'+mid+'/audio',headers={'Range':range_value})
    assert response.status_code==206 and response.content==payload
    assert response.headers['content-range']==content_range
    assert int(response.headers['content-length'])==len(payload)

@pytest.mark.parametrize('range_value', ['bytes=20-','bytes=5-1','bytes=-0','bytes=-','items=0-2','bytes=0-1,2-3','bytes='+'9'*100+'-'])
def test_audio_range_416_public_error_headers(client,app,range_value):
    mid=upload(client).json()['meeting_id'];seed(app,mid)
    response=client.get('/api/v1/meetings/'+mid+'/audio',headers={'Range':range_value,'x-request-id':'range_error'})
    assert response.status_code==416 and response.json()['code']=='range_not_satisfiable'
    assert response.headers['content-range']=='bytes */10'
    assert response.headers['content-type']=='application/json'
    assert int(response.headers['content-length'])==len(response.content)
    assert response.json()['request_id']==response.headers['x-request-id']=='range_error'


def test_multiple_range_headers_rejected_and_head_unsupported(client,app):
    mid=upload(client).json()['meeting_id'];seed(app,mid)
    assert client.get('/api/v1/meetings/'+mid+'/audio',headers=[('Range','bytes=0-1'),('Range','bytes=2-3')]).status_code==416
    assert client.head('/api/v1/meetings/'+mid+'/audio').status_code==405

@pytest.mark.parametrize('point', ['headers','body','cancel'])
def test_audio_handle_closes_on_send_failure_or_cancel(point):
    file=io.BytesIO(b'1234');response=AudioStream(file,0,3,'audio/wav',200,{'Content-Length':'4'})
    async def receive():return {'type':'http.disconnect'}
    async def send(message):
        if point=='headers' and message['type']=='http.response.start':raise RuntimeError('send error')
        if point=='body' and message['type']=='http.response.body':raise OSError('disconnected')
        if point=='cancel':raise asyncio.CancelledError()
    async def go():await response({'type':'http','asgi':{'spec_version':'2.4'}},receive,send)
    with pytest.raises(BaseException):asyncio.run(go())
    assert file.closed


def test_corrupt_file_and_corrupt_json_return_safe_500(client,app):
    mid=upload(client).json()['meeting_id'];seed(app,mid)
    record=app.state.database.connection.execute('SELECT * FROM files').fetchone()
    (app.state.files.root/record['relative_path']).write_bytes(b'corrupt')
    response=client.get('/api/v1/meetings/'+mid+'/audio')
    assert response.status_code==500 and response.json()['code']=='internal_error'
    assert record['relative_path'] not in response.text
    app.state.database.connection.execute("UPDATE results SET payload_json='PRIVATE_SECRET' WHERE kind='transcript'")
    for suffix in ['/transcript','']:
        response=client.get('/api/v1/meetings/'+mid+suffix)
        assert response.status_code==500 and 'PRIVATE_SECRET' not in response.text
    assert client.get('/api/v1/meetings').status_code==500


def test_openapi_routes_upload_schema_retry_and_export(client):
    schema=client.get('/openapi.json').json()
    post=schema['paths']['/api/v1/meetings']['post']
    body=post['requestBody']['content']['multipart/form-data']['schema']
    assert body['required']==['file'] and body['additionalProperties'] is False
    assert post['responses']['202']['content']['application/json']['schema']['$ref'].endswith('AcceptedResponse')
    assert schema['paths']['/api/v1/meetings/{meeting_id}/export']['get']['responses']['200']['content']['application/json']['schema']['$ref'].endswith('ExportResult')
    retry=schema['paths']['/api/v1/meetings/{meeting_id}/summary/retry']['post']
    assert retry['requestBody']['content']['application/json']['schema']['required']==['transcript_revision']
    assert retry['responses']['202']['content']['application/json']['schema']['$ref'].endswith('AcceptedResponse')

def test_audio_openapi_range_header_and_response_metadata(client):
    route=client.get('/openapi.json').json()['paths']['/api/v1/meetings/{meeting_id}/audio']['get']
    assert any(p['name']=='Range' and p['in']=='header' and not p['required'] for p in route['parameters'])
    for status in ['200','206']:
        assert {'Content-Length','Accept-Ranges'}<=set(route['responses'][status]['headers'])
    assert 'Content-Range' in route['responses']['206']['headers']
    assert 'Content-Range' in route['responses']['416']['headers']
    assert route['responses']['416']['content']['application/json']['schema']['$ref'].endswith('ErrorResponse')


def test_upload_persistence_real_server_restart(tmp_path):
    root=Path(__file__).resolve().parents[2]
    env={k:v for k,v in os.environ.items() if not k.startswith('MEETTRACE_')}
    env.update(MEETTRACE_DATABASE_PATH=str(tmp_path/'db.sqlite3'),MEETTRACE_STORAGE_PATH=str(tmp_path/'meetings'))
    flags=subprocess.CREATE_NO_WINDOW if os.name=='nt' else 0
    meeting_id=None;normalized_before=None;original_bytes=None
    for phase in range(2):
        with socket.socket() as reservation:
            reservation.bind(('127.0.0.1',0));port=reservation.getsockname()[1]
        base=f'http://127.0.0.1:{port}'
        with (tmp_path/f'server-{phase}.log').open('wb') as output:
            process=subprocess.Popen([sys.executable,str(root/'SystemCode/backend/run.py'),'--port',str(port)],cwd=tmp_path,env=env,stdout=output,stderr=output,creationflags=flags)
            try:
                deadline=time.monotonic()+15;ready=False
                while time.monotonic()<deadline and process.poll() is None:
                    try:
                        with urlopen(base+'/api/v1/health',timeout=.5) as response:ready=response.status==200
                        break
                    except (OSError,URLError):time.sleep(.05)
                assert ready,'Local server failed to start.'
                if phase==0:
                    import wave
                    buffer=io.BytesIO()
                    with wave.open(buffer,'wb') as wav:
                        wav.setnchannels(1);wav.setsampwidth(2);wav.setframerate(16000);wav.writeframes(b'\0\0'*1600)
                    original_bytes=buffer.getvalue()
                    body=multipart(file=original_bytes,title=b'Persisted meeting')
                    request=Request(base+'/api/v1/meetings',data=body,method='POST',headers={'Content-Type':'multipart/form-data; boundary=BOUNDARY'})
                    with urlopen(request,timeout=3) as response:
                        assert response.status==202;meeting_id=json.load(response)['meeting_id']
                deadline=time.monotonic()+10
                while True:
                    with urlopen(base+'/api/v1/meetings/'+meeting_id+'/status',timeout=3) as response:status=json.load(response)
                    if status['stage']=='vad' or status['status']=='failed':break
                    assert time.monotonic()<deadline;time.sleep(.05)
                assert status['status']=='queued' and status['stage']=='vad'
                with urlopen(base+'/api/v1/meetings/'+meeting_id,timeout=3) as response:
                    assert not json.load(response)['audio']['is_demo']
                with urlopen(base+'/api/v1/meetings/'+meeting_id+'/audio',timeout=3) as response:
                    assert response.read()==original_bytes
                processed=list((tmp_path/'meetings'/meeting_id/'processed').iterdir())
                assert len(processed)==1
                snapshot=(processed[0].name,processed[0].stat().st_mtime_ns,processed[0].read_bytes())
                if phase==0:normalized_before=snapshot
                else:assert snapshot==normalized_before
                with urlopen(base+'/api/v1/meetings',timeout=3) as response:
                    listing=json.load(response);assert listing['total']==1 and listing['items'][0]['meeting_id']==meeting_id
            finally:
                if process.poll() is None:process.terminate()
                try:process.wait(timeout=5)
                except subprocess.TimeoutExpired:process.kill();process.wait(timeout=5)
        assert process.poll() is not None


def test_upload_logging_excludes_filename_body_and_query(client,app):
    import logging
    output=io.StringIO();handler=logging.StreamHandler(output);app.state.request_logger.addHandler(handler)
    response=upload(client,filename='PRIVATE_FILENAME.wav',payload=b'PRIVATE_BODY',title='PRIVATE_TITLE')
    assert response.status_code==202
    client.get('/api/v1/meetings?unknown=QUERY_SECRET')
    logs=output.getvalue()
    assert all(value not in logs for value in ('PRIVATE_FILENAME','PRIVATE_BODY','PRIVATE_TITLE','QUERY_SECRET'))
    assert '/api/v1/meetings' in logs

def test_actual_file_limit_does_not_trust_content_length(app):
    app.state.upload_limits=UploadLimits(file_bytes=4)
    with TestClient(app):
        status,error,count=asgi_request(app,[multipart(file=b'12345')],extra_headers=[(b'content-length',b'1')])
        assert status==413 and error['code']=='upload_too_large'


def test_file_field_without_filename_is_rejected(client):
    assert client.post('/api/v1/meetings',files=[('file',(None,'text'))]).status_code==422


def test_unsupported_extension_not_overridden_by_audio_mime(client):
    response=client.post('/api/v1/meetings',files={'file':('file.exe',b'bytes','audio/wav')})
    assert response.status_code==415
