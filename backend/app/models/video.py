from datetime import datetime

from sqlalchemy import DateTime, Float, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.session import Base
from app.models.camera import utcnow


class Video(Base):
    """An uploaded video file.

    The file on disk is named by `stored_name` (a random UUID), never by the
    user-supplied name, so uploads cannot choose or overwrite paths.
    """

    __tablename__ = "videos"

    id: Mapped[int] = mapped_column(primary_key=True)
    original_name: Mapped[str] = mapped_column(String(255))  # display only
    stored_name: Mapped[str] = mapped_column(String(100), unique=True)
    size_bytes: Mapped[int] = mapped_column(Integer)
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    fps: Mapped[float] = mapped_column(Float)
    frame_count: Mapped[int] = mapped_column(Integer, default=0)
    duration_s: Mapped[float | None] = mapped_column(Float, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    analyses: Mapped[list["Analysis"]] = relationship(  # noqa: F821
        back_populates="video", cascade="all, delete-orphan"
    )
    zones: Mapped[list["Zone"]] = relationship(  # noqa: F821
        back_populates="video", cascade="all, delete-orphan", order_by="Zone.id"
    )
    lines: Mapped[list["Line"]] = relationship(  # noqa: F821
        back_populates="video", cascade="all, delete-orphan", order_by="Line.id"
    )
