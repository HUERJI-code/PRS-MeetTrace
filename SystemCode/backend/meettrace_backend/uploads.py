"""Bound multipart file/text/header/envelope bytes while they arrive."""
from contextlib import asynccontextmanager
from dataclasses import dataclass
import logging
from pathlib import PurePath
import re
from python_multipart import MultipartParser
from python_multipart.multipart import parse_options_header
from starlette.formparsers import MultiPartParser, MultiPartException
from starlette.datastructures import FormData, UploadFile
from starlette.requests import ClientDisconnect
from pydantic import ValidationError
from meettrace_contracts import UploadMetadata
from .api_errors import ApiError

@dataclass(frozen=True)
class UploadLimits:
    file_bytes: int=209715200
    overhead_bytes: int=32768
    text_bytes: int=4096
    header_bytes: int=8192
    chunk_bytes: int=65536

    def __post_init__(self):
        caps={'file_bytes':209715200,'overhead_bytes':32768,'text_bytes':4096,'header_bytes':8192,'chunk_bytes':65536}
        if any(type(getattr(self,name)) is not int or not 1<=getattr(self,name)<=cap for name,cap in caps.items()):
            raise ValueError('Upload limits may only lower the fixed production caps.')

class BoundedParser(MultiPartParser):
    def __init__(self,headers,stream,limits):
        super().__init__(headers,stream,max_files=1,max_fields=2,max_part_size=limits.text_bytes)
        self.limits=limits;self.seen=set();self.file_size=0;self.header_size=0;self.complete=False

    def on_part_begin(self):
        self.header_size=0
        super().on_part_begin()

    def on_header_field(self,data,start,end):
        self.header_size+=end-start
        if self.header_size>self.limits.header_bytes:raise ApiError(422,'invalid_request')
        super().on_header_field(data,start,end)

    def on_header_value(self,data,start,end):
        self.header_size+=end-start
        if self.header_size>self.limits.header_bytes:raise ApiError(422,'invalid_request')
        super().on_header_value(data,start,end)

    def on_header_end(self):
        if len(self._current_part.item_headers)>=16:raise ApiError(422,'invalid_request')
        field=self._current_partial_header_name.lower()
        if any(name==field for name,value in self._current_part.item_headers):raise ApiError(422,'invalid_request')
        super().on_header_end()

    def on_headers_finished(self):
        disposition,options=parse_options_header(self._current_part.content_disposition)
        name=options.get(b'name',b'').decode('utf-8','strict')
        if disposition.lower()!=b'form-data' or name not in ('file','title','language') or name in self.seen:
            raise ApiError(422,'invalid_request')
        self.seen.add(name)
        is_file=b'filename' in options
        if is_file!=(name=='file'):raise ApiError(422,'invalid_request')
        if is_file:
            filename=options[b'filename'].decode('utf-8','strict')
            if not filename.strip() or len(filename)>255 or any(ord(c)<32 for c in filename):raise ApiError(422,'invalid_request')
            if PurePath(filename).suffix.lower() not in ('.wav','.flac','.mp3','.m4a'):raise ApiError(415,'unsupported_audio')
        super().on_headers_finished()

    def on_part_data(self,data,start,end):
        if self._current_part.file is not None:
            self.file_size+=end-start
            if self.file_size>self.limits.file_bytes:raise ApiError(413,'upload_too_large')
        super().on_part_data(data,start,end)

    def on_end(self):
        self.complete=True

    async def parse(self):
        media,options=parse_options_header(self.headers.get('content-type',''))
        boundary=options.get(b'boundary',b'')
        if media.lower()!=b'multipart/form-data' or not re.fullmatch(rb"[A-Za-z0-9'()+_,./:=? -]{1,70}",boundary) or boundary.endswith(b' '):
            raise ApiError(422,'invalid_request')
        self._charset='utf-8'
        callbacks={name:getattr(self,name) for name in ('on_part_begin','on_part_data','on_part_end','on_header_field','on_header_value','on_header_end','on_headers_finished','on_end')}
        parser=MultipartParser(boundary,callbacks)
        # A per-parser logger prevents malformed input from reaching global logs.
        parser.logger=logging.Logger('meettrace.multipart',logging.CRITICAL)
        try:
            total=0
            async for incoming in self.stream:
                for index in range(0,len(incoming),self.limits.chunk_bytes):
                    piece=incoming[index:index+self.limits.chunk_bytes]
                    parser.write(piece)
                    total+=len(piece)
                    if total-self.file_size>self.limits.overhead_bytes:raise ApiError(422,'invalid_request')
                    for part,data in self._file_parts_to_write:
                        await part.file.write(data)
                    for part in self._file_parts_to_finish:
                        await part.file.seek(0)
                    self._file_parts_to_write.clear();self._file_parts_to_finish.clear()
            parser.finalize()
            if not self.complete or 'file' not in self.seen or self.file_size==0:raise ApiError(422,'invalid_request')
            return FormData(self.items)
        except BaseException:
            for file in self._files_to_close_on_error:file.close()
            raise

@asynccontextmanager
async def parsed_upload(request,limits):
    if len(request.headers.getlist('content-type'))!=1:raise ApiError(422,'invalid_request')
    if len(request.headers.get('content-type',''))>512:raise ApiError(422,'invalid_request')
    parser=BoundedParser(request.headers,request.stream(),limits)
    form=None
    try:
        try:
            form=await parser.parse()
            data={k:v for k,v in form.multi_items() if k!='file'}
            metadata=UploadMetadata.model_validate(data)
            file=form['file']
            title=metadata.title if metadata.title is not None else file.filename
            if len(title)>200:raise ApiError(422,'invalid_request')
        except ApiError:raise
        except (MultiPartException,ClientDisconnect,UnicodeError,ValueError,ValidationError):
            raise ApiError(422,'invalid_request') from None
        yield file,title
    finally:
        # Successful parse + validation failure and cancellation also close handles.
        for file in parser._files_to_close_on_error:file.close()
