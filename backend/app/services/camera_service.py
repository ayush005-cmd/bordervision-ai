"""Camera registry (Milestone 10): validation, credential handling, serialisation and camera links.

Security rules enforced here, in one place:
  * only rtsp/rtsps/http/https URLs (CAMERA_ALLOWED_SCHEMES), a webcam device index, or the id of an uploaded video are
    accepted as a source; a camera can never point at an arbitrary file path;
  * credentials in a URL (or the username/password fields) are split off into separate columns and never leave the
    server: `camera_to_dict` has no credential fields, the display URL is redacted, and `redact_text` scrubs any message
    that might echo them (errors, log lines).
"""
from __future__ import annotations

import re
from typing import Any
from urllib.parse import parse_qsl, quote, unquote, urlencode, urlsplit, urlunsplit

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.camera import SOURCE_TYPES, Camera, CameraLink
from app.models.video import Video
from app.schemas.camera import CameraCreate, CameraLinkCreate, CameraUpdate
from app.services.errors import ServiceError
from app.services.video_service import video_file_path
from cv.camera_source import SourceSpec
from cv.detector import ConfigError, DetectorConfig

MAX_NAME, MAX_URL = 100, 400
SECRET_QUERY_KEYS = ("password", "passwd", "pwd", "pass", "token", "key", "secret", "auth", "apikey", "api_key", "sig")
MASK = "***"
_CONTROL = re.compile(r"[\x00-\x20\x7f]")
SETTING_KEYS = ("confidence", "iou", "imgsz", "max_fps")


# ------------------------------------------------------------------ redaction
def redact_url(url: str) -> str:
    """The URL with userinfo removed and secret-looking query values masked (safe to show and log)."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return "<invalid url>"
    host = parts.hostname or ""
    if parts.port:
        host = f"{host}:{parts.port}"
    if ":" in host and not host.startswith("["):
        host = host if parts.port else f"[{host}]"
    query = urlencode([(k, MASK if k.lower() in SECRET_QUERY_KEYS else v) for k, v in parse_qsl(parts.query, keep_blank_values=True)],
                      safe="*")
    return urlunsplit((parts.scheme, host, parts.path, query, ""))


def redact_text(text: str | None, camera: Camera | None = None, *extra: str | None) -> str | None:
    """Remove every credential (and the raw credentialed address) from a message before it is stored or shown."""
    if not text:
        return text
    secrets = [camera.auth_password if camera else None, camera.auth_user if camera else None, *extra]
    user = camera.auth_user if camera else None
    for s in sorted({s for s in secrets if s and len(s) >= 2}, key=len, reverse=True):
        if s == user and camera is not None and s != camera.auth_password:
            # a short user name must not mangle ordinary words ("cam" inside "camera"): mask it only as a whole word
            text = re.sub(rf"(?<![\w]){re.escape(s)}(?![\w])", MASK, text)
            text = re.sub(rf"(?<![\w]){re.escape(quote(s, safe=''))}(?![\w])", MASK, text)
        else:
            text = text.replace(s, MASK).replace(quote(s, safe=""), MASK)
    return re.sub(r"(rtsps?|https?)://[^\s/@]+@", r"\1://", text)


# ------------------------------------------------------------------ validation
def _text(value: str | None, limit: int, label: str, required: bool = False) -> str:
    cleaned = " ".join((value or "").split())
    if required and not cleaned:
        raise ServiceError(f"A camera needs a {label}.", 422)
    if len(cleaned) > limit:
        raise ServiceError(f"The camera {label} can have at most {limit} characters.", 422)
    return cleaned


def _parse_source(db: Session, settings: Settings, source_type: str, source: str,
                  user: str | None, password: str | None) -> tuple[str, str | None, str | None]:
    """-> (clean source, auth_user, auth_password). Raises 422 for anything not allowed."""
    if source_type not in SOURCE_TYPES:
        raise ServiceError(f"source_type must be one of: {', '.join(SOURCE_TYPES)}.", 422)
    source = (source or "").strip()
    if not source:
        raise ServiceError("A camera needs a source.", 422)
    if source_type in ("rtsp", "http"):
        if len(source) > MAX_URL or _CONTROL.search(source):
            raise ServiceError(f"The camera URL must be at most {MAX_URL} characters without spaces or control characters.", 422)
        try:
            parts = urlsplit(source)
            port = parts.port
        except ValueError:
            raise ServiceError("The camera URL is not valid.", 422) from None
        scheme = parts.scheme.lower()
        expected = ("rtsp", "rtsps") if source_type == "rtsp" else ("http", "https")
        if scheme not in settings.camera_scheme_list or scheme not in expected:
            raise ServiceError(f"A {source_type} camera needs a URL starting with {' or '.join(s + '://' for s in expected if s in settings.camera_scheme_list) or 'an allowed scheme'}.", 422)
        if not parts.hostname:
            raise ServiceError("The camera URL has no host.", 422)
        if port is not None and not 1 <= port <= 65535:
            raise ServiceError("The camera URL has an invalid port.", 422)
        if parts.fragment:
            raise ServiceError("The camera URL must not contain a fragment.", 422)
        url_user = unquote(parts.username) if parts.username else None
        url_pass = unquote(parts.password) if parts.password else None
        host = parts.hostname + (f":{port}" if port else "")
        if ":" in parts.hostname:
            host = f"[{parts.hostname}]" + (f":{port}" if port else "")
        clean = urlunsplit((scheme, host, parts.path, parts.query, ""))
        return clean, (user or url_user) or None, (password or url_pass) or None
    if user or password:
        raise ServiceError("Credentials apply only to rtsp and http cameras.", 422)
    if source_type == "webcam":
        if not re.fullmatch(r"[0-9]", source):
            raise ServiceError("A webcam source is a device index from 0 to 9.", 422)
        return source, None, None
    # video_file: the id of an uploaded video, never a path
    if not source.isdigit() or db.get(Video, int(source)) is None:
        raise ServiceError("A video_file camera needs the id of an uploaded video.", 422)
    return str(int(source)), None, None


def _clean_settings(raw: dict[str, Any] | None, app: Settings) -> dict[str, Any]:
    raw = dict(raw or {})
    unknown = set(raw) - set(SETTING_KEYS)
    if unknown:
        raise ServiceError(f"Unknown camera setting(s): {', '.join(sorted(unknown))}. Allowed: {', '.join(SETTING_KEYS)}.", 422)
    out: dict[str, Any] = {}
    try:
        for k in ("confidence", "iou"):
            if raw.get(k) is not None:
                out[k] = float(raw[k])
        if raw.get("imgsz") is not None:
            if isinstance(raw["imgsz"], bool) or int(raw["imgsz"]) != raw["imgsz"]:
                raise ValueError("imgsz must be an integer")
            out["imgsz"] = int(raw["imgsz"])
        if raw.get("max_fps") is not None:
            out["max_fps"] = float(raw["max_fps"])
            if not 0.5 <= out["max_fps"] <= 60:
                raise ConfigError("max_fps must be between 0.5 and 60.")
        detector_config(out, app)       # validates thresholds/imgsz through DetectorConfig itself
    except (ConfigError, ValueError, TypeError) as exc:
        raise ServiceError(str(exc), 422) from exc
    return out


def detector_config(camera_settings: dict[str, Any], app: Settings) -> DetectorConfig:
    return DetectorConfig(
        confidence=camera_settings.get("confidence", app.confidence_threshold), iou=camera_settings.get("iou", app.iou_threshold),
        imgsz=camera_settings.get("imgsz", app.inference_size), device=app.device, allowed_classes=app.allowed_class_list)


def _coords(lat: float | None, lon: float | None) -> tuple[float | None, float | None]:
    if (lat is None) != (lon is None):
        raise ServiceError("Latitude and longitude must be given together.", 422)
    if lat is not None and not (-90 <= lat <= 90 and -180 <= lon <= 180):
        raise ServiceError("Latitude must be within ±90 and longitude within ±180.", 422)
    return lat, lon


# ------------------------------------------------------------------ CRUD
def get_camera(db: Session, camera_id: int) -> Camera:
    cam = db.get(Camera, camera_id)
    if cam is None:
        raise ServiceError("Camera not found.", 404)
    return cam


def list_cameras(db: Session) -> list[Camera]:
    return list(db.scalars(select(Camera).order_by(Camera.name, Camera.id)))


def _unique_name(db: Session, name: str, exclude_id: int | None = None) -> None:
    q = select(Camera.id).where(func.lower(Camera.name) == name.lower())
    if exclude_id is not None:
        q = q.where(Camera.id != exclude_id)
    if db.scalar(q) is not None:
        raise ServiceError(f"A camera named '{name}' already exists.", 409)


def create_camera(db: Session, body: CameraCreate, settings: Settings) -> Camera:
    name = _text(body.name, MAX_NAME, "name", required=True)
    _unique_name(db, name)
    source, user, pw = _parse_source(db, settings, body.source_type, body.source, body.username, body.password)
    lat, lon = _coords(body.latitude, body.longitude)
    cam = Camera(
        name=name, source_type=body.source_type, source=source, auth_user=user, auth_password=pw,
        location=_text(body.location, 200, "location"), building=_text(body.building, 100, "building"),
        gate=_text(body.gate, 100, "gate"), floor=_text(body.floor, 50, "floor"), latitude=lat, longitude=lon,
        enabled=body.enabled, status="offline" if body.enabled else "disabled", settings=_clean_settings(body.settings, settings))
    db.add(cam)
    db.commit()
    return cam


def update_camera(db: Session, camera_id: int, body: CameraUpdate, settings: Settings) -> Camera:
    cam = get_camera(db, camera_id)
    fields = body.model_fields_set
    if "name" in fields:
        name = _text(body.name, MAX_NAME, "name", required=True)
        _unique_name(db, name, cam.id)
        cam.name = name
    if {"source_type", "source", "username", "password"} & fields:
        stype = body.source_type if "source_type" in fields and body.source_type else cam.source_type
        source = body.source if "source" in fields and body.source is not None else (cam.source if stype == cam.source_type else "")
        user = (body.username or None) if "username" in fields else cam.auth_user
        pw = (body.password or None) if "password" in fields else cam.auth_password
        if stype != cam.source_type and "username" not in fields:
            user = None
        if stype != cam.source_type and "password" not in fields:
            pw = None
        cam.source_type = stype
        cam.source, cam.auth_user, cam.auth_password = _parse_source(db, settings, stype, source, user, pw)
        cam.width = cam.height = None        # a different source may have a different frame size
    for f, limit, label in (("location", 200, "location"), ("building", 100, "building"), ("gate", 100, "gate"), ("floor", 50, "floor")):
        if f in fields:
            setattr(cam, f, _text(getattr(body, f), limit, label))
    if {"latitude", "longitude"} & fields:
        cam.latitude, cam.longitude = _coords(body.latitude if "latitude" in fields else cam.latitude,
                                              body.longitude if "longitude" in fields else cam.longitude)
    if "settings" in fields:
        cam.settings = _clean_settings(body.settings, settings)
    if "enabled" in fields:
        if body.enabled is None:
            raise ServiceError("enabled must be true or false.", 422)
        cam.enabled = body.enabled
        if not cam.enabled:
            cam.status = "disabled"
        elif cam.status == "disabled":
            cam.status = "offline"
    db.commit()
    return cam


def delete_camera(db: Session, camera_id: int) -> None:
    db.delete(get_camera(db, camera_id))
    db.commit()


# ------------------------------------------------------------------ connection
def build_spec(db: Session, camera: Camera, settings: Settings) -> SourceSpec:
    """What the capture layer needs to connect. The only place credentials are put back into an address."""
    if camera.source_type in ("rtsp", "http"):
        url = camera.source
        if camera.auth_user:
            parts = urlsplit(url)
            host = parts.netloc
            cred = quote(camera.auth_user, safe="") + (f":{quote(camera.auth_password or '', safe='')}" if camera.auth_password else "")
            url = urlunsplit((parts.scheme, f"{cred}@{host}", parts.path, parts.query, ""))
        return SourceSpec("url", url)
    if camera.source_type == "webcam":
        return SourceSpec("device", int(camera.source))
    video = db.get(Video, int(camera.source)) if camera.source.isdigit() else None
    if video is None:
        raise ServiceError("The uploaded video this simulated camera plays no longer exists.", 409)
    return SourceSpec("file", str(video_file_path(video, settings)), loop=True)


# ------------------------------------------------------------------ serialisation (no credentials, ever)
def _iso(d) -> str | None:
    if d is None:
        return None
    from datetime import timezone
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).isoformat()


def source_display(camera: Camera) -> str:
    if camera.source_type in ("rtsp", "http"):
        return redact_url(camera.source)
    if camera.source_type == "webcam":
        return f"webcam #{camera.source}"
    return f"uploaded video #{camera.source}"


def camera_to_dict(camera: Camera, runtime: dict[str, Any] | None = None, *, zones: int | None = None, lines: int | None = None) -> dict[str, Any]:
    status = camera.status if camera.enabled else "disabled"
    out: dict[str, Any] = {
        "id": camera.id, "name": camera.name, "location": camera.location, "building": camera.building, "gate": camera.gate,
        "floor": camera.floor, "latitude": camera.latitude, "longitude": camera.longitude,
        "source_type": camera.source_type, "source": source_display(camera), "has_credentials": bool(camera.auth_user or camera.auth_password),
        "enabled": camera.enabled, "status": status, "running": runtime is not None,
        "width": camera.width, "height": camera.height, "settings": camera.settings or {},
        "last_seen_at": _iso(camera.last_seen_at), "last_error": redact_text(camera.last_error, camera),
        "created_at": _iso(camera.created_at), "updated_at": _iso(camera.updated_at),
        "zone_count": zones, "line_count": lines,
    }
    if runtime is not None:
        out.update({"status": runtime["status"], "runtime": runtime, "last_error": redact_text(runtime.get("last_error"), camera)})
        out["runtime"]["last_error"] = out["last_error"]
    return out


def location_label(camera: Camera) -> str:
    return " · ".join(p for p in (camera.location, camera.building, camera.gate, camera.floor) if p)


# ------------------------------------------------------------------ links
def create_link(db: Session, body: CameraLinkCreate, settings: Settings) -> CameraLink:
    if body.camera_a_id == body.camera_b_id:
        raise ServiceError("A camera cannot be linked to itself.", 422)
    get_camera(db, body.camera_a_id), get_camera(db, body.camera_b_id)
    a, b = sorted((body.camera_a_id, body.camera_b_id))
    gap = body.max_gap_s if body.max_gap_s is not None else settings.correlation_default_gap_s
    if not 1 <= gap <= 3600:
        raise ServiceError("max_gap_s must be between 1 and 3600 seconds.", 422)
    if db.scalar(select(CameraLink.id).where(CameraLink.camera_a_id == a, CameraLink.camera_b_id == b)) is not None:
        raise ServiceError("These cameras are already linked.", 409)
    link = CameraLink(camera_a_id=a, camera_b_id=b, max_gap_s=float(gap), label=_text(body.label, 100, "link label"))
    db.add(link)
    db.commit()
    return link


def list_links(db: Session) -> list[CameraLink]:
    return list(db.scalars(select(CameraLink).order_by(CameraLink.id)))


def delete_link(db: Session, link_id: int) -> None:
    link = db.get(CameraLink, link_id)
    if link is None:
        raise ServiceError("Camera link not found.", 404)
    db.delete(link)
    db.commit()


def link_to_dict(link: CameraLink) -> dict[str, Any]:
    return {"id": link.id, "camera_a_id": link.camera_a_id, "camera_b_id": link.camera_b_id, "max_gap_s": link.max_gap_s,
            "label": link.label}
