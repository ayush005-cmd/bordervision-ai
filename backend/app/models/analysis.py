from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.session import Base
from app.models.camera import utcnow

ACTIVE_STATUSES = ("queued", "running", "stopping")
FINAL_STATUSES = ("completed", "failed", "stopped")


class Analysis(Base):
    """One detection run over one uploaded video.

    Every number here is measured by the worker while it runs; nothing is
    estimated. `counts` is the SUM of per-frame detections per class, so the same
    object is counted once per frame; `track_counts` (Milestone 4, when tracking
    is enabled) is the number of UNIQUE tracked objects per class.
    """

    __tablename__ = "analyses"

    id: Mapped[int] = mapped_column(primary_key=True)
    video_id: Mapped[int | None] = mapped_column(ForeignKey("videos.id", ondelete="CASCADE"), nullable=True, index=True)
    # Milestone 10: a live session of a camera is an Analysis with camera_id set and no video (so alerts, incidents and
    # evidence work unchanged). Recorded analyses keep camera_id NULL.
    camera_id: Mapped[int | None] = mapped_column(ForeignKey("cameras.id", ondelete="CASCADE"), nullable=True, index=True)
    status: Mapped[str] = mapped_column(String(12), default="queued")  # queued|running|stopping|completed|failed|stopped

    # settings actually used
    model_name: Mapped[str] = mapped_column(String(100), default="")
    device: Mapped[str] = mapped_column(String(20), default="")
    confidence: Mapped[float] = mapped_column(Float)
    iou: Mapped[float] = mapped_column(Float)
    imgsz: Mapped[int] = mapped_column(Integer)
    frame_skip: Mapped[int] = mapped_column(Integer)

    # measured progress
    processed_frames: Mapped[int] = mapped_column(Integer, default=0)
    skipped_frames: Mapped[int] = mapped_column(Integer, default=0)     # unreadable/rejected frames
    total_frames: Mapped[int | None] = mapped_column(Integer, nullable=True)
    elapsed_s: Mapped[float] = mapped_column(Float, default=0.0)
    fps: Mapped[float | None] = mapped_column(Float, nullable=True)     # end-to-end: processed / wall time
    avg_inference_ms: Mapped[float | None] = mapped_column(Float, nullable=True)

    # measured results
    counts: Mapped[dict] = mapped_column(JSON, default=dict)            # class name -> detections summed over frames
    total_detections: Mapped[int] = mapped_column(Integer, default=0)
    frames_with_detections: Mapped[int] = mapped_column(Integer, default=0)
    max_in_frame: Mapped[int] = mapped_column(Integer, default=0)

    # tracking (Milestone 4). server_default keeps rows from older databases valid.
    tracking_enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("0"))
    tracker_name: Mapped[str | None] = mapped_column(String(30), nullable=True)
    tracker_settings: Mapped[dict] = mapped_column(JSON, default=dict, server_default=text("'{}'"))
    active_tracks: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))       # in the latest frame
    total_tracks: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))        # unique so far
    max_active_tracks: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    track_counts: Mapped[dict] = mapped_column(JSON, default=dict, server_default=text("'{}'"))    # class -> unique tracks
    avg_tracking_ms: Mapped[float | None] = mapped_column(Float, nullable=True)

    # zone monitoring (Milestone 5). `zones_used` is a snapshot of the zones at start, so editing
    # or deleting a zone later never changes what a finished analysis says.
    zone_monitoring: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("0"))
    zone_settings: Mapped[dict] = mapped_column(JSON, default=dict, server_default=text("'{}'"))
    zones_used: Mapped[list] = mapped_column(JSON, default=list, server_default=text("'[]'"))
    zone_stats: Mapped[dict] = mapped_column(JSON, default=dict, server_default=text("'{}'"))      # zone id -> summary
    zone_events: Mapped[list] = mapped_column(JSON, default=list, server_default=text("'[]'"))     # capped, see manager
    zone_event_count: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))    # true total

    # virtual line crossing (Milestone 6); `lines_used` is a snapshot taken when the analysis starts.
    line_monitoring: Mapped[bool] = mapped_column(Boolean, default=False, server_default=text("0"))
    line_settings: Mapped[dict] = mapped_column(JSON, default=dict, server_default=text("'{}'"))
    lines_used: Mapped[list] = mapped_column(JSON, default=list, server_default=text("'[]'"))
    line_stats: Mapped[dict] = mapped_column(JSON, default=dict, server_default=text("'{}'"))      # line id -> counts
    line_events: Mapped[list] = mapped_column(JSON, default=list, server_default=text("'[]'"))     # capped
    line_event_count: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))    # true total

    error: Mapped[str | None] = mapped_column(String(500), nullable=True)
    output_name: Mapped[str | None] = mapped_column(String(100), nullable=True)    # annotated video
    results_name: Mapped[str | None] = mapped_column(String(100), nullable=True)   # per-frame detections (JSON Lines)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    video: Mapped["Video | None"] = relationship(back_populates="analyses")  # noqa: F821
    camera: Mapped["Camera | None"] = relationship(back_populates="sessions")  # noqa: F821
    # Milestone 8: alerts/incidents belong to the analysis that produced them and go with it.
    alerts: Mapped[list["Alert"]] = relationship(  # noqa: F821
        back_populates="analysis", cascade="all, delete-orphan")
    incidents: Mapped[list["Incident"]] = relationship(  # noqa: F821
        back_populates="analysis", cascade="all, delete-orphan")

    @property
    def is_live(self) -> bool:
        return self.camera_id is not None

    @property
    def progress(self) -> float | None:
        """Percent complete, or None when the total is unknown. Never reports 100
        until the run has actually completed."""
        if self.status == "completed":
            return 100.0
        if not self.total_frames:
            return None
        return round(min(99.0, 100.0 * self.processed_frames / self.total_frames), 1)

    @property
    def has_output(self) -> bool:
        return self.output_name is not None

    @property
    def has_results(self) -> bool:
        return self.results_name is not None

    @property
    def is_active(self) -> bool:
        return self.status in ACTIVE_STATUSES
