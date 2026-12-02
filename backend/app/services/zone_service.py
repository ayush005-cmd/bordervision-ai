"""Zone CRUD with validation. Geometry rules live in cv.zone_monitor; this layer only
adds the video's frame size, naming rules, limits and database access."""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.camera import Camera
from app.models.video import Video
from app.models.zone import Zone
from app.schemas.zone import ZoneCreate, ZoneUpdate
from app.services.errors import ServiceError
from app.services.video_service import get_video
from cv.zone_monitor import Zone as CvZone
from cv.zone_monitor import ZoneError, validate_polygon

MAX_NAME_LEN = 100


def _clean_name(name: str | None) -> str:
    cleaned = " ".join((name or "").split())
    if not cleaned:
        raise ServiceError("A zone needs a name.", 422)
    if len(cleaned) > MAX_NAME_LEN:
        raise ServiceError(f"The zone name can have at most {MAX_NAME_LEN} characters.", 422)
    return cleaned


def _clean_points(points, owner: Video | Camera) -> list[list[float]]:
    """`owner` is the video or camera the polygon is drawn on (it supplies the frame size)."""
    if not owner.width or not owner.height:
        raise ServiceError("The frame size of this camera is not known yet; start it once so a frame can be read.", 409)
    try:
        return [[x, y] for x, y in validate_polygon(points, owner.width, owner.height)]
    except ZoneError as exc:
        raise ServiceError(str(exc), 422) from exc


def list_zones(db: Session, video_id: int) -> list[Zone]:
    get_video(db, video_id)  # 404 for an unknown video
    return list(db.scalars(select(Zone).where(Zone.video_id == video_id).order_by(Zone.id)))


def get_zone(db: Session, zone_id: int) -> Zone:
    zone = db.get(Zone, zone_id)
    if zone is None:
        raise ServiceError("Zone not found.", 404)
    return zone


def create_zone(db: Session, video_id: int, body: ZoneCreate, settings: Settings) -> Zone:
    video = get_video(db, video_id)
    name = _clean_name(body.name)
    points = _clean_points(body.points, video)
    count = db.scalar(select(func.count()).select_from(Zone).where(Zone.video_id == video_id)) or 0
    if count >= settings.max_zones_per_video:
        raise ServiceError(f"A video can have at most {settings.max_zones_per_video} zones.", 409)
    zone = Zone(video_id=video_id, name=name, points=points, enabled=body.enabled)
    db.add(zone)
    db.commit()
    return zone


def update_zone(db: Session, zone_id: int, body: ZoneUpdate) -> Zone:
    zone = get_zone(db, zone_id)
    fields = body.model_fields_set
    if "name" in fields:
        zone.name = _clean_name(body.name)
    if "points" in fields:
        zone.points = _clean_points(body.points, zone.video or zone.camera)
    if "enabled" in fields:
        if body.enabled is None:
            raise ServiceError("enabled must be true or false.", 422)
        zone.enabled = body.enabled
    db.commit()
    return zone


def delete_zone(db: Session, zone_id: int) -> None:
    db.delete(get_zone(db, zone_id))
    db.commit()


def enabled_cv_zones(db: Session, video_id: int) -> list[CvZone]:
    """Enabled zones of a video as pure-CV objects (used when an analysis starts)."""
    rows = db.scalars(select(Zone).where(Zone.video_id == video_id, Zone.enabled.is_(True)).order_by(Zone.id))
    return [CvZone(id=z.id, name=z.name, polygon=tuple((float(x), float(y)) for x, y in z.points)) for z in rows]


# ---- cameras (Milestone 10): the same zones, owned by a camera instead of a video ---------------------------------
def list_camera_zones(db: Session, camera_id: int) -> list[Zone]:
    from app.services.camera_service import get_camera
    get_camera(db, camera_id)
    return list(db.scalars(select(Zone).where(Zone.camera_id == camera_id).order_by(Zone.id)))


def create_camera_zone(db: Session, camera_id: int, body: ZoneCreate, settings: Settings) -> Zone:
    from app.services.camera_service import get_camera
    camera = get_camera(db, camera_id)
    name = _clean_name(body.name)
    points = _clean_points(body.points, camera)
    count = db.scalar(select(func.count()).select_from(Zone).where(Zone.camera_id == camera_id)) or 0
    if count >= settings.max_zones_per_video:
        raise ServiceError(f"A camera can have at most {settings.max_zones_per_video} zones.", 409)
    zone = Zone(camera_id=camera_id, name=name, points=points, enabled=body.enabled)
    db.add(zone)
    db.commit()
    return zone


def enabled_cv_zones_for_camera(db: Session, camera_id: int) -> list[CvZone]:
    rows = db.scalars(select(Zone).where(Zone.camera_id == camera_id, Zone.enabled.is_(True)).order_by(Zone.id))
    return [CvZone(id=z.id, name=z.name, polygon=tuple((float(x), float(y)) for x, y in z.points)) for z in rows]
