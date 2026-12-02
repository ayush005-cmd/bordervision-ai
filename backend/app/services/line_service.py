"""Line CRUD with validation. Geometry rules live in cv.line_monitor; this layer only adds the
video's frame size, naming rules, limits and database access (same shape as zone_service)."""
from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.line import Line
from app.models.camera import Camera
from app.models.video import Video
from app.schemas.line import LineCreate, LineUpdate
from app.services.errors import ServiceError
from app.services.video_service import get_video
from cv.line_monitor import Line as CvLine
from cv.line_monitor import LineError, validate_line

MAX_NAME_LEN = 100


def _clean_name(name: str | None) -> str:
    cleaned = " ".join((name or "").split())
    if not cleaned:
        raise ServiceError("A line needs a name.", 422)
    if len(cleaned) > MAX_NAME_LEN:
        raise ServiceError(f"The line name can have at most {MAX_NAME_LEN} characters.", 422)
    return cleaned


def _clean_points(points, owner: Video | Camera) -> list[list[float]]:
    """`owner` is the video or camera the line is drawn on (it supplies the frame size)."""
    if not owner.width or not owner.height:
        raise ServiceError("The frame size of this camera is not known yet; start it once so a frame can be read.", 409)
    try:
        a, b = validate_line(points, owner.width, owner.height)
    except LineError as exc:
        raise ServiceError(str(exc), 422) from exc
    return [list(a), list(b)]


def list_lines(db: Session, video_id: int) -> list[Line]:
    get_video(db, video_id)  # 404 for an unknown video
    return list(db.scalars(select(Line).where(Line.video_id == video_id).order_by(Line.id)))


def get_line(db: Session, line_id: int) -> Line:
    line = db.get(Line, line_id)
    if line is None:
        raise ServiceError("Line not found.", 404)
    return line


def create_line(db: Session, video_id: int, body: LineCreate, settings: Settings) -> Line:
    video = get_video(db, video_id)
    name = _clean_name(body.name)
    points = _clean_points(body.points, video)
    count = db.scalar(select(func.count()).select_from(Line).where(Line.video_id == video_id)) or 0
    if count >= settings.max_lines_per_video:
        raise ServiceError(f"A video can have at most {settings.max_lines_per_video} lines.", 409)
    line = Line(video_id=video_id, name=name, points=points, enabled=body.enabled)
    db.add(line)
    db.commit()
    return line


def update_line(db: Session, line_id: int, body: LineUpdate) -> Line:
    line = get_line(db, line_id)
    fields = body.model_fields_set
    if "name" in fields:
        line.name = _clean_name(body.name)
    if "points" in fields:
        line.points = _clean_points(body.points, line.video or line.camera)
    if "enabled" in fields:
        if body.enabled is None:
            raise ServiceError("enabled must be true or false.", 422)
        line.enabled = body.enabled
    db.commit()
    return line


def delete_line(db: Session, line_id: int) -> None:
    db.delete(get_line(db, line_id))
    db.commit()


def enabled_cv_lines(db: Session, video_id: int) -> list[CvLine]:
    """Enabled lines of a video as pure-CV objects (used when an analysis starts)."""
    rows = db.scalars(select(Line).where(Line.video_id == video_id, Line.enabled.is_(True)).order_by(Line.id))
    return [CvLine(id=r.id, name=r.name, p1=tuple(map(float, r.points[0])), p2=tuple(map(float, r.points[1])))
            for r in rows]


# ---- cameras (Milestone 10): the same lines, owned by a camera instead of a video ---------------------------------
def list_camera_lines(db: Session, camera_id: int) -> list[Line]:
    from app.services.camera_service import get_camera
    get_camera(db, camera_id)
    return list(db.scalars(select(Line).where(Line.camera_id == camera_id).order_by(Line.id)))


def create_camera_line(db: Session, camera_id: int, body: LineCreate, settings: Settings) -> Line:
    from app.services.camera_service import get_camera
    camera = get_camera(db, camera_id)
    name = _clean_name(body.name)
    points = _clean_points(body.points, camera)
    count = db.scalar(select(func.count()).select_from(Line).where(Line.camera_id == camera_id)) or 0
    if count >= settings.max_lines_per_video:
        raise ServiceError(f"A camera can have at most {settings.max_lines_per_video} lines.", 409)
    line = Line(camera_id=camera_id, name=name, points=points, enabled=body.enabled)
    db.add(line)
    db.commit()
    return line


def enabled_cv_lines_for_camera(db: Session, camera_id: int) -> list[CvLine]:
    rows = db.scalars(select(Line).where(Line.camera_id == camera_id, Line.enabled.is_(True)).order_by(Line.id))
    return [CvLine(id=r.id, name=r.name, p1=tuple(map(float, r.points[0])), p2=tuple(map(float, r.points[1])))
            for r in rows]
