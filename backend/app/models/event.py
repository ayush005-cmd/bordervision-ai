from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.session import Base
from app.models.camera import utcnow


class Event(Base):
    """A security-relevant event (zone entry, line crossing, ...).

    Stores only metadata about *objects* (class + track id). No identity data.
    """

    __tablename__ = "events"
    __table_args__ = (
        Index("ix_events_timestamp", "timestamp"),
        Index("ix_events_camera_type", "camera_id", "event_type"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    camera_id: Mapped[int] = mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"))
    event_type: Mapped[str] = mapped_column(String(40))   # zone_entry | line_cross | ...
    severity: Mapped[str] = mapped_column(String(10))     # INFO | WARNING | CRITICAL
    object_type: Mapped[str] = mapped_column(String(30), default="")
    track_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    description: Mapped[str] = mapped_column(String(300), default="")
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    snapshot_path: Mapped[str | None] = mapped_column(String(500), nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="new")  # new | acknowledged

    camera: Mapped["Camera"] = relationship(back_populates="events")  # noqa: F821
