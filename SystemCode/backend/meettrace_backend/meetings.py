"""Meeting HTTP routes: upload, saved-result queries, audio, summary-only retry and export."""
from functools import partial
import re
from pydantic import BaseModel, ConfigDict
from fastapi import APIRouter, Request
from starlette.concurrency import run_in_threadpool
from starlette.responses import Response, StreamingResponse
from meettrace_contracts import (AcceptedResponse, MeetingListResponse, MeetingDetail, ProcessingStatus,
                                 TranscriptResult, SummaryResult, ErrorResponse, ListRequest,
                                 SummaryRetryRequest, ExportRequest, ExportResult, ExportDocument)
from .api_errors import ApiError
from .persistence import Missing, Corrupt, Conflict
from .persistence.repository import identifier
from .uploads import parsed_upload
from .exports import load_export, select_export

MIME={'wav':'audio/wav','flac':'audio/flac','mp3':'audio/mpeg','m4a':'audio/mp4'}
AUDIO_HEADERS={'Accept-Ranges':{'schema':{'type':'string','enum':['bytes']}},'Content-Length':{'schema':{'type':'integer','minimum':0},'description':'Returned body byte count.'}}
ERRORS={status:{'model':ErrorResponse} for status in (404,409,413,415,416,422,500,502)}
RETRY_BODY_BYTES=1024
REVISION_TEXT=re.compile(r'[1-9][0-9]{0,17}')  # canonical positive integer within SQLite's 64-bit range
EXPORT_QUERY={'parameters':[{'name':'format','in':'query','required':True,'schema':{'type':'string','enum':['json','txt']}},
    {'name':'transcript_revision','in':'query','required':True,'schema':{'type':'integer','minimum':1}},
    {'name':'summary_revision','in':'query','required':False,'schema':{'type':'integer','minimum':1},'description':'Omit to export the transcript only.'}]}
class ReadableContent(BaseModel):
    """Download-only models; online and frozen public contracts remain unchanged."""
    model_config = ConfigDict(extra='forbid')


class ReadableTurn(ReadableContent):
    speaker: str
    text: str


class ReadableAction(ReadableContent):
    text: str
    owner: str | None = None
    due_date: str | None = None


class ReadableSummary(ReadableContent):
    key_points: list[str]
    decisions: list[str]
    action_items: list[ReadableAction]


class ReadableExportDocument(ReadableContent):
    transcript: list[ReadableTurn]
    summary: ReadableSummary | None
    notice: str | None = None


EXPORT_DOWNLOAD={200:{'model':ExportDocument | ReadableExportDocument,'description':'readable-v1 links contain dialogue and complete selected summary only. Legacy links retain their original full ExportDocument or text.',
    'content':{'text/plain':{'schema':{'type':'string'}}},
    'headers':{'Content-Disposition':{'schema':{'type':'string'},'description':'attachment; filename="meettrace-readable.<format>" for readable-v1; legacy filename="meettrace-<meeting_id>-<export_id>.<format>"'}}}}

def export_request(request):
    values=query_values(request,('format','transcript_revision','summary_revision'))
    try:
        fields={'format':values['format'],'transcript_revision':values['transcript_revision']}
        if 'summary_revision' in values:fields['summary_revision']=values['summary_revision']
        for key in ('transcript_revision','summary_revision'):
            if key in fields:
                if not REVISION_TEXT.fullmatch(fields[key]):raise ValueError
                fields[key]=int(fields[key])
        return ExportRequest(**fields)
    except (KeyError,ValueError):raise ApiError(422,'invalid_request') from None

def query_values(request,allowed=()):
    result={}
    for key,value in request.query_params.multi_items():
        if key not in allowed or key in result:raise ApiError(422,'invalid_request')
        result[key]=value
    return result

def identifier_or_422(meeting_id):
    try:return identifier(meeting_id)
    except (ValueError,TypeError):raise ApiError(422,'invalid_request') from None

def meeting_key(request,meeting_id):
    query_values(request)
    return identifier_or_422(meeting_id)

def lookup(operation,*args):
    try:return operation(*args)
    except Missing:raise ApiError(404,'meeting_not_found') from None


def byte_range(value,size):
    match=re.fullmatch(r'bytes=([0-9]*)-([0-9]*)',value)
    if match is None or not any(match.groups()) or any(len(v)>19 for v in match.groups()):
        raise ApiError(416,'range_not_satisfiable',{'Content-Range':f'bytes */{size}'})
    first,last=match.groups()
    if not first:
        count=int(last)
        if count<=0:raise ApiError(416,'range_not_satisfiable',{'Content-Range':f'bytes */{size}'})
        return max(0,size-count),size-1
    start=int(first);end=min(int(last),size-1) if last else size-1
    if start>=size or end<start:
        raise ApiError(416,'range_not_satisfiable',{'Content-Range':f'bytes */{size}'})
    return start,end

class AudioStream(StreamingResponse):
    def __init__(self,file,start,end,media_type,status,headers):
        self.file=file
        def chunks():
            remaining=end-start+1
            file.seek(start)
            while remaining:
                block=file.read(min(65536,remaining))
                if not block:raise Corrupt('Original audio ended unexpectedly.')
                remaining-=len(block)
                yield block
        super().__init__(chunks(),status_code=status,media_type=media_type,headers=headers)

    async def __call__(self,scope,receive,send):
        try:
            await super().__call__(scope,receive,send)
        finally:
            # Covers failure before generator iteration, streaming and cancellation.
            self.file.close()

def prepare_audio(repository,files,meeting_id,ranges):
    file=None
    try:
        with repository.db.read() as c:
            repository._meeting(c,meeting_id)
            audio=repository._audio(c,meeting_id)
            if audio is None:raise ApiError(409,'result_not_ready')
            record=dict(c.execute("SELECT * FROM files WHERE meeting_id=? AND kind='original'",(meeting_id,)).fetchone())
            path=files._validate_record(record)  # bounded hash/size check before headers
            size=record['byte_size']
            if len(ranges)>1:raise ApiError(416,'range_not_satisfiable',{'Content-Range':f'bytes */{size}'})
            start,end=byte_range(ranges[0],size) if ranges else (0,size-1)
            file=path.open('rb')
            headers={'Accept-Ranges':'bytes','Content-Length':str(end-start+1)}
            if ranges:headers['Content-Range']=f'bytes {start}-{end}/{size}'
            return AudioStream(file,start,end,MIME[audio.format],206 if ranges else 200,headers)
    except BaseException:
        if file is not None:file.close()
        raise


def meetings_router(prefix):
    router=APIRouter(prefix=prefix+'/meetings',tags=['meetings'],responses=ERRORS)

    @router.post('',status_code=202,response_model=AcceptedResponse,openapi_extra={'requestBody':{'required':True,'content':{'multipart/form-data':{'schema':{'type':'object','additionalProperties':False,'required':['file'],'properties':{'file':{'type':'string','format':'binary'},'title':{'type':'string','minLength':1,'maxLength':200},'language':{'type':'string','enum':['en'],'default':'en'}}}}}}})
    async def upload(request:Request):
        query_values(request)
        async with parsed_upload(request,request.app.state.upload_limits) as (file,title):
            meeting_id,status=await run_in_threadpool(partial(request.app.state.files.create_uploaded,title,file.filename,file.file,max_bytes=request.app.state.upload_limits.file_bytes))
        return AcceptedResponse(meeting_id=meeting_id,status=status,status_url=f'{prefix}/meetings/{meeting_id}/status')

    @router.get('',response_model=MeetingListResponse,openapi_extra={'parameters':[{'name':'offset','in':'query','schema':{'type':'integer','minimum':0,'default':0}},{'name':'limit','in':'query','schema':{'type':'integer','minimum':1,'maximum':100,'default':20}}]})
    def listing(request:Request):
        values=query_values(request,('offset','limit'))
        for key,value in values.items():
            if not re.fullmatch(r'0|[1-9][0-9]*',value) or len(value)>19 or int(value)>9223372036854775807:raise ApiError(422,'invalid_request')
        try:query=ListRequest(**{key:int(value) for key,value in values.items()})
        except ValueError:raise ApiError(422,'invalid_request') from None
        return request.app.state.repository.http_list(query.offset,query.limit)

    @router.get('/{meeting_id}',response_model=MeetingDetail)
    def detail(request:Request,meeting_id:str):
        meeting_key(request,meeting_id)
        result=lookup(request.app.state.repository.http_detail,meeting_id)
        if result is None:raise ApiError(409,'result_not_ready')
        return result

    @router.get('/{meeting_id}/status',response_model=ProcessingStatus)
    def status(request:Request,meeting_id:str):
        meeting_key(request,meeting_id)
        return lookup(request.app.state.repository.get_status,meeting_id)

    @router.get('/{meeting_id}/transcript',response_model=TranscriptResult)
    def transcript(request:Request,meeting_id:str):
        meeting_key(request,meeting_id)
        status,result=lookup(request.app.state.repository.http_result,meeting_id,'transcript')
        if result is None:raise ApiError(422,'processing_failed') if status.status=='failed' else ApiError(409,'result_not_ready')
        return result

    @router.post('/{meeting_id}/cancel',status_code=202,response_model=AcceptedResponse)
    async def cancel_processing(request:Request,meeting_id:str):
        meeting_key(request,meeting_id)
        # This action has no body; reject unexpected inputs with a bounded read.
        async for chunk in request.stream():
            if chunk:raise ApiError(422,'invalid_request')
        await run_in_threadpool(lookup,request.app.state.repository.get_status,meeting_id)
        retries=request.app.state.summary_retries
        if retries is not None and hasattr(retries,'cancel'):
            try:
                status=await run_in_threadpool(lookup,retries.cancel,meeting_id)
            except Conflict:
                raise ApiError(409,'version_conflict') from None
            if status is not None:
                return AcceptedResponse(meeting_id=meeting_id,status=status,status_url=f'{prefix}/meetings/{meeting_id}/status')
        models=request.app.state.model_runner
        if models is None:raise ApiError(409,'result_not_ready')
        try:
            status=await run_in_threadpool(lookup,models.queue.cancel,meeting_id)
        except Conflict:
            raise ApiError(409,'version_conflict') from None
        return AcceptedResponse(meeting_id=meeting_id,status=status,status_url=f'{prefix}/meetings/{meeting_id}/status')

    @router.get('/{meeting_id}/summary',response_model=SummaryResult)
    def summary(request:Request,meeting_id:str):
        meeting_key(request,meeting_id)
        status,result=lookup(request.app.state.repository.http_result,meeting_id,'summary')
        if status.summary_status=='failed':raise ApiError(502,'summary_failed')
        if status.summary_status=='stale':raise ApiError(409,'version_conflict')
        if result is None:raise ApiError(409,'result_not_ready')
        return result

    @router.post('/{meeting_id}/summary/retry',status_code=202,response_model=AcceptedResponse,openapi_extra={'requestBody':{'required':True,'content':{'application/json':{'schema':SummaryRetryRequest.model_json_schema()}}}})
    async def retry_summary(request:Request,meeting_id:str):
        meeting_key(request,meeting_id)
        if request.headers.get('content-type','').split(';')[0].strip().lower()!='application/json':raise ApiError(422,'invalid_request')
        body=b''
        async for chunk in request.stream():  # actual byte cap; Content-Length is not trusted
            body+=chunk
            if len(body)>RETRY_BODY_BYTES:raise ApiError(422,'invalid_request')
        # Strict contract model: "1", 1.0 or true are not revisions, unknown fields are rejected.
        try:retry=SummaryRetryRequest.model_validate_json(body)
        except ValueError:raise ApiError(422,'invalid_request') from None
        retries=request.app.state.summary_retries
        if retries is None:raise ApiError(409,'result_not_ready')
        status=await run_in_threadpool(lookup,retries.start,meeting_id,retry.transcript_revision)
        return AcceptedResponse(meeting_id=meeting_id,status=status,status_url=f'{prefix}/meetings/{meeting_id}/status')

    @router.get('/{meeting_id}/export',response_model=ExportResult,openapi_extra=EXPORT_QUERY)
    def export(request:Request,meeting_id:str):
        identifier_or_422(meeting_id)
        query=export_request(request)
        return lookup(select_export,request.app.state.repository,meeting_id,query)

    @router.get('/{meeting_id}/exports/{export_id}',response_class=Response,responses=EXPORT_DOWNLOAD)
    def download_export(request:Request,meeting_id:str,export_id:str):
        meeting_key(request,meeting_id)
        body,media_type,name=lookup(load_export,request.app.state.repository,meeting_id,export_id)
        return Response(body,media_type=media_type,headers={'Content-Disposition':f'attachment; filename="{name}"'})

    @router.get('/{meeting_id}/audio',response_class=StreamingResponse,openapi_extra={'parameters':[{'name':'Range','in':'header','required':False,'description':'Single bytes=start-end, bytes=start- or bytes=-suffix range.','schema':{'type':'string'}}]},responses={200:{'headers':AUDIO_HEADERS,'content':{mime:{'schema':{'type':'string','format':'binary'}} for mime in MIME.values()}},206:{'description':'Single byte range','headers':{**AUDIO_HEADERS,'Content-Range':{'schema':{'type':'string','pattern':r'^bytes [0-9]+-[0-9]+/[0-9]+$'}}},'content':{mime:{'schema':{'type':'string','format':'binary'}} for mime in MIME.values()}},416:{'model':ErrorResponse,'headers':{'Content-Range':{'schema':{'type':'string','pattern':r'^bytes \*/[0-9]+$'},'description':'Unsatisfied range: bytes */original_size.'},'Content-Length':{'schema':{'type':'integer','minimum':0},'description':'JSON error body length, not the original file length.'}}}})
    def audio(request:Request,meeting_id:str):
        meeting_key(request,meeting_id)
        return lookup(prepare_audio,request.app.state.repository,request.app.state.files,meeting_id,request.headers.getlist('range'))

    return router
