from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.crypto import EncryptedString
from app.database.session import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


CAMERA_STATUSES = ("disabled", "offline", "connecting", "online", "error")
SOURCE_TYPES = ("rtsp", "http", "webcam", "video_file")


class Camera(Base):
    """A camera source (Milestone 10).

    `source` never contains credentials: they are split off into `auth_user` / `auth_password` when the camera is saved,
    are encrypted at rest (core/crypto.py), used only to open the connection, and are never serialised, logged or reported (see camera_service.redact).
    source_type:  rtsp | http (MJPEG) | webcam (`source` = device index) | video_file (`source` = id of an uploaded video,
    played back in real time; used to simulate a camera, never an arbitrary path).
    `status` is the last known operating state; live metrics (FPS, frame age, ...) are kept by the CameraManager.
    """

    __tablename__ = "cameras"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    location: Mapped[str] = mapped_column(String(200), default="")
    source_type: Mapped[str] = mapped_column(String(20), default="video_file")
    source: Mapped[str] = mapped_column(String(500), default="")
    status: Mapped[str] = mapped_column(String(20), default="offline")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    # Milestone 10 (server defaults keep rows of older databases valid)
    building: Mapped[str] = mapped_column(String(100), default="", server_default=text("''"))
    gate: Mapped[str] = mapped_column(String(100), default="", server_default=text("''"))
    floor: Mapped[str] = mapped_column(String(50), default="", server_default=text("''"))
    latitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    longitude: Mapped[float | None] = mapped_column(Float, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("1"))
    auth_user: Mapped[str | None] = mapped_column(EncryptedString(600), nullable=True)
    auth_password: Mapped[str | None] = mapped_column(EncryptedString(1000), nullable=True)
    width: Mapped[int | None] = mapped_column(Integer, nullable=True)      # learned from the first frame
    height: Mapped[int | None] = mapped_column(Integer, nullable=True)
    settings: Mapped[dict] = mapped_column(JSON, default=dict, server_default=text("'{}'"))   # confidence, imgsz, max_fps
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(300), nullable=True)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, onupdate=utcnow)

    events: Mapped[list["Event"]] = relationship(  # noqa: F821
        back_populates="camera", cascade="all, delete-orphan"
    )
    zones: Mapped[list["Zone"]] = relationship(  # noqa: F821
        back_populates="camera", cascade="all, delete-orphan", order_by="Zone.id")
    lines: Mapped[list["Line"]] = relationship(  # noqa: F821
        back_populates="camera", cascade="all, delete-orphan", order_by="Line.id")
    sessions: Mapped[list["Analysis"]] = relationship(  # noqa: F821
        back_populates="camera", cascade="all, delete-orphan")


class CameraLink(Base):
    """An operator-configured relationship between two cameras (e.g. the corridor camera covers the exit of the
    gate camera). It is the only basis for Related Activity: correlation is never inferred between unrelated cameras."""

    __tablename__ = "camera_links"
    __table_args__ = (UniqueConstraint("camera_a_id", "camera_b_id", name="uq_camera_link"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    camera_a_id: Mapped[int] = mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"), index=True)
    camera_b_id: Mapped[int] = mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"), index=True)
    max_gap_s: Mapped[float] = mapped_column(Float, default=30.0)
    label: Mapped[str] = mapped_column(String(100), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
