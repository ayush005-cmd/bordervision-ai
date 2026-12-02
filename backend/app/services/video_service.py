"""Video storage service: validation, safe storage and lookup of uploads.

Security notes
- The file is stored under a random UUID name; the client filename is used
  only as a sanitised display label, so path traversal is impossible.
- The extension is checked against a whitelist AND the file must actually
  decode as video (see cv.video_source.probe_video).
- Size is enforced while streaming to disk, not after.
- A failed upload never leaves a file or a database row behind.
"""
from __future__ import annotations

import logging
import re
import uuid
from pathlib import Path
from typing import BinaryIO

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.video import Video
from app.services.errors import ServiceError
from cv.video_source import VideoError, probe_video, read_frame

logger = logging.getLogger(__name__)

ALLOWED_EXTENSIONS: dict[str, str] = {
    ".mp4": "video/mp4",
    ".avi": "video/x-msvideo",
    ".mov": "video/quicktime",
    ".mkv": "video/x-matroska",
    ".webm": "video/webm",
}
CHUNK_SIZE = 1024 * 1024  # 1 MiB


def sanitize_display_name(name: str | None) -> str:
    """Keep only the base name, strip control characters, bound the length."""
    base = (name or "").replace("\\", "/").split("/")[-1]
    base = re.sub(r"[\x00-\x1f\x7f]", "", base).strip()
    return base[:200] or "video"


def _extension(display_name: str) -> str:
    return Path(display_name).suffix.lower()


def save_upload(db: Session, stream: BinaryIO, filename: str | None, settings: Settings) -> Video:
    display_name = sanitize_display_name(filename)
    ext = _extension(display_name)
    if ext not in ALLOWED_EXTENSIONS:
        allowed = ", ".join(sorted(ALLOWED_EXTENSIONS))
        raise ServiceError(f"Unsupported file type '{ext or 'none'}'. Allowed: {allowed}.", 415)

    upload_dir = settings.upload_path
    upload_dir.mkdir(parents=True, exist_ok=True)
    token = uuid.uuid4().hex
    stored_name = f"{token}{ext}"
    final_path = upload_dir / stored_name
    # Temp name keeps the real extension so OpenCV can pick the right demuxer.
    part_path = upload_dir / f"{token}.part{ext}"

    try:
        size = _write_limited(stream, part_path, settings.max_upload_size_bytes)
        if size == 0:
            raise ServiceError("The uploaded file is empty.", 400)

        try:
            info = probe_video(part_path)
        except VideoError as exc:
            raise ServiceError(f"Invalid video: {exc}", 422) from exc

        part_path.rename(final_path)
    except BaseException:
        part_path.unlink(missing_ok=True)
        raise

    video = Video(
        original_name=display_name,
        stored_name=stored_name,
        size_bytes=size,
        width=info.width,
        height=info.height,
        fps=info.fps,
        frame_count=info.frame_count,
        duration_s=info.duration_s,
    )
    try:
        db.add(video)
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        final_path.unlink(missing_ok=True)  # keep disk and DB consistent
        logger.exception("Database error while saving video")
        raise ServiceError("Could not save the video record. Please try again.", 500) from exc
    return video


def _write_limited(stream: BinaryIO, dest: Path, max_bytes: int) -> int:
    written = 0
    with dest.open("wb") as out:
        while True:
            chunk = stream.read(CHUNK_SIZE)
            if not chunk:
                break
            written += len(chunk)
            if written > max_bytes:
                raise ServiceError(
                    f"File too large. Maximum allowed size is {max_bytes // (1024 * 1024)} MB.", 413
                )
            out.write(chunk)
    return written


def list_videos(db: Session) -> list[Video]:
    return list(db.scalars(select(Video).order_by(Video.created_at.desc(), Video.id.desc())))


def get_video(db: Session, video_id: int) -> Video:
    video = db.get(Video, video_id)
    if video is None:
        raise ServiceError("Video not found.", 404)
    return video


def video_file_path(video: Video, settings: Settings) -> Path:
    """Resolve the stored file and make sure it stays inside the upload folder."""
    root = settings.upload_path.resolve()
    path = (root / video.stored_name).resolve()
    if root not in path.parents:
        raise ServiceError("Invalid stored file path.", 400)
    if not path.is_file():
        raise ServiceError("The video file is missing from storage.", 404)
    return path


def video_frame_jpeg(video: Video, settings: Settings, index: int = 0) -> bytes:
    import cv2

    try:
        frame = read_frame(video_file_path(video, settings), index)
    except VideoError as exc:
        raise ServiceError(str(exc), 404) from exc
    ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 90])
    if not ok:
        raise ServiceError("Could not encode the frame.", 500)
    return buf.tobytes()


def delete_video(db: Session, video_id: int, settings: Settings) -> None:
    video = get_video(db, video_id)
    root = settings.upload_path.resolve()
    path = (root / video.stored_name).resolve()
    try:
        db.delete(video)
        db.commit()
    except SQLAlchemyError as exc:
        db.rollback()
        raise ServiceError("Could not delete the video record.", 500) from exc
    if root in path.parents:
        path.unlink(missing_ok=True)
