"""Detection pipeline:  video source  ->  detector  ->  per-frame results.

    with DetectionPipeline(source, detector) as pipe:
        for result in pipe.run():          # FrameResult per processed frame
            ...

Milestone 4 adds `TrackingPipeline` below: a *consumer* of this generator that
wraps `DetectionPipeline.run()` and enriches each FrameResult with track IDs. The
detection pipeline itself is unchanged, and nothing here imports a database or web
framework.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable, Iterator

from cv.detector import Detection, Detector, DetectorError, InvalidFrameError
from cv.tracker import TrackedObject, Tracker, TrackRegistry, TrackUpdate
from cv.video_source import Frame, VideoError, VideoInfo


@dataclass(frozen=True)
class FrameResult:
    frame: Frame
    detections: list[Detection]
    inference_ms: float  # time spent inside detector.detect for this frame


@dataclass
class PipelineStats:
    processed_frames: int = 0
    invalid_frames: int = 0       # frames the detector rejected as unusable
    inference_seconds: float = 0.0
    stopped: bool = False         # True when should_stop() ended the run early


class DetectionPipeline:
    def __init__(
        self,
        source,  # FileVideoSource or any object with open()/frames()/close()
        detector: Detector,
        *,
        should_stop: Callable[[], bool] | None = None,
        max_consecutive_invalid: int = 50,
    ):
        self.source = source
        self.detector = detector
        self.should_stop = should_stop or (lambda: False)
        self.max_consecutive_invalid = max_consecutive_invalid
        self.stats = PipelineStats()
        self.info: VideoInfo | None = None
        self._open = False

    # -- lifecycle ---------------------------------------------------------
    def open(self) -> VideoInfo:
        if not self._open:
            self.info = self.source.open()
            self._open = True
        return self.info

    def close(self) -> None:
        if self._open:
            self.source.close()
            self._open = False

    def __enter__(self) -> "DetectionPipeline":
        self.open()
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    @property
    def expected_frames(self) -> int | None:
        """How many frames this run is expected to process, if the source can tell."""
        return getattr(self.source, "expected_frames", None)

    @property
    def skipped_frames(self) -> int:
        """Frames lost to decode errors (source) or rejected by the detector."""
        return self.stats.invalid_frames + getattr(self.source, "corrupt_frames", 0)

    # -- main loop ---------------------------------------------------------
    def run(self) -> Iterator[FrameResult]:
        if not self._open:
            raise VideoError("Pipeline is not open. Use it as a context manager.")
        consecutive_invalid = 0
        for frame in self.source.frames():
            if self.should_stop():
                self.stats.stopped = True
                return
            started = time.perf_counter()
            try:
                detections = self.detector.detect(frame.image)
            except InvalidFrameError:
                # A bad frame is skipped and counted; a run of them means the source is broken.
                self.stats.invalid_frames += 1
                consecutive_invalid += 1
                if consecutive_invalid >= self.max_consecutive_invalid:
                    raise DetectorError(
                        f"Aborted: {consecutive_invalid} unreadable frames in a row."
                    )
                continue
            elapsed = time.perf_counter() - started
            consecutive_invalid = 0
            self.stats.processed_frames += 1
            self.stats.inference_seconds += elapsed
            yield FrameResult(frame, detections, elapsed * 1000.0)


@dataclass(frozen=True)
class TrackedFrameResult:
    """A FrameResult enriched with tracking: the original detections stay available
    (`detections`) next to the tracked objects for the same frame."""

    frame: Frame
    detections: list[Detection]
    inference_ms: float
    tracks: list[TrackedObject]
    ended_track_ids: tuple[int, ...]
    tracking_ms: float
    active_tracks: int        # tracks reported in this frame
    total_tracks: int         # unique tracks reported so far in the run

    @classmethod
    def from_result(cls, result: FrameResult, update: TrackUpdate, registry: TrackRegistry) -> "TrackedFrameResult":
        return cls(
            frame=result.frame, detections=result.detections, inference_ms=result.inference_ms,
            tracks=update.tracks, ended_track_ids=update.ended_track_ids, tracking_ms=update.tracking_ms,
            active_tracks=len(update.tracks), total_tracks=registry.total_tracks,
        )


class TrackingPipeline:
    """FileVideoSource -> detector -> tracker -> TrackedFrameResult.

    A thin wrapper around an existing `DetectionPipeline` (it does not read frames or
    run the detector itself), so the Milestone 3 pipeline is reused unchanged. It
    exposes the same lifecycle/stat attributes, so callers can treat both alike.
    """

    def __init__(self, pipeline: DetectionPipeline, tracker: Tracker):
        self.pipeline = pipeline
        self.tracker = tracker

    # delegated lifecycle / stats ---------------------------------------------
    def open(self) -> VideoInfo:
        return self.pipeline.open()

    def close(self) -> None:
        self.pipeline.close()

    def __enter__(self) -> "TrackingPipeline":
        self.open()
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    @property
    def info(self) -> VideoInfo | None:
        return self.pipeline.info

    @property
    def stats(self) -> PipelineStats:
        return self.pipeline.stats

    @property
    def expected_frames(self) -> int | None:
        return self.pipeline.expected_frames

    @property
    def skipped_frames(self) -> int:
        return self.pipeline.skipped_frames

    @property
    def registry(self) -> TrackRegistry:
        return self.tracker.registry

    def run(self) -> Iterator[TrackedFrameResult]:
        for result in self.pipeline.run():
            update = self.tracker.update(
                result.detections, frame_index=result.frame.index, timestamp_s=result.frame.timestamp_s
            )
            yield TrackedFrameResult.from_result(result, update, self.tracker.registry)
