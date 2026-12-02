from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.session import Base
from app.models.camera import utcnow


class Zone(Base):
    """A restricted-zone polygon drawn on one video OR (Milestone 10) one camera.

    `points` are [x, y] pairs in the video's own frame pixels (the same coordinate
    system as detections and track reference points), validated on write by
    cv.zone_monitor.validate_polygon.
    """

    __tablename__ = "zones"

    id: Mapped[int] = mapped_column(primary_key=True)
    video_id: Mapped[int | None] = mapped_column(ForeignKey("videos.id", ondelete="CASCADE"), nullable=True, index=True)
    camera_id: Mapped[int | None] = mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(100))
    points: Mapped[list] = mapped_column(JSON)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("1"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    video: Mapped["Video | None"] = relationship(back_populates="zones")  # noqa: F821
    camera: Mapped["Camera | None"] = relationship(back_populates="zones")  # noqa: F821

    @property
    def frame_size(self) -> tuple[int, int] | None:
        """Pixel size of the frame the geometry is drawn on (the owner's video or camera)."""
        owner = self.video or self.camera
        if owner is None or not owner.width or not owner.height:
            return None
        return int(owner.width), int(owner.height)
