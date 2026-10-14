"""Per-app JSON logs and request boundary; never log untrusted exception text."""
import json
import logging
import re
import time
from uuid import uuid4
from starlette.responses import JSONResponse
from meettrace_contracts import ErrorResponse

REQUEST_ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z")

class SafeServerFilter(logging.Filter):
    """CLI-only Uvicorn filter removes exception text and stack information."""
    def filter(self, record):
        if record.exc_info or record.stack_info:
            record.msg = "ASGI failure; see application request_id logs."
            record.args = ()
            record.exc_info = None
            record.exc_text = None
            record.stack_info = None
        return True

class SanitizedRequestFailure(RuntimeError):
    pass

def app_logger(level: str) -> logging.Logger:
    # Construct directly: do not register/configure global loggers or root handlers.
    logger = logging.Logger("meettrace.request", getattr(logging, level))
    logger.propagate = False
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(handler)
    return logger

def request_id(scope):
    values = [v.decode("latin-1") for k, v in scope.get("headers", []) if k.lower() == b"x-request-id"]
    if len(values) == 1 and REQUEST_ID_PATTERN.fullmatch(values[0]):
        return values[0]
    return "req_" + uuid4().hex

class RequestBoundary:
    def __init__(self, application, logger):
        self.application = application
        self.logger = logger

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            async def safe_lifespan_send(message):
                if message["type"] in ("lifespan.startup.failed", "lifespan.shutdown.failed"):
                    message = dict(message, message="MeetTrace persistence startup/shutdown failed; check runtime paths, storage ownership and database schema.")
                await send(message)
            return await self.application(scope, receive, safe_lifespan_send)
        if scope["type"] != "http":
            return await self.application(scope, receive, send)
        correlation = request_id(scope)
        scope.setdefault("state", {})["request_id"] = correlation
        started = False
        status = 500
        failure = False
        began = time.perf_counter()

        async def response_send(message):
            nonlocal started, status
            if message["type"] == "http.response.start":
                started = True
                status = message["status"]
                headers = [(k, v) for k, v in message.get("headers", []) if k.lower() != b"x-request-id"]
                message = dict(message, headers=headers + [(b"x-request-id", correlation.encode("ascii"))])
            await send(message)

        try:
            await self.application(scope, receive, response_send)
        except Exception:
            failure = True
            if not started:
                error = ErrorResponse(code="internal_error", message="Internal server error.", request_id=correlation)
                await JSONResponse(error.model_dump(mode="json"), status_code=500)(scope, receive, response_send)
            elif status < 500:
                # An already-sent response cannot be replaced (e.g. background task).
                # Propagate a safe failure instead of hiding it as a successful task.
                raise SanitizedRequestFailure("Request failed after response started.") from None
            # Starlette re-raises after our public 500 handler; prevent the original
            # secret-bearing exception from reaching Uvicorn's traceback logger.
        finally:
            method = scope.get("method", "")
            if method not in {"GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS", "TRACE", "CONNECT"}:
                method = "OTHER"
            route = scope.get("route")
            route_path = getattr(route, "path", "<unmatched>")
            failure = failure or status >= 500
            record = {"event":"request_failed" if failure else "request_completed", "request_id":correlation,
                      "method":method, "path":route_path, "status":status,
                      "duration_ms":round((time.perf_counter() - began) * 1000, 3)}
            self.logger.log(logging.ERROR if failure else logging.INFO, json.dumps(record, ensure_ascii=True))
