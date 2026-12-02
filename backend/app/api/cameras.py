"""Camera, live status and cross-camera endpoints (Milestone 10). Responses never contain credentials."""
import cv2
from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import audit
from app.core.config import Settings, get_settings
from app.core.rbac import has_permission
from app.database.session import get_db
from app.models.line import Line
from app.models.zone import Zone
from app.schemas.camera import CameraCreate, CameraLinkCreate, CameraUpdate
from app.schemas.line import LineCreate, LineOut
from app.schemas.zone import ZoneCreate, ZoneOut
from app.services import camera_service as cs
from app.services import correlation_service, line_service, zone_service
from app.services.camera_manager import CameraManager
from app.services.errors import ServiceError

router = APIRouter(tags=["cameras"])
NO_STORE = {"Cache-Control": "no-store"}


def get_camera_manager(request: Request) -> CameraManager:
    return request.app.state.camera_manager


def _view(db: Session, manager: CameraManager, cam, runtimes: dict | None = None, request: Request | None = None) -> dict:
    out = _view_raw(db, manager, cam, runtimes)
    user = getattr(request.state, "user", None) if request is not None else None
    if user is not None and not has_permission(user.role, "camera.manage"):
        out["source"] = ""                                  # network addresses of cameras are for the people who configure them
    return out


def _view_raw(db: Session, manager: CameraManager, cam, runtimes: dict | None = None) -> dict:
    rt = (runtimes or {}).get(cam.id) if runtimes is not None else manager.runtime(cam.id)
    zones = db.scalar(select(func.count()).select_from(Zone).where(Zone.camera_id == cam.id)) or 0
    lines = db.scalar(select(func.count()).select_from(Line).where(Line.camera_id == cam.id)) or 0
    return cs.camera_to_dict(cam, rt, zones=zones, lines=lines)


def _jpeg(image, quality: int = 75) -> Response:
    ok, buf = cv2.imencode(".jpg", image, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        raise ServiceError("Could not encode the image.", 500)
    return Response(buf.tobytes(), media_type="image/jpeg", headers=NO_STORE)


# ------------------------------------------------------------------ registry
@router.get("/cameras")
def list_cameras(request: Request, db: Session = Depends(get_db), manager: CameraManager = Depends(get_camera_manager)):
    runtimes = manager.runtimes()
    return [_view(db, manager, c, runtimes, request) for c in cs.list_cameras(db)]


@router.post("/cameras", status_code=201)
def create_camera(body: CameraCreate, request: Request, db: Session = Depends(get_db), settings: Settings = Depends(get_settings),
                  manager: CameraManager = Depends(get_camera_manager)):
    cam = cs.create_camera(db, body, settings)
    audit(request, db, "camera.create", target_type="camera", target_id=cam.id,
          detail={"name": cam.name, "source_type": cam.source_type, "has_credentials": bool(cam.auth_user or cam.auth_password)})
    return _view(db, manager, cam)


@router.get("/cameras/{camera_id}")
def get_camera(camera_id: int, request: Request, db: Session = Depends(get_db), manager: CameraManager = Depends(get_camera_manager)):
    return _view(db, manager, cs.get_camera(db, camera_id), request=request)


@router.put("/cameras/{camera_id}")
def update_camera(camera_id: int, body: CameraUpdate, request: Request, db: Session = Depends(get_db), settings: Settings = Depends(get_settings),
                  manager: CameraManager = Depends(get_camera_manager)):
    """Partial update. Source, credentials, settings and zone/line changes apply the next time the camera starts."""
    cam = cs.update_camera(db, camera_id, body, settings)
    sent = set(body.model_dump(exclude_unset=True))
    audit(request, db, "camera.update", target_type="camera", target_id=cam.id,
          detail={"fields": sorted(sent - {"username", "password"}), "login_changed": bool(sent & {"username", "password"})})
    if not cam.enabled:
        manager.stop(cam.id)
        db.refresh(cam)
    return _view(db, manager, cam)


@router.delete("/cameras/{camera_id}", status_code=204)
def delete_camera(camera_id: int, request: Request, db: Session = Depends(get_db), manager: CameraManager = Depends(get_camera_manager)):
    cam = cs.get_camera(db, camera_id)
    name = cam.name
    manager.stop(camera_id)
    cs.delete_camera(db, camera_id)
    audit(request, db, "camera.delete", target_type="camera", target_id=camera_id, detail={"name": name})


# ------------------------------------------------------------------ lifecycle
@router.post("/cameras/{camera_id}/start")
def start_camera(camera_id: int, request: Request, db: Session = Depends(get_db), manager: CameraManager = Depends(get_camera_manager)):
    manager.start(db, camera_id)
    audit(request, db, "camera.start", target_type="camera", target_id=camera_id)
    return _view(db, manager, cs.get_camera(db, camera_id), request=request)


@router.post("/cameras/{camera_id}/stop")
def stop_camera(camera_id: int, request: Request, db: Session = Depends(get_db), manager: CameraManager = Depends(get_camera_manager)):
    cam = cs.get_camera(db, camera_id)
    manager.stop(camera_id)
    audit(request, db, "camera.stop", target_type="camera", target_id=camera_id)
    db.refresh(cam)
    return _view(db, manager, cam, request=request)


@router.post("/cameras/{camera_id}/probe")
def probe_camera(camera_id: int, request: Request, db: Session = Depends(get_db), manager: CameraManager = Depends(get_camera_manager)):
    """Try one connection (no processing) and report the result; the error text never contains the address."""
    result = manager.probe(db, camera_id)
    audit(request, db, "camera.probe", target_type="camera", target_id=camera_id, detail={"ok": bool(result.get("ok"))})
    return result


# ------------------------------------------------------------------ frames
@router.get("/cameras/{camera_id}/frame")
def camera_frame(camera_id: int, request: Request, db: Session = Depends(get_db), manager: CameraManager = Depends(get_camera_manager)):
    """The latest processed frame with tracks, zones and lines drawn (for the monitoring grid)."""
    cs.get_camera(db, camera_id)
    got = manager.frame_jpeg(camera_id, annotated=True, quality=70)     # encoded once per processed frame, shared by all viewers
    if got is None:
        raise ServiceError("No processed frame yet: the camera is not running or has not delivered a frame.", 404)
    data, seq = got
    etag = f'"{camera_id}-{seq}"'
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers={**NO_STORE, "ETag": etag})
    return Response(data, media_type="image/jpeg", headers={**NO_STORE, "ETag": etag})


@router.get("/cameras/{camera_id}/snapshot")
def camera_snapshot(camera_id: int, db: Session = Depends(get_db), manager: CameraManager = Depends(get_camera_manager)):
    """A raw frame without overlays, used to draw zones and lines. Connects once if the camera is not running."""
    return _jpeg(manager.still(db, camera_id), 88)


# ------------------------------------------------------------------ per-camera zones and lines (edit/delete use /zones/{id}, /lines/{id})
@router.get("/cameras/{camera_id}/zones", response_model=list[ZoneOut])
def list_camera_zones(camera_id: int, db: Session = Depends(get_db)):
    return zone_service.list_camera_zones(db, camera_id)


@router.post("/cameras/{camera_id}/zones", response_model=ZoneOut, status_code=201)
def create_camera_zone(camera_id: int, body: ZoneCreate, request: Request, db: Session = Depends(get_db), settings: Settings = Depends(get_settings)):
    zone = zone_service.create_camera_zone(db, camera_id, body, settings)
    audit(request, db, "zone.create", target_type="zone", target_id=zone.id, detail={"camera_id": camera_id, "name": zone.name})
    return zone


@router.get("/cameras/{camera_id}/lines", response_model=list[LineOut])
def list_camera_lines(camera_id: int, db: Session = Depends(get_db)):
    return line_service.list_camera_lines(db, camera_id)


@router.post("/cameras/{camera_id}/lines", response_model=LineOut, status_code=201)
def create_camera_line(camera_id: int, body: LineCreate, request: Request, db: Session = Depends(get_db), settings: Settings = Depends(get_settings)):
    line = line_service.create_camera_line(db, camera_id, body, settings)
    audit(request, db, "line.create", target_type="line", target_id=line.id, detail={"camera_id": camera_id, "name": line.name})
    return line


# ------------------------------------------------------------------ links and related activity
@router.get("/camera-links")
def list_links(db: Session = Depends(get_db)):
    return [cs.link_to_dict(l) for l in cs.list_links(db)]


@router.post("/camera-links", status_code=201)
def create_link(body: CameraLinkCreate, request: Request, db: Session = Depends(get_db), settings: Settings = Depends(get_settings)):
    link = cs.create_link(db, body, settings)
    audit(request, db, "camera_link.create", target_type="camera_link", target_id=link.id, detail={"a": link.camera_a_id, "b": link.camera_b_id})
    return cs.link_to_dict(link)


@router.delete("/camera-links/{link_id}", status_code=204)
def delete_link(link_id: int, request: Request, db: Session = Depends(get_db)):
    cs.delete_link(db, link_id)
    audit(request, db, "camera_link.delete", target_type="camera_link", target_id=link_id)


@router.get("/alerts/{alert_id}/related")
def alert_related(alert_id: int, limit: int = Query(20, ge=1, le=100), db: Session = Depends(get_db)):
    return correlation_service.related_for_alert(db, alert_id, limit)


@router.get("/live/related")
def live_related(minutes: int = Query(15, ge=1, le=1440), camera_id: int | None = None, limit: int = Query(30, ge=1, le=100),
                 db: Session = Depends(get_db)):
    return correlation_service.recent_related(db, minutes, camera_id, limit)


@router.get("/live/status")
def live_status(db: Session = Depends(get_db), manager: CameraManager = Depends(get_camera_manager)):
    """Aggregate camera health, throughput and resource usage."""
    return manager.live_status(db)
