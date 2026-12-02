from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


class ZoneCreate(BaseModel):
    """Points are validated by cv.zone_monitor.validate_polygon (against the video's frame size)."""

    name: str
    points: list[Any]
    enabled: bool = True


class ZoneUpdate(BaseModel):
    name: str | None = None
    points: list[Any] | None = None
    enabled: bool | None = None


class ZoneOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    video_id: int | None = None
    camera_id: int | None = None
    name: str
    points: list[list[float]]
    enabled: bool
    created_at: datetime
    updated_at: datetime
