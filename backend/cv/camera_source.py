"""Live camera input (Milestone 10; pure computer vision, no database or web code).

`CameraSource` opens one camera and returns BGR frames from `read()`. It covers the three ways the platform receives
video from a device:

    url     an RTSP or HTTP (MJPEG) stream address
    device  a local webcam index
    file    a video file played back in real time (a simulated camera; looped), used for development and tests

The reconnect policy, bounded buffering and processing live above this layer (app/services/camera_worker.py); this class
only opens, reads and closes, and never lets a connection address or credential appear in an exception message.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

# RTSP over TCP is the reliable choice across NAT/firewalls and avoids the UDP packet-loss artefacts; it must be set
# before the first capture is opened. An operator-provided value wins.
os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp")

MAX_DIMENSION = 8192


class CameraSourceError(Exception):
    """The camera could not be opened or read. The message is safe to show: it never contains the address."""


@dataclass(frozen=True)
class SourceSpec:
    kind: str                                 # "url" | "device" | "file"
    target: str | int = field(repr=False)     # never printed: a URL may carry credentials
    loop: bool = True                         # file sources only

    def __post_init__(self) -> None:
        if self.kind not in ("url", "device", "file"):
            raise ValueError("kind must be url, device or file")


@dataclass(frozen=True)
class SourceInfo:
    width: int
    height: int
    fps: float          # the stream's nominal rate, 0 when the stream does not report one


class CameraSource:
    def __init__(self, spec: SourceSpec, *, open_timeout_s: float = 6.0):
        self.spec = spec
        self.open_timeout_s = open_timeout_s
        self.info: SourceInfo | None = None
        self._cap: cv2.VideoCapture | None = None
        self._next_due = 0.0          # file pacing
        self._frame_interval = 0.0

    # ---------------------------------------------------------------- lifecycle
    def open(self) -> SourceInfo:
        ms = int(self.open_timeout_s * 1000)
        try:
            if self.spec.kind == "url":
                cap = cv2.VideoCapture(str(self.spec.target), cv2.CAP_FFMPEG,
                                       [cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, ms, cv2.CAP_PROP_READ_TIMEOUT_MSEC, ms])
            elif self.spec.kind == "device":
                cap = cv2.VideoCapture(int(self.spec.target))
            else:
                if not Path(str(self.spec.target)).is_file():
                    raise CameraSourceError("The source video file is missing.")
                cap = cv2.VideoCapture(str(self.spec.target))
        except CameraSourceError:
            raise
        except Exception as exc:                      # never include str(exc): it may echo the address
            raise CameraSourceError(f"The camera could not be opened ({type(exc).__name__}).") from None
        if not cap.isOpened():
            cap.release()
            raise CameraSourceError("The camera could not be opened (unreachable, refused, or not a video stream).")
        self._cap = cap
        try:
            ok, frame = cap.read()
        except Exception:
            ok, frame = False, None
        if not ok or frame is None or frame.size == 0:
            self.close()
            raise CameraSourceError("The camera opened but delivered no frame.")
        h, w = frame.shape[:2]
        if not (0 < w <= MAX_DIMENSION and 0 < h <= MAX_DIMENSION):
            self.close()
            raise CameraSourceError(f"Unsupported frame size {w}x{h}.")
        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        fps = fps if np.isfinite(fps) and 0 < fps <= 1000 else 0.0
        self.info = SourceInfo(width=w, height=h, fps=round(fps, 3))
        self._first = frame                           # the frame consumed to validate the stream is returned first
        self._frame_interval = 1.0 / fps if (self.spec.kind == "file" and fps) else 0.0
        self._next_due = time.monotonic()
        return self.info

    def close(self) -> None:
        if self._cap is not None:
            try:
                self._cap.release()
            finally:
                self._cap = None
        self._first = None

    # ---------------------------------------------------------------- reading
    def read(self) -> np.ndarray | None:
        """The next frame, or None when the stream failed to deliver one (the caller decides whether to reconnect)."""
        if self._cap is None:
            return None
        first = getattr(self, "_first", None)
        if first is not None:
            self._first = None
            return first
        if self._frame_interval:                       # play a file back at its own frame rate, like a camera
            wait = self._next_due - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self._next_due = max(self._next_due + self._frame_interval, time.monotonic() - self._frame_interval)
        try:
            ok, frame = self._cap.read()
            if (not ok or frame is None) and self.spec.kind == "file" and self.spec.loop:
                self._cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                ok, frame = self._cap.read()
        except Exception:
            return None
        if not ok or frame is None or frame.size == 0:
            return None
        return frame

    def __enter__(self) -> "CameraSource":
        self.open()
        return self

    def __exit__(self, *_exc) -> None:
        self.close()


def grab_frame(spec: SourceSpec, open_timeout_s: float = 6.0) -> tuple[np.ndarray, SourceInfo]:
    """Connect once, return one frame and the stream info, and release the connection (connection test / still image)."""
    with CameraSource(spec, open_timeout_s=open_timeout_s) as src:
        frame = src.read()
        if frame is None:
            raise CameraSourceError("The camera delivered no frame.")
        return frame, src.info  # type: ignore[return-value]
