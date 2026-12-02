"""Camera API schemas (Milestone 10). Credentials are write-only: they appear in the create/update bodies and
nowhere in any response (responses carry `has_credentials` instead)."""
from typing import Any

from pydantic import BaseModel, Field


class CameraCreate(BaseModel):
    name: str
    source_type: str                    # rtsp | http | webcam | video_file
    source: str                         # URL, device index, or the id of an uploaded video (simulated camera)
    username: str | None = Field(default=None, repr=False)
    password: str | None = Field(default=None, repr=False)
    location: str = ""
    building: str = ""
    gate: str = ""
    floor: str = ""
    latitude: float | None = None
    longitude: float | None = None
    enabled: bool = True
    settings: dict[str, Any] = {}


class CameraUpdate(BaseModel):
    name: str | None = None
    source_type: str | None = None
    source: str | None = None
    username: str | None = Field(default=None, repr=False)   # "" clears; omitted keeps
    password: str | None = Field(default=None, repr=False)
    location: str | None = None
    building: str | None = None
    gate: str | None = None
    floor: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    enabled: bool | None = None
    settings: dict[str, Any] | None = None


class CameraLinkCreate(BaseModel):
    camera_a_id: int
    camera_b_id: int
    max_gap_s: float | None = None
    label: str = ""
