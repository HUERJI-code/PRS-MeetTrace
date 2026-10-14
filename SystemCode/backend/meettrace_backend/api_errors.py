"""Public domain errors; messages are fixed and never derived from input."""
from starlette.responses import JSONResponse
from meettrace_contracts import ErrorResponse

MESSAGES={
 'invalid_request':'Request validation failed.', 'unsupported_audio':'Unsupported audio extension.',
 'upload_too_large':'Uploaded file exceeds its byte limit.',
 'meeting_not_found':'Meeting does not exist.', 'result_not_ready':'Requested result is not ready.',
 'processing_failed':'Processing failed without a transcript.', 'summary_failed':'Summary generation failed.',
 'version_conflict':'The summary is stale for the current transcript.',
 'range_not_satisfiable':'Requested byte range is not satisfiable.',
}
class ApiError(Exception):
    def __init__(self,status,code,headers=None):
        self.status=status;self.code=code;self.headers=headers or {}

async def api_error_handler(request,exc):
    headers={k:v for k,v in exc.headers.items() if k.lower() in ('allow','retry-after')}
    if exc.status==416:
        value=exc.headers.get('Content-Range','')
        import re
        if re.fullmatch(r'bytes \*/[0-9]+',value):headers['Content-Range']=value
    obj=ErrorResponse(code=exc.code,message=MESSAGES[exc.code],request_id=request.state.request_id)
    return JSONResponse(obj.model_dump(mode='json'),status_code=exc.status,headers=headers)
