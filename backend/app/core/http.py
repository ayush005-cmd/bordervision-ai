"""HTTP-level hardening (Milestone 11): request ids, access/slow-request logging and safe error responses.

* Every request gets an `X-Request-ID` (the client's, if it is a sane token, else a new one) that is echoed in the response and
  attached to every log line written while the request runs, so one failing call can be traced through the logs.
* Unexpected exceptions return a JSON 500 that carries the request id and no internals; the traceback goes to the log only.
* A locked or unavailable database returns 503 with `Retry-After` instead of a 500, because retrying is the right client action.
* Frame polling and health probes are logged at DEBUG, everything else at INFO, anything slower than `SLOW_REQUEST_MS` at WARNING.
"""
from __future__ import annotations

import logging
import re
import time
import uuid
from contextvars import ContextVar

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError, TimeoutError as PoolTimeoutError

from app.core.config import Settings, get_settings
from app.core.logging import log_event

logger = logging.getLogger("app.http")
request_id_var: ContextVar[str] = ContextVar("request_id", default="-")
_SAFE_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")
_QUIET = re.compile(r"^/api/(health(/.*)?|cameras/\d+/(frame|snapshot)|live/status)$")


class RequestIdFilter(logging.Filter):
    """Adds the current request id to every log record (so both formatters can print it)."""

    def filter(self, record: logging.LogRecord) -> bool:
        rid = request_id_var.get()
        if rid != "-":
            fields = dict(getattr(record, "fields", None) or {})
            fields.setdefault("request_id", rid)
            record.fields = fields
        return True


def _rid(request: Request) -> str:
    return getattr(request.state, "request_id", None) or request_id_var.get()


class RequestContextMiddleware:
    """Pure ASGI middleware (no per-request task or body re-streaming, which BaseHTTPMiddleware adds; measured at ~3 ms per request).

    Assigns the request id, enforces the JSON body-size limit, adds `X-Request-ID` to the response and writes the access log."""

    def __init__(self, app, settings: Settings):
        self.app, self.settings = app, settings

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope.get("headers", [])}
        supplied = headers.get("x-request-id", "")
        rid = supplied if _SAFE_ID.match(supplied) else uuid.uuid4().hex[:16]
        method, path = scope["method"], scope["path"]
        scope.setdefault("state", {})["request_id"] = rid       # exception handlers run outside this context: keep it on the request too
        token = request_id_var.set(rid)
        start = time.perf_counter()
        status = {"code": 500}

        async def send_with_id(message):
            if message["type"] == "http.response.start":
                status["code"] = message["status"]
                message.setdefault("headers", []).append((b"x-request-id", rid.encode("latin-1")))
            await send(message)

        try:
            declared = headers.get("content-length", "")
            if method in ("POST", "PUT", "PATCH") and declared.isdigit() and path != "/api/videos" and int(declared) > self.settings.max_json_body_kb * 1024:
                response = JSONResponse(status_code=413, content={"detail": f"The request body is too large (limit {self.settings.max_json_body_kb} KB).", "request_id": rid})
                await response(scope, receive, send_with_id)
                return
            await self.app(scope, receive, send_with_id)
        finally:
            ms = (time.perf_counter() - start) * 1000
            slow = ms >= get_settings().slow_request_ms        # read live so the threshold can be tuned without rebuilding the app
            level = logging.WARNING if slow else (logging.DEBUG if _QUIET.match(path) else logging.INFO)
            if logger.isEnabledFor(level):
                log_event(logger, level, "slow_request" if slow else "request", method=method, path=path, status=status["code"], ms=round(ms, 1))
            request_id_var.reset(token)


def install_http_hardening(app: FastAPI, settings: Settings) -> None:
    logging.getLogger().addFilter(RequestIdFilter())
    for handler in logging.getLogger().handlers:
        handler.addFilter(RequestIdFilter())

    app.add_middleware(RequestContextMiddleware, settings=settings)

    @app.exception_handler(OperationalError)
    async def _db_unavailable(request: Request, exc: OperationalError):
        log_event(logger, logging.ERROR, "database_unavailable", error=type(exc.orig).__name__ if getattr(exc, "orig", None) else "OperationalError")
        return JSONResponse(status_code=503, headers={"Retry-After": "2"}, content={"detail": "The database is busy or unavailable. Retry shortly.", "request_id": _rid(request)})

    @app.exception_handler(PoolTimeoutError)
    async def _pool_exhausted(request: Request, _exc: PoolTimeoutError):
        return JSONResponse(status_code=503, headers={"Retry-After": "2"}, content={"detail": "The server is at capacity. Retry shortly.", "request_id": _rid(request)})

    @app.exception_handler(OverflowError)
    async def _out_of_range(request: Request, _exc: OverflowError):
        # e.g. /cameras/99999999999999999999: larger than any database integer, so it cannot exist and cannot be queried
        return JSONResponse(status_code=422, content={"detail": "A numeric value is outside the supported range.", "request_id": _rid(request)})

    @app.exception_handler(RecursionError)
    async def _too_deep(request: Request, _exc: RecursionError):
        # e.g. a JSON document nested thousands of levels deep: it cannot be parsed, so it is the client's error
        return JSONResponse(status_code=422, content={"detail": "The request body is nested too deeply.", "request_id": _rid(request)})

    @app.exception_handler(Exception)
    async def _unexpected(request: Request, exc: Exception):
        log_event(logger, logging.ERROR, "unhandled_exception", exc_info=True, method=request.method, path=request.url.path, error=type(exc).__name__)
        return JSONResponse(status_code=500, content={"detail": "Internal server error.", "request_id": _rid(request)})
