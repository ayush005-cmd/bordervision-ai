from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


class LineCreate(BaseModel):
    """`points` = [[x1, y1], [x2, y2]] (A then B); validated by cv.line_monitor.validate_line."""

    name: str
    points: list[Any]
    enabled: bool = True


class LineUpdate(BaseModel):
    name: str | None = None
    points: list[Any] | None = None
    enabled: bool | None = None


class LineOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    video_id: int | None = None
    camera_id: int | None = None
    name: str
    points: list[list[float]]
    enabled: bool
    created_at: datetime
    updated_at: datetime
