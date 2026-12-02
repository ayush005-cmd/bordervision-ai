"""FastAPI application entry point."""
import logging
import time
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api import admin, alerts, analysis, analytics, auth, cameras, health, incidents, lines, videos, zones
from app.api.deps import authorize
from app.core.config import get_settings
from app.core.http import install_http_hardening
from app.core.logging import configure_logging, log_event
from app.core.startup import check_runtime
from app.database.session import SessionLocal, checkpoint_wal, init_db
from app.services import auth_service
from app.services.maintenance import sweep_orphans
from app.services.analysis_manager import AnalysisManager
from app.services.camera_manager import CameraManager
from app.services.detection_backend import YoloBackend
from app.services.errors import ServiceError

configure_logging(get_settings().log_format)
logger = logging.getLogger("app")


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    # Refuse to start on a configuration that cannot work (unwritable storage, contradictory timings); warn about the rest.
    report = check_runtime(settings)
    for w in report.warnings:
        log_event(logger, logging.WARNING, "config_warning", detail=w)
    if report.errors:
        for e in report.errors:
            log_event(logger, logging.ERROR, "config_error", detail=e)
        raise RuntimeError("Invalid configuration: " + " | ".join(report.errors))
    init_db()
    try:
        sweep_orphans(settings, SessionLocal)
    except Exception:                                   # housekeeping must never block start-up
        logger.warning("Storage sweep failed", exc_info=True)

    try:                                                # accounts: first admin from the environment, old sessions out
        with app.state.camera_manager._session_factory() as db:      # the app's own session factory (tests substitute theirs)
            if auth_service.bootstrap_admin(db, settings):
                log_event(logger, logging.WARNING, "bootstrap_admin_created", username=settings.bootstrap_admin_username)
            auth_service.purge_old_sessions(db)
    except Exception:
        logger.warning("Account start-up tasks failed", exc_info=True)

    manager: AnalysisManager = app.state.analysis_manager
    stale = manager.mark_stale_as_failed()
    if stale:
        logger.warning("Marked %d analysis job(s) as failed after restart", stale)

    live_stale = app.state.camera_manager.reset_after_restart()
    if live_stale:
        logger.warning("Closed %d live camera session(s) left running by a restart", live_stale)

    app.state.started_at = time.time()
    logger.info("Started %s v%s", settings.app_name, settings.app_version)
    yield
    t0 = time.monotonic()
    log_event(logger, logging.INFO, "shutdown_started")
    budget = settings.shutdown_timeout_s
    app.state.camera_manager.shutdown(timeout=budget)   # live cameras first: they hold OpenCV handles and threads
    manager.shutdown(timeout=max(1.0, budget - (time.monotonic() - t0)))
    checkpointed = checkpoint_wal()
    log_event(logger, logging.INFO, "shutdown_complete", seconds=round(time.monotonic() - t0, 2), wal_checkpointed=checkpointed)


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="Prototype video-analytics platform (detection, tracking, zones, alerts).",
        lifespan=lifespan,
        dependencies=[Depends(authorize)],              # every route is authenticated and authorised against core.rbac
    )
    # One manager per app instance (not a module-level singleton), so tests that
    # create several apps never share background jobs or a detection backend.
    app.state.analysis_manager = AnalysisManager(
        session_factory=SessionLocal, backend=YoloBackend(settings), settings=settings
    )
    app.state.camera_manager = CameraManager(
        session_factory=SessionLocal, backend=app.state.analysis_manager._backend, settings=settings)
    app.add_middleware(
        CORSMiddleware,
        expose_headers=["X-Request-ID", "ETag"],
        allow_origins=settings.cors_origin_list,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    install_http_hardening(app, settings)

    @app.exception_handler(ServiceError)
    async def _service_error(_req: Request, exc: ServiceError):
        content = {"detail": exc.message}
        if exc.code:
            content["code"] = exc.code
        headers = {"Retry-After": str(exc.retry_after)} if getattr(exc, "retry_after", None) else None
        return JSONResponse(status_code=exc.status_code, content=content, headers=headers)

    @app.middleware("http")
    async def _reject_oversized_uploads(request: Request, call_next):
        # Reject before the body is read when the client declares a huge size.
        # (The service also enforces the limit while writing, which covers
        # clients that omit or falsify Content-Length.)
        if request.method == "POST" and request.url.path == "/api/videos":
            declared = request.headers.get("content-length")
            if declared and declared.isdigit():
                # Multipart framing adds a little overhead beyond the file itself.
                if int(declared) > settings.max_upload_size_bytes + 64 * 1024:
                    limit = settings.max_upload_size_mb
                    return JSONResponse(
                        status_code=413,
                        content={"detail": f"File too large. Maximum allowed size is {limit} MB."},
                    )
        return await call_next(request)

    app.include_router(health.router, prefix="/api")
    app.include_router(auth.router, prefix="/api")
    app.include_router(admin.router, prefix="/api")
    app.include_router(videos.router, prefix="/api")
    app.include_router(analysis.router, prefix="/api")
    app.include_router(zones.router, prefix="/api")
    app.include_router(lines.router, prefix="/api")
    app.include_router(alerts.router, prefix="/api")
    app.include_router(incidents.router, prefix="/api")
    app.include_router(analytics.router, prefix="/api")
    app.include_router(cameras.router, prefix="/api")
    return app


app = create_app()
