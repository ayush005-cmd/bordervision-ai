from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


class AnalysisStartRequest(BaseModel):
    """Every field is optional; omitted ones fall back to server defaults
    (see Settings). Values are validated once, by DetectorConfig itself, so
    the allowed ranges are not duplicated here."""

    confidence: float | None = None
    iou: float | None = None
    imgsz: int | None = None
    frame_skip: int | None = None
    device: str | None = None
    tracking: bool | None = None   # None = server default (TRACKING_ENABLED)


class AnalysisOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    video_id: int | None
    camera_id: int | None = None
    status: str
    model_name: str
    device: str
    confidence: float
    iou: float
    imgsz: int
    frame_skip: int

    processed_frames: int
    skipped_frames: int
    total_frames: int | None
    progress: float | None
    elapsed_s: float
    fps: float | None
    avg_inference_ms: float | None

    counts: dict[str, int]
    total_detections: int
    frames_with_detections: int
    max_in_frame: int

    tracking_enabled: bool
    tracker_name: str | None
    active_tracks: int
    total_tracks: int
    max_active_tracks: int
    track_counts: dict[str, int]
    avg_tracking_ms: float | None

    zone_monitoring: bool
    zones_used: list[dict[str, Any]]
    zone_stats: dict[str, dict[str, Any]]    # zone id -> name, occupancy, entries, exits, ...
    zone_event_count: int

    line_monitoring: bool
    lines_used: list[dict[str, Any]]
    line_stats: dict[str, dict[str, Any]]    # line id -> name, total, a_to_b, b_to_a, by_class
    line_event_count: int

    error: str | None
    has_output: bool
    has_results: bool

    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
