import io
import json
import logging
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

from fastapi import APIRouter, BackgroundTasks, HTTPException
from fastapi.testclient import TestClient
from pydantic import BaseModel, ValidationError
import pytest
from meettrace_backend import create_app
from meettrace_backend.observability import SafeServerFilter, SanitizedRequestFailure
from meettrace_backend.settings import DEFAULT_CONFIG, RuntimeSettings, StartupConfigurationError
from meettrace_contracts import ErrorResponse
from meettrace_contracts.health import CapabilityStatus, HealthCapabilities, HealthResponse

ROOT = Path(__file__).resolve().parents[2]

@pytest.fixture
def app(tmp_path):
    return create_app(RuntimeSettings(database_path=tmp_path/"test.sqlite3",storage_path=tmp_path/"meetings"))

@pytest.fixture
def client(app):
    with TestClient(app) as client:
        yield client


def test_health_only_claims_foundation_available(client):
    response = client.get('/api/v1/health')
    assert response.status_code == 200
    health = HealthResponse.model_validate_json(response.content)
    assert health.backend == 'ready' and not health.processing_ready
    assert health.capabilities.database.state == 'ready'
    assert health.capabilities.audio.state == 'ready'
    assert {value.state for name,value in vars(health.capabilities).items() if name not in ('database','audio')} == {'not_implemented'}
    assert health.contract_version == '1.2.0'


def test_docs_and_actual_openapi(client):
    assert client.get('/docs').status_code == 200
    schema = client.get('/openapi.json').json()
    assert set(schema['paths']) == {'/api/v1/model-status','/api/v1/health','/api/v1/meetings','/api/v1/meetings/{meeting_id}','/api/v1/meetings/{meeting_id}/status','/api/v1/meetings/{meeting_id}/transcript','/api/v1/meetings/{meeting_id}/summary','/api/v1/meetings/{meeting_id}/summary/retry','/api/v1/meetings/{meeting_id}/export','/api/v1/meetings/{meeting_id}/exports/{export_id}','/api/v1/meetings/{meeting_id}/audio','/api/v1/meetings/{meeting_id}/cancel'}
    assert schema['info']['version'] == '1.2.0'
    responses = schema['paths']['/api/v1/health']['get']['responses']
    assert responses['200']['content']['application/json']['schema']['$ref'].endswith('HealthResponse')
    for status in ('404','405','422','500'):
        assert responses[status]['content']['application/json']['schema']['$ref'].endswith('ErrorResponse')

@pytest.mark.parametrize('method,path,status', [('GET','/api/v1/unknown',404),('GET','/missing',404),('POST','/api/v1/health',405)])
def test_http_errors_use_public_model(client,method,path,status):
    response = client.request(method,path,headers={'X-Request-ID':'test_404'})
    assert response.status_code == status
    error = ErrorResponse.model_validate_json(response.content)
    assert error.code == 'invalid_request' and error.request_id == 'test_404'
    assert response.headers['x-request-id'] == error.request_id
    if status == 405:
        assert 'GET' in response.headers['allow']

@pytest.mark.parametrize('value', ['client_123','a','req_'+'x'*60])
def test_valid_request_id_echoed(client,value):
    response = client.get('/api/v1/health',headers={'x-request-id':value})
    assert response.headers['x-request-id'] == value

@pytest.mark.parametrize('value', ['', 'x'*65,'bad space','bad/slash','bad\tvalue','\u4e2d\u6587'])
def test_invalid_request_id_replaced(client,value):
    # httpx disallows non-ASCII header strings; raw bytes cover the actual wire value.
    response = client.get('/missing',headers=[(b'x-request-id', value.encode('utf-8'))])
    new = response.headers['x-request-id']
    assert re.fullmatch(r'req_[a-f0-9]{32}',new) and new != value
    assert response.json()['request_id'] == new


def test_duplicate_request_id_replaced(client):
    response = client.get('/api/v1/health',headers=[('x-request-id','a'),('X-Request-ID','b')])
    assert response.headers['x-request-id'].startswith('req_')


def test_generated_ids_differ_between_requests(client):
    assert client.get('/api/v1/health').headers['x-request-id'] != client.get('/api/v1/health').headers['x-request-id']


def test_validation_errors_do_not_echo_body_or_input(app):
    class Input(BaseModel):
        count: int
    router = APIRouter()
    @router.post('/validation-test')
    async def validate(payload: Input):
        return {'count':payload.count}
    app.include_router(router)
    response = TestClient(app).post('/validation-test',json={'count':'SECRET_token_internal_path'},headers={'x-request-id':'validation_1'})
    assert response.status_code == 422
    error = ErrorResponse.model_validate_json(response.content)
    assert error.code == 'invalid_request' and error.details is None
    assert error.request_id == response.headers['x-request-id'] == 'validation_1'
    assert 'SECRET' not in response.text and 'input' not in response.text
    malformed = TestClient(app).post('/validation-test',content=b'{"count":"SECRET',headers={'content-type':'application/json'})
    assert malformed.status_code == 422 and 'SECRET' not in malformed.text


def test_http_exception_detail_hidden_headers_preserved(app):
    @app.get('/http-error-test')
    async def fail():
        raise HTTPException(401,detail={'token':'SECRET','path':'C:/SECRET'},headers={'WWW-Authenticate':'Bearer','Retry-After':'30','X-Request-ID':'ignored'})
    response = TestClient(app).get('/http-error-test',headers={'x-request-id':'http_1'})
    assert response.status_code == 401
    assert response.headers['www-authenticate'] == 'Bearer'
    assert response.headers['retry-after'] == '30'
    assert response.headers['x-request-id'] == response.json()['request_id'] == 'http_1'
    assert 'SECRET' not in response.text


def test_unexpected_500_public_response_and_outer_boundary(app):
    @app.get('/error-test')
    async def fail():
        raise RuntimeError('SECRET_token C:/private/file.py')
    response = TestClient(app).get('/error-test',headers={'x-request-id':'error_1'})
    assert response.status_code == 500
    error = ErrorResponse.model_validate_json(response.content)
    assert error.code == 'internal_error'
    assert error.request_id == response.headers['x-request-id'] == 'error_1'
    assert 'SECRET' not in response.text and 'private' not in response.text


def capture_logs(app):
    output = io.StringIO()
    handler = logging.StreamHandler(output)
    app.state.request_logger.addHandler(handler)
    return output


def test_logs_do_not_contain_queries_body_exception_or_unknown_path(app):
    output = capture_logs(app)
    @app.post('/log-test/{identifier}')
    async def fail(identifier: str):
        raise RuntimeError('EXCEPTION_SECRET')
    response = TestClient(app).post('/log-test/PATH_SECRET?token=QUERY_SECRET',json={'key':'BODY_SECRET'},headers={'Authorization':'Bearer HEADER_SECRET','x-request-id':'safe_log_id'})
    assert response.status_code == 500
    TestClient(app).get('/UNKNOWN_PATH_SECRET?key=QUERY_SECRET')
    logs = output.getvalue()
    assert all(secret not in logs for secret in ('EXCEPTION_SECRET','PATH_SECRET','QUERY_SECRET','BODY_SECRET','HEADER_SECRET','UNKNOWN_PATH_SECRET'))
    values = [json.loads(line) for line in logs.splitlines()]
    assert values[0]['path'] == '/log-test/{identifier}'
    assert values[0]['event'] == 'request_failed' and values[0]['status'] == 500
    assert values[0]['request_id'] == 'safe_log_id'
    assert values[0]['duration_ms'] >= 0
    assert values[1]['path'] == '<unmatched>'


def test_background_task_failure_not_hidden_as_success(app):
    output = capture_logs(app)
    def bad_task():
        raise RuntimeError('BACKGROUND_SECRET')
    @app.get('/background-test')
    async def background(tasks: BackgroundTasks):
        tasks.add_task(bad_task)
        return {'accepted':True}
    with pytest.raises(SanitizedRequestFailure,match='after response started') as exc:
        TestClient(app).get('/background-test')
    assert 'BACKGROUND_SECRET' not in str(exc.value)
    record = json.loads(output.getvalue())
    assert record['event'] == 'request_failed' and record['status'] == 200


def test_factory_does_not_modify_global_loggers_or_duplicate_handlers():
    root = logging.getLogger()
    before = (list(root.handlers),root.level)
    uvicorn = logging.getLogger('uvicorn.error')
    uvicorn_before = (list(uvicorn.handlers),uvicorn.level)
    first,second = create_app(RuntimeSettings()),create_app(RuntimeSettings())
    assert (root.handlers,root.level) == before
    assert (uvicorn.handlers,uvicorn.level) == uvicorn_before
    assert first.state.request_logger is not second.state.request_logger
    assert len(first.state.request_logger.handlers) == len(second.state.request_logger.handlers) == 1


def test_server_log_filter_strips_traceback_and_secret():
    try:
        raise RuntimeError('SECRET')
    except RuntimeError:
        record = logging.LogRecord('uvicorn.error',logging.ERROR,__file__,1,'Failure: %s',('SECRET',),sys.exc_info())
    assert SafeServerFilter().filter(record)
    assert record.exc_info is None and record.exc_text is None
    assert 'SECRET' not in record.getMessage()


def test_default_configuration_is_cwd_independent(monkeypatch,tmp_path):
    monkeypatch.chdir(tmp_path)
    app = create_app(RuntimeSettings())
    assert app.state.public_config.project.name == 'MeetTrace'
    assert DEFAULT_CONFIG.is_file()
    assert list(tmp_path.iterdir()) == []


def test_relative_config_path_is_repository_relative(monkeypatch,tmp_path):
    monkeypatch.chdir(tmp_path)
    settings = RuntimeSettings.from_environment({'MEETTRACE_CONFIG_PATH':'SystemCode/config/project.example.json','MEETTRACE_LOG_LEVEL':'WARNING'})
    assert settings.resolved_config_path() == DEFAULT_CONFIG
    assert create_app(settings).state.request_logger.level == logging.WARNING

@pytest.mark.parametrize('values', [{'MEETTRACE_CONFIG_PATH':''},{'MEETTRACE_LOG_LEVEL':'bad_SECRET'},{'MEETTRACE_LOG_LEVEL':''}])
def test_bad_runtime_setting_fails_safely(values):
    with pytest.raises(StartupConfigurationError) as error:
        RuntimeSettings.from_environment(values)
    assert 'SECRET' not in str(error.value)


def test_missing_configuration_fails_without_fallback(tmp_path):
    with pytest.raises(StartupConfigurationError,match='missing') as error:
        create_app(RuntimeSettings(config_path=tmp_path/'PRIVATE_SECRET.json'))
    assert 'PRIVATE_SECRET' not in str(error.value)
    assert list(tmp_path.iterdir()) == []

@pytest.mark.parametrize('contents', ['{SECRET', '{"project":"SECRET"}', '\ufeff{"invalid":"SECRET"}'])
def test_invalid_configuration_fails_safely(tmp_path,contents):
    p = tmp_path/'config.json';p.write_text(contents,encoding='utf-8')
    with pytest.raises(StartupConfigurationError,match='invalid') as error:
        create_app(RuntimeSettings(config_path=p))
    assert 'SECRET' not in str(error.value) and str(p) not in str(error.value)
    assert list(tmp_path.iterdir()) == [p]


def test_unreadable_configuration_fails(tmp_path):
    with pytest.raises(StartupConfigurationError,match='cannot be read'):
        create_app(RuntimeSettings(config_path=tmp_path))


def test_health_schema_rejects_boolean_integer_alias():
    missing = CapabilityStatus(state='not_implemented', detail='Unavailable.')
    health = HealthResponse(capabilities=HealthCapabilities(**{name: missing for name in
        ('database', 'audio', 'vad', 'asr', 'speaker', 'summary')}))
    p = health.model_dump();p['processing_ready']=0
    with pytest.raises(ValidationError): HealthResponse.model_validate(p)


def test_health_schema_accepts_transcription_ready_without_summary():
    missing = CapabilityStatus(state='not_implemented', detail='Unavailable.')
    health = HealthResponse(capabilities=HealthCapabilities(**{name: missing for name in
        ('database', 'audio', 'vad', 'asr', 'speaker', 'summary')}))
    p = health.model_dump();p['processing_ready'] = True
    parsed = HealthResponse.model_validate(p)
    assert parsed.processing_ready is True
    assert parsed.capabilities.summary.state == 'not_implemented'


def isolated_environment():
    return {k:v for k,v in os.environ.items() if not k.startswith('MEETTRACE_')}


def test_real_uvicorn_start_health_and_stop_from_another_cwd(tmp_path):
    with socket.socket() as reservation:
        reservation.bind(('127.0.0.1',0))
        port = reservation.getsockname()[1]
    logfile = tmp_path/'server.log'
    command = [sys.executable,str(ROOT/'SystemCode/backend/run.py'),'--port',str(port)]
    flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
    with logfile.open('wb') as output:
        env=isolated_environment();env.update(MEETTRACE_DATABASE_PATH=str(tmp_path/'runtime.sqlite3'),MEETTRACE_STORAGE_PATH=str(tmp_path/'meetings'))
        process = subprocess.Popen(command,cwd=tmp_path,env=env,stdout=output,stderr=output,creationflags=flags)
        try:
            deadline = time.monotonic()+15
            response = None
            while time.monotonic() < deadline and process.poll() is None:
                try:
                    with urlopen(f'http://127.0.0.1:{port}/api/v1/health',timeout=0.5) as result:
                        response = (result.status,json.load(result),result.headers['x-request-id'])
                    break
                except (OSError,URLError):
                    time.sleep(0.05)
            assert response is not None, 'Documented server entry point failed to start.'
            assert response[0] == 200 and response[1]['backend'] == 'ready'
            assert not response[1]['processing_ready'] and response[2].startswith('req_')
            with urlopen(f'http://127.0.0.1:{port}/openapi.json',timeout=2) as result:
                assert '/api/v1/meetings' in json.load(result)['paths']
            with pytest.raises(HTTPError) as error:
                urlopen(f'http://127.0.0.1:{port}/missing?token=SMOKE_SECRET',timeout=2)
            assert error.value.code == 404
        finally:
            if process.poll() is None:
                process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill();process.wait(timeout=5)
    assert process.poll() is not None
    assert 'SMOKE_SECRET' not in logfile.read_text(encoding='utf-8')
    # Lifespan initializes only the database and storage root, with no model/business files.
    assert {p.name for p in tmp_path.iterdir()} == {'server.log','runtime.sqlite3','meetings'}


def test_documented_entry_point_rejects_missing_config(tmp_path):
    env=isolated_environment();env['MEETTRACE_CONFIG_PATH']=str(tmp_path/'PRIVATE_SECRET.json')
    flags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
    result=subprocess.run([sys.executable,str(ROOT/'SystemCode/backend/run.py')],cwd=tmp_path,env=env,capture_output=True,text=True,timeout=15,creationflags=flags)
    assert result.returncode == 1
    assert 'Public configuration file is missing.' in result.stderr
    assert 'PRIVATE_SECRET' not in result.stderr and 'Traceback' not in result.stderr

def test_existing_v1_schema_shapes_are_unchanged():
    import hashlib
    from meettrace_contracts.schema import schemas
    frozen=json.loads((ROOT/'SystemCode/tests/contracts.v1.schema.sha256.json').read_text(encoding='utf-8'))
    current=schemas()
    for name,digest in frozen.items():
        value=json.dumps(current[name],sort_keys=True,separators=(',',':')).encode()
        assert hashlib.sha256(value).hexdigest() == digest, f'{name} v1.0.0 schema changed'
    assert set(current)-set(frozen) == {'HealthResponse'}

@pytest.mark.parametrize('status', [500,503])
def test_controlled_http_server_error_logged_at_error_level(status):
    app=create_app(RuntimeSettings(log_level='ERROR',database_path=DEFAULT_CONFIG.parent/'unused.sqlite3',storage_path=DEFAULT_CONFIG.parent/'unused-meetings'))
    output=capture_logs(app)
    @app.get('/controlled-failure-test')
    async def fail():
        raise HTTPException(status,detail='SENTINEL_SECRET')
    response=TestClient(app).get('/controlled-failure-test',headers={'x-request-id':'http_failure_1'})
    assert response.status_code == status and response.json()['code'] == 'internal_error'
    record=json.loads(output.getvalue())
    assert record['event'] == 'request_failed' and record['status'] == status
    assert record['request_id'] == response.headers['x-request-id'] == 'http_failure_1'
    assert 'SENTINEL_SECRET' not in output.getvalue() and 'SENTINEL_SECRET' not in response.text

@pytest.mark.parametrize('case', ['canonical','mixed'])
def test_http_error_discards_stale_entity_metadata_and_framing(app,case):
    headers={'Content-Type':'text/plain','Content-Length':'1','Content-Encoding':'gzip',
             'Transfer-Encoding':'chunked','Content-Range':'bytes 0-0/1','Content-Disposition':'attachment',
             'ETag':'old-entity','Last-Modified':'Wed, 01 Jan 2020 00:00:00 GMT',
             'Digest':'sha-256=old','Trailer':'Digest','Connection':'keep-alive',
             'Allow':'GET','WWW-Authenticate':'Bearer','Retry-After':'30',
             'X-Request-ID':'stale_id','X-Entity-Secret':'PRIVATE_SECRET'}
    if case == 'mixed':
        headers={''.join(c.upper() if i%2 else c.lower() for i,c in enumerate(k)):v for k,v in headers.items()}
    @app.get('/entity-header-test')
    async def fail():
        raise HTTPException(503,detail='PRIVATE_SECRET',headers=headers)
    response=TestClient(app).get('/entity-header-test',headers={'x-request-id':'entity_1'})
    assert response.status_code == 503
    assert response.headers['content-type'] == 'application/json'
    assert int(response.headers['content-length']) == len(response.content)
    assert response.json()['code'] == 'internal_error'
    assert response.json()['request_id'] == response.headers['x-request-id'] == 'entity_1'
    for name in ('content-encoding','transfer-encoding','content-range','content-disposition','etag','last-modified','digest','trailer','connection','x-entity-secret'):
        assert name not in response.headers
    assert response.headers['allow'] == 'GET'
    assert response.headers['www-authenticate'] == 'Bearer'
    assert response.headers['retry-after'] == '30'
    assert 'PRIVATE_SECRET' not in response.text
