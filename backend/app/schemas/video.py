from datetime import datetime

from pydantic import BaseModel, ConfigDict


class VideoOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    original_name: str
    size_bytes: int
    width: int
    height: int
    fps: float
    frame_count: int
    duration_s: float | None
    created_at: datetime


class UploadLimits(BaseModel):
    """Single source of truth for the UI's client-side checks."""

    allowed_extensions: list[str]
    max_upload_size_bytes: int
