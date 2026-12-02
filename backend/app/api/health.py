import time

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.rbac import has_permission
from app.services.alert_rules import rules_overview
from app.core.startup import check_runtime
from app.database.session import database_health, get_db

router = APIRouter(tags=["system"])


@router.get("/health")
def health(db: Session = Depends(get_db), settings: Settings = Depends(get_settings)) -> dict:
    """Liveness + dependency check used by the dashboard status indicator."""
    try:
        db.execute(text("SELECT 1"))
        db_ok = True
    except Exception:
        db_ok = False

    return {
        "status": "ok" if db_ok else "degraded",
        "app": settings.app_name,
        "version": settings.app_version,
        "database": "ok" if db_ok else "unavailable",
        # Reported honestly: the model file is only needed from Milestone 3.
        "model_present": settings.model_file.exists(),
    }


@router.get("/health/live")
def liveness() -> dict:
    """Process liveness only: answers if the event loop is running. No dependency is touched, so it never blocks or flaps."""
    return {"status": "alive"}


@router.get("/health/ready")
def readiness(request: Request, settings: Settings = Depends(get_settings)):
    """Readiness for traffic: database round trip, writable storage, free disk, model file, and camera/worker health.
    HTTP 503 when the system cannot do its job (database down, storage unwritable, disk below the minimum, model stuck);
    warnings (e.g. a missing model, a camera that is Offline) are reported but do not fail readiness on their own."""
    checks: dict = {}
    problems: list[str] = []
    db = database_health()
    checks["database"] = db
    if not db["ok"]:
        problems.append("database unavailable")
    rep = check_runtime(settings)
    checks["storage"] = {"writable": not rep.errors, "free_disk_mb": rep.free_disk_mb, "min_free_disk_mb": settings.min_free_disk_mb}
    problems += rep.errors
    if rep.free_disk_mb is not None and rep.free_disk_mb < settings.min_free_disk_mb:
        problems.append(f"free disk {rep.free_disk_mb} MB is below the minimum {settings.min_free_disk_mb} MB")
    checks["model"] = {"present": settings.model_file.exists()}
    manager = getattr(request.app.state, "camera_manager", None)
    if manager is not None:
        workers = manager.health()
        checks["cameras"] = workers
        if workers["inference_stuck"]:
            problems.append("the shared detector has been running one inference far longer than the timeout")
        if workers["unhealthy"]:
            problems.append(f"camera workers not making progress: {sorted(workers['unhealthy'])}")
    analyses = getattr(request.app.state, "analysis_manager", None)
    if analyses is not None and hasattr(analyses, "active_count"):
        checks["analyses"] = {"running": analyses.active_count()}
    started = getattr(request.app.state, "started_at", None)
    body = {"status": "ready" if not problems else "not_ready", "problems": problems, "warnings": rep.warnings, "checks": checks,
            "uptime_s": round(time.time() - started, 1) if started else None, "version": settings.app_version}
    user = getattr(request.state, "user", None)
    if user is None or not has_permission(user.role, "audit.view"):
        # The probe is public (load balancers use it), so anonymous callers only learn whether the server is ready, not why.
        body = {"status": body["status"], "version": body["version"]}
    return JSONResponse(status_code=200 if not problems else 503, content=body, headers={"Cache-Control": "no-store"})


@router.get("/system/settings")
def system_settings(settings: Settings = Depends(get_settings)) -> dict:
    """Read-only, non-sensitive view of the active configuration for the Settings page.
    Values come from environment variables at startup; filesystem paths and the database URL are omitted."""
    tracker = settings.tracker_config
    return {
        "app": {"name": settings.app_name, "version": settings.app_version, "log_format": settings.log_format},
        "analysis": {
            "model": settings.model_file.name, "model_present": settings.model_file.exists(),
            "confidence_threshold": settings.confidence_threshold, "iou_threshold": settings.iou_threshold,
            "inference_size": settings.inference_size, "frame_skip": settings.frame_skip,
            "device": settings.device, "allowed_classes": list(settings.allowed_class_list),
        },
        "tracking": {
            "enabled_by_default": settings.tracking_enabled, "tracker": "ByteTrack",
            "track_high_thresh": tracker.track_high_thresh, "track_low_thresh": tracker.track_low_thresh,
            "new_track_thresh": tracker.new_track_thresh, "track_buffer": tracker.track_buffer,
            "match_thresh": tracker.match_thresh, "fuse_score": tracker.fuse_score,
            "duplicate_iou": tracker.duplicate_iou, "history_length": tracker.history_length,
        },
        "zones": {
            "enter_frames": settings.zone_enter_frames, "exit_frames": settings.zone_exit_frames,
            "max_zones_per_video": settings.max_zones_per_video,
            "max_stored_zone_events": settings.max_stored_zone_events,
        },
        "lines": {
            "margin_px": settings.line_margin_px, "highlight_frames": settings.line_highlight_frames,
            "max_lines_per_video": settings.max_lines_per_video,
            "max_stored_line_events": settings.max_stored_line_events,
        },
        "alerts": {
            "min_severity": settings.alert_min_severity, "max_incident_alerts": settings.max_incident_alerts,
            "rules": rules_overview(),
        },
        "system": {
            "max_upload_size_mb": settings.max_upload_size_mb,
            "database": settings.sqlalchemy_url.split(":", 1)[0],
            "cors_origins": settings.cors_origin_list,
        },
    }
