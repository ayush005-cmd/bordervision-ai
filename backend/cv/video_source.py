"""Video input layer (pure computer vision, no database or web code).

`FileVideoSource` reads frames from a video file. The same interface can later
be implemented by an RTSP or webcam source without changing the pipeline:
anything exposing `open()`, `frames()` and `close()` is a valid source.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

import cv2
import numpy as np

MAX_DIMENSION = 8192  # sanity limit against corrupt headers


class VideoError(Exception):
    """Raised when a video cannot be opened or is unusable."""


@dataclass(frozen=True)
class VideoInfo:
    width: int
    height: int
    fps: float
    frame_count: int          # 0 when the container does not report it
    duration_s: float | None  # None when it cannot be derived


def probe_video(path: str | Path) -> VideoInfo:
    """Open a file, verify the first frame decodes, and return its metadata.

    A file is only considered a valid video if OpenCV can actually decode a
    frame from it; a matching extension alone is not trusted.
    """
    path = Path(path)
    if not path.is_file():
        raise VideoError("Video file does not exist.")

    cap = cv2.VideoCapture(str(path))
    try:
        if not cap.isOpened():
            raise VideoError("The file could not be opened as a video.")

        ok, frame = cap.read()
        if not ok or frame is None or frame.size == 0:
            raise VideoError("The file contains no readable video frames.")

        height, width = frame.shape[:2]
        if width <= 0 or height <= 0 or width > MAX_DIMENSION or height > MAX_DIMENSION:
            raise VideoError(f"Unsupported video resolution ({width}x{height}).")

        fps = float(cap.get(cv2.CAP_PROP_FPS) or 0.0)
        if not np.isfinite(fps) or fps <= 0 or fps > 1000:
            raise VideoError("The video reports an invalid frame rate.")

        raw_count = cap.get(cv2.CAP_PROP_FRAME_COUNT)
        frame_count = int(raw_count) if np.isfinite(raw_count) and raw_count > 0 else 0
        duration = round(frame_count / fps, 3) if frame_count else None
        return VideoInfo(width=width, height=height, fps=round(fps, 3),
                         frame_count=frame_count, duration_s=duration)
    finally:
        cap.release()


def read_frame(path: str | Path, index: int = 0) -> np.ndarray:
    """Decode one frame (BGR) at `index`; an index past the end returns the last readable
    frame. Used for still previews, e.g. for drawing zones."""
    if index < 0:
        raise VideoError("Frame index must not be negative.")
    cap = cv2.VideoCapture(str(path))
    try:
        if not cap.isOpened():
            raise VideoError("The file could not be opened as a video.")
        if index:
            cap.set(cv2.CAP_PROP_POS_FRAMES, index)
        ok, frame = cap.read()
        if (not ok or frame is None) and index:
            total = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            cap.set(cv2.CAP_PROP_POS_FRAMES, max(0, total - 1))
            ok, frame = cap.read()
        if not ok or frame is None or frame.size == 0:
            raise VideoError("No readable frame at that position.")
        return frame
    finally:
        cap.release()


@dataclass(frozen=True)
class Frame:
    index: int          # index in the source video (not the processed count)
    timestamp_s: float  # position in the video, derived from index / fps
    image: np.ndarray   # BGR image, HxWx3


class FileVideoSource:
    """Iterate over frames of a video file, optionally skipping frames.

    `frame_skip=1` yields every frame, `2` every second frame, and so on.
    Unreadable frames mid-stream are counted in `corrupt_frames` and skipped;
    reading stops at the first end-of-file.
    """

    def __init__(self, path: str | Path, frame_skip: int = 1):
        if frame_skip < 1:
            raise ValueError("frame_skip must be >= 1")
        self.path = Path(path)
        self.frame_skip = frame_skip
        self.info: VideoInfo | None = None
        self.corrupt_frames = 0
        self._cap: cv2.VideoCapture | None = None

    def open(self) -> VideoInfo:
        self.info = probe_video(self.path)
        self._cap = cv2.VideoCapture(str(self.path))
        if not self._cap.isOpened():
            raise VideoError("The file could not be opened as a video.")
        return self.info

    @property
    def expected_frames(self) -> int | None:
        """Frames this source will yield (after frame_skip), or None if the
        container does not report a frame count. May be slightly off for some codecs."""
        if self.info is None or self.info.frame_count <= 0:
            return None
        return -(-self.info.frame_count // self.frame_skip)  # ceil division

    def frames(self) -> Iterator[Frame]:
        if self._cap is None or self.info is None:
            raise VideoError("Video source is not open.")
        index = 0
        while True:
            ok = self._cap.grab()
            if not ok:
                break  # end of stream
            if index % self.frame_skip == 0:
                ok, image = self._cap.retrieve()
                if ok and image is not None and image.size > 0:
                    yield Frame(index, index / self.info.fps, image)
                else:
                    self.corrupt_frames += 1
            index += 1

    def close(self) -> None:
        if self._cap is not None:
            self._cap.release()
            self._cap = None

    def __enter__(self) -> "FileVideoSource":
        self.open()
        return self

    def __exit__(self, *exc) -> None:
        self.close()
