"""One FastAPI application factory: health and shared HTTP infrastructure only."""
from contextlib import asynccontextmanager
from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse
from meettrace_contracts import ErrorResponse
from meettrace_contracts.health import CapabilityStatus, HealthCapabilities, HealthResponse
from .observability import RequestBoundary, app_logger
from .settings import RuntimeSettings, StartupConfigurationError
from .api_errors import ApiError, api_error_handler
from .meetings import meetings_router
from .uploads import UploadLimits
from .persistence import Database, Repository, FileStore
from .audio.runner import AudioRunner
from .summary_retry import SummaryRetries
from .processing.model_status import ModelStartupStatus

# Preserve only headers whose meaning survives replacement of an error body.
# Entity metadata, framing/hop-by-hop and arbitrary extension headers are dropped.
ERROR_PROTOCOL_HEADERS = frozenset({"allow", "www-authenticate", "proxy-authenticate", "retry-after",
                                    "accept-patch", "accept-post", "cache-control", "vary"})

def error_headers(headers,status_code=None):
    result={name:value for name,value in (headers or {}).items() if name.lower() in ERROR_PROTOCOL_HEADERS}
    if status_code==416:
        import re
        for name,value in (headers or {}).items():
            if name.lower()=='content-range' and re.fullmatch(r'bytes \*/[0-9]+',value):result['Content-Range']=value
    return result

ERROR_RESPONSES = {status:{"model":ErrorResponse} for status in (404, 405, 422, 500)}

class FoundationApp(FastAPI):
    async def __call__(self, scope, receive, send):
        # This boundary encloses Starlette's outer ServerErrorMiddleware too.
        await RequestBoundary(super().__call__, self.state.request_logger)(scope, receive, send)


def error_response(request, status_code, code, message, headers=None):
    error = ErrorResponse(code=code, message=message, request_id=getattr(request.state, "request_id", None))
    return JSONResponse(error.model_dump(mode="json"), status_code=status_code, headers=headers)


def create_app(settings: RuntimeSettings | None = None, *, summary_services=None, model_config=None, summary_config=None, _upload_limits: UploadLimits | None = None, _audio_enabled: bool = True, _audio_timeout: float = 120.0) -> FastAPI:
    """summary_services: explicit pipeline Services for HTTP summary retry; None in normal serving."""
    runtime = settings if settings is not None else RuntimeSettings.from_environment()
    config = runtime.public_config()  # fail explicitly before serving or allocating resources
    database_path, storage_path = runtime.persistence_paths()
    from .processing.config import ModelServiceConfig
    from .summary.config import SummaryServiceConfig
    processing = model_config if model_config is not None else ModelServiceConfig.from_environment()
    summaries = summary_config if summary_config is not None else SummaryServiceConfig.from_environment()
    if (processing.enabled or summaries.enabled) and summary_services is not None:
        raise StartupConfigurationError('Real model processing cannot be combined with separate demo services.')

    @asynccontextmanager
    async def lifespan(app):
        database = None
        try:
            database = Database(database_path)
            repository = Repository(database)
            files = FileStore(storage_path, repository)
        except Exception:
            if database is not None:
                database.close()
            raise StartupConfigurationError("Persistence initialization failed; check paths, ownership and schema.") from None
        app.state.database = database
        app.state.repository = repository
        app.state.files = files
        runner=None
        retries=None
        models=None
        summary_recovery=None
        try:
            try:
                runner=AudioRunner(repository,files,app.state.request_logger,timeout=_audio_timeout) if _audio_enabled else None
                app.state.audio_runner=runner
                if runner is not None:runner.start()
            except Exception:
                raise StartupConfigurationError('Audio preparation startup failed; check decoder and workspace.') from None
            if summaries.enabled:
                from .summary.retries import RealSummaryRetries
                retries=RealSummaryRetries(repository,summaries)
            else:
                from .summary.retries import SummaryRecovery
                summary_recovery=SummaryRecovery(repository)
                retries=SummaryRetries(repository,runner,summary_services)
            app.state.summary_retries=retries
            if processing.enabled:
                from .processing.runner import ModelRunner
                models=ModelRunner(repository,files,app.state.request_logger,processing,**({'summary_config':summaries} if summaries.enabled else {}))
                app.state.model_runner=models
                models.start()
            yield
        finally:
            try:
                # Stop model and summary subprocesses before closing persistence.
                if models is not None:models.close()
            finally:
                try:
                    if retries is not None:retries.close()
                finally:
                    try:
                        if summary_recovery is not None:summary_recovery.close()
                    finally:
                        try:
                            if runner is not None:runner.close()
                        finally:database.close()

    app = FoundationApp(title="MeetTrace", version="1.2.0", debug=False, lifespan=lifespan,
                        description="Meeting upload and saved-result queries with asynchronous audio preparation and opt-in isolated model processing.",
                        docs_url="/docs", redoc_url=None, openapi_url="/openapi.json", responses=ERROR_RESPONSES)
    app.state.upload_limits = _upload_limits if _upload_limits is not None else UploadLimits(file_bytes=config.audio.max_upload_bytes)
    app.add_exception_handler(ApiError,api_error_handler)
    app.state.audio_runner = None
    app.state.summary_retries = None
    app.state.model_runner = None
    app.state.database = None
    app.state.public_config = config
    app.state.runtime_settings = runtime
    app.state.request_logger = app_logger(runtime.log_level)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        # No errors()/input/ctx/body: validation errors can contain secrets.
        return error_response(request, 422, "invalid_request", "Request validation failed.")

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException):
        code = "internal_error" if exc.status_code >= 500 else "invalid_request"
        message = {404:"Route or resource not found.", 405:"Method not allowed."}.get(exc.status_code,
                    "Request could not be completed." if exc.status_code < 500 else "Internal server error.")
        # Preserve protocol headers such as Allow, Retry-After, WWW-Authenticate.
        # Do not echo arbitrary exception detail (may include paths or credentials).
        return error_response(request, exc.status_code, code, message, error_headers(exc.headers,exc.status_code))

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, exc: Exception):
        return error_response(request, 500, "internal_error", "Internal server error.")

    router = APIRouter(prefix=config.api_prefix)

    @router.get("/model-status", response_model=ModelStartupStatus, tags=["foundation"])
    async def model_startup_status():
        models = app.state.model_runner
        if models is None:
            return dict(state='disabled', downloaded_bytes=0, total_bytes=None)
        return models.model_status.snapshot()

    @router.get("/health", response_model=HealthResponse, tags=["foundation"])
    async def health():
        missing = CapabilityStatus(state="not_implemented", detail="Not implemented in the backend foundation.")
        database_ready = app.state.database is not None and app.state.database.ready()
        db_status = CapabilityStatus(state="ready" if database_ready else "not_ready", detail="SQLite is available." if database_ready else "SQLite is not available.")
        audio_ready=app.state.audio_runner is not None and app.state.audio_runner.available and app.state.audio_runner.thread is not None and app.state.audio_runner.thread.is_alive()
        audio_status=CapabilityStatus(state="ready" if audio_ready else "not_ready",detail="Audio decoder and preparation runner are available." if audio_ready else "Audio decoder or preparation runner is unavailable.")
        models=app.state.model_runner
        ready=bool(models is not None and models.available and models.thread is not None and models.thread.is_alive())
        def model_status(name):
            if models is None:return missing
            enabled=ready and models.readiness.get(name+'_ready',False)
            return CapabilityStatus(state='ready' if enabled else 'not_ready',detail=models.readiness['detail'])
        if summaries.enabled:
            from .summary.runtime import inspect_summary_readiness
            summary_ready=inspect_summary_readiness(summaries)
            summary_ready['ready']=bool(summary_ready['ready'] and app.state.summary_retries is not None and app.state.summary_retries.available and database_ready)
            summary_status=CapabilityStatus(state='ready' if summary_ready['ready'] else 'not_ready',detail=summary_ready['detail'])
        else:
            summary_status=CapabilityStatus(state='not_ready',detail='A real summary provider is not configured.') if models is not None else missing
        return HealthResponse(processing_ready=bool(ready and database_ready and audio_ready),
                              capabilities=HealthCapabilities(database=db_status, audio=audio_status, vad=model_status('vad'),
                                                               asr=model_status('asr'), speaker=model_status('speaker'), summary=summary_status))

    app.include_router(router)
    app.include_router(meetings_router(config.api_prefix))
    return app
