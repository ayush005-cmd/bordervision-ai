from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.session import Base
from app.models.camera import utcnow


class Line(Base):
    """A virtual counting line drawn on one video OR (Milestone 10) one camera.

    `points` is [[x1, y1], [x2, y2]] = A -> B in the video's own frame pixels (the coordinate system
    of detections and track reference points), validated on write by cv.line_monitor.validate_line.
    """

    __tablename__ = "lines"

    id: Mapped[int] = mapped_column(primary_key=True)
    video_id: Mapped[int | None] = mapped_column(ForeignKey("videos.id", ondelete="CASCADE"), nullable=True, index=True)
    camera_id: Mapped[int | None] = mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(100))
    points: Mapped[list] = mapped_column(JSON)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default=text("1"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    video: Mapped["Video | None"] = relationship(back_populates="lines")  # noqa: F821
    camera: Mapped["Camera | None"] = relationship(back_populates="lines")  # noqa: F821

    @property
    def frame_size(self) -> tuple[int, int] | None:
        """Pixel size of the frame the geometry is drawn on (the owner's video or camera)."""
        owner = self.video or self.camera
        if owner is None or not owner.width or not owner.height:
            return None
        return int(owner.width), int(owner.height)
