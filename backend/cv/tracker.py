"""Multi-object tracking: persistent track IDs on top of per-frame detections.

Pure computer vision: no FastAPI, SQLAlchemy or frontend imports. Data flow:

    list[Detection] -> sanitize -> cross-class duplicate suppression
                    -> ByteTrack (Ultralytics implementation)
                    -> list[TrackedObject]  (+ bookkeeping in TrackRegistry)

Everything that touches Ultralytics' BYTETracker lives in this module
(`_DetectionBatch` and `ByteTrackTracker`). The tracker consumes the plain
`Detection` objects produced by cv.detector, never YOLO internals, and any other
tracker can be swapped in by implementing the `Tracker` protocol below.

Behaviour worth knowing (all verified against the real implementation):
- Except in the very first frame, a new object is first *reported* on its second
  sighting (ByteTrack confirms a track only after it is matched once). `first_seen_*`
  still refers to the first *detection*, taken from the tracker's own start frame.
- IDs come from a per-tracker counter and are never renumbered. A one-frame false
  positive consumes an ID without ever being reported, so reported IDs can have
  gaps (1, 3, 4, ...). Hiding that would mean inventing IDs.
- An object that disappears keeps its ID for `track_buffer` processed frames. If it
  returns within that window it gets the same ID; after that it is a new object with
  a new ID. The tracker has no appearance model, so it cannot tell it is the same
  object.
- Ultralytics reports a removed track on two consecutive frames; the registry
  treats "ended" idempotently.
"""
from __future__ import annotations

import logging
import math
import os
import time
from collections import Counter, deque
from dataclasses import asdict, dataclass, field
from typing import Any, Iterable, Protocol, Sequence

import numpy as np

from cv.detector import Detection

logger = logging.getLogger("cv.tracker")

TRACKER_NAME = "bytetrack"
MIN_ULTRALYTICS_HINT = "ultralytics>=8.4.215"
_MALFORMED_LOG_LIMIT = 3  # log the first few frames with bad detections, then only count


def _log(level: int, event: str, **fields: Any) -> None:
    """Structured log record: `event` is the message, `fields` ride along in
    `record.fields` (the app's formatters render them; plain handlers ignore them)."""
    logger.log(level, event, extra={"event": event, "fields": fields})


# --------------------------------------------------------------------------- errors
class TrackerError(Exception):
    """Tracking failed. `frame_index` (source frame) is attached when known."""

    def __init__(self, message: str, *, frame_index: int | None = None):
        super().__init__(message)
        self.frame_index = frame_index


class TrackerConfigError(TrackerError):
    """Invalid tracker configuration or an unusable installation."""


class FrameOrderError(TrackerError):
    """update() was called with a frame index that does not increase."""


# --------------------------------------------------------------------------- configuration
@dataclass(frozen=True)
class TrackerConfig:
    """Every tracking setting lives here. The defaults are Ultralytics' standard
    ByteTrack values; the application's Settings import them rather than
    repeating the numbers."""

    track_high_thresh: float = 0.25   # detections >= this take part in the first association
    track_low_thresh: float = 0.1     # detections in (low, high) only rescue existing tracks
    new_track_thresh: float = 0.25    # minimum score to start a new track
    track_buffer: int = 30            # processed frames a lost track is kept alive
    match_thresh: float = 0.8         # association cost threshold (cost = 1 - IoU)
    fuse_score: bool = True           # fold detection score into the association cost
    duplicate_iou: float = 0.7        # cross-class duplicate suppression; 0 disables
    history_length: int = 30          # trail points kept per track

    def __post_init__(self) -> None:
        def unit(name: str, value: Any, *, allow_zero: bool = False) -> None:
            ok = isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
            low_ok = value >= 0 if allow_zero else value > 0
            if not (ok and low_ok and value <= 1.0):
                lo = "[0" if allow_zero else "(0"
                raise TrackerConfigError(f"{name} must be in {lo}, 1].")

        unit("track_high_thresh", self.track_high_thresh)
        unit("track_low_thresh", self.track_low_thresh)
        unit("new_track_thresh", self.new_track_thresh)
        unit("match_thresh", self.match_thresh)
        unit("duplicate_iou", self.duplicate_iou, allow_zero=True)
        if not self.track_low_thresh < self.track_high_thresh:
            raise TrackerConfigError("track_low_thresh must be smaller than track_high_thresh.")
        if not (isinstance(self.track_buffer, int) and not isinstance(self.track_buffer, bool)
                and 1 <= self.track_buffer <= 3000):
            raise TrackerConfigError("track_buffer must be an integer between 1 and 3000.")
        if not (isinstance(self.history_length, int) and not isinstance(self.history_length, bool)
                and 1 <= self.history_length <= 1000):
            raise TrackerConfigError("history_length must be an integer between 1 and 1000.")
        if not isinstance(self.fuse_score, bool):
            raise TrackerConfigError("fuse_score must be true or false.")

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


# --------------------------------------------------------------------------- results
@dataclass(frozen=True)
class TrackedObject:
    """One object that ByteTrack matched to a detection in the current frame.

    `bbox`, `confidence` and `center` come from the matched detection (not the
    Kalman estimate), so they are exactly what the detector saw. `class_name` is
    the track's majority class over its life, which keeps labels stable when the
    detector wavers between e.g. car and truck; the per-frame detector class is
    in `frame_class_name`.

    `reference_point` is the bottom-centre of the box: where a person's feet or a
    vehicle's wheels meet the ground. Zone and line-crossing logic (later
    milestones) should use it. `trail` holds its recent positions, oldest first.

    `first_seen_*` is the frame of the first detection; `hits` counts frames in
    which the track was matched *and reported*, so it excludes that first
    unconfirmed frame.
    """

    track_id: int
    class_id: int
    class_name: str
    frame_class_name: str
    confidence: float
    bbox: tuple[float, float, float, float]
    center: tuple[float, float]
    reference_point: tuple[float, float]
    first_seen_frame: int
    first_seen_s: float
    last_seen_frame: int
    last_seen_s: float
    frame_index: int
    timestamp_s: float
    hits: int
    trail: tuple[tuple[float, float], ...] = ()

    def to_dict(self) -> dict[str, Any]:
        x1, y1, x2, y2 = self.bbox
        return {
            "track_id": self.track_id,
            "class_id": self.class_id,
            "class_name": self.class_name,
            "confidence": round(self.confidence, 4),
            "bbox": [round(x1, 1), round(y1, 1), round(x2, 1), round(y2, 1)],
            "center": [round(self.center[0], 1), round(self.center[1], 1)],
            "reference_point": [round(self.reference_point[0], 1), round(self.reference_point[1], 1)],
            "first_seen_frame": self.first_seen_frame,
            "hits": self.hits,
        }


@dataclass(frozen=True)
class TrackUpdate:
    """Result of one `Tracker.update()` call."""

    tracks: list[TrackedObject]
    ended_track_ids: tuple[int, ...] = ()   # tracks removed this frame (gone for good)
    malformed_detections: int = 0
    suppressed_duplicates: int = 0
    tracking_ms: float = 0.0


@dataclass
class TrackerStats:
    frames: int = 0
    malformed_detections: int = 0
    suppressed_duplicates: int = 0
    tracking_seconds: float = 0.0


# --------------------------------------------------------------------------- registry
@dataclass
class TrackRecord:
    track_id: int
    first_seen_frame: int
    first_seen_s: float
    last_seen_frame: int
    last_seen_s: float
    class_votes: Counter = field(default_factory=Counter)   # class_id -> frames
    class_names: dict[int, str] = field(default_factory=dict)
    last_class_id: int = -1
    hits: int = 0
    state: str = "active"                                    # active | lost | ended
    trail: deque = field(default_factory=deque)

    def stable_class_id(self) -> int:
        """Most frequent class; on a tie the most recently seen class wins."""
        best = max(self.class_votes.values())
        tied = [c for c, n in self.class_votes.items() if n == best]
        return self.last_class_id if self.last_class_id in tied else tied[0]


class TrackRegistry:
    """Bookkeeping for every track that has been reported: lifetime, class votes,
    trail and state. Counts here are unique tracks, unlike per-frame detections."""

    def __init__(self, history_length: int = 30):
        self._history_length = history_length
        self._records: dict[int, TrackRecord] = {}
        self.max_active = 0
        self._active_now = 0

    def __len__(self) -> int:
        return len(self._records)

    def __contains__(self, track_id: int) -> bool:
        return track_id in self._records

    def get(self, track_id: int) -> TrackRecord | None:
        return self._records.get(track_id)

    def observe(self, track_id: int, detection: Detection, *, frame_index: int, timestamp_s: float,
                first_seen_frame: int, first_seen_s: float) -> TrackRecord:
        record = self._records.get(track_id)
        if record is None:
            record = TrackRecord(
                track_id=track_id, first_seen_frame=first_seen_frame, first_seen_s=first_seen_s,
                last_seen_frame=frame_index, last_seen_s=timestamp_s,
                trail=deque(maxlen=self._history_length),
            )
            self._records[track_id] = record
        record.last_seen_frame = frame_index
        record.last_seen_s = timestamp_s
        record.hits += 1
        record.state = "active"
        record.class_votes[detection.class_id] += 1
        record.class_names[detection.class_id] = detection.class_name
        record.last_class_id = detection.class_id
        x1, _y1, x2, y2 = detection.bbox
        record.trail.append(((x1 + x2) / 2.0, y2))
        return record

    def end_frame(self, active_ids: Iterable[int]) -> None:
        """Mark every non-ended track that was not reported this frame as lost."""
        active = set(active_ids)
        for record in self._records.values():
            if record.state != "ended" and record.track_id not in active:
                record.state = "lost"
        self._active_now = len(active)
        self.max_active = max(self.max_active, self._active_now)

    def end(self, track_id: int) -> bool:
        """Mark a track as gone for good. Returns True only the first time, and
        False for IDs that were never reported (e.g. unconfirmed false positives)."""
        record = self._records.get(track_id)
        if record is None or record.state == "ended":
            return False
        record.state = "ended"
        return True

    # ---- summary ---------------------------------------------------------------
    @property
    def total_tracks(self) -> int:
        return len(self._records)

    @property
    def active_tracks(self) -> int:
        return self._active_now

    def count_state(self, state: str) -> int:
        return sum(1 for r in self._records.values() if r.state == state)

    def class_counts(self) -> dict[str, int]:
        """Unique tracks per class, using each track's stable (majority) class."""
        counts: Counter = Counter()
        for r in self._records.values():
            counts[r.class_names[r.stable_class_id()]] += 1
        return dict(counts)

    def snapshot(self) -> dict[str, Any]:
        return {
            "total_tracks": self.total_tracks,
            "active_tracks": self.active_tracks,
            "lost_tracks": self.count_state("lost"),
            "ended_tracks": self.count_state("ended"),
            "max_active_tracks": self.max_active,
            "track_counts": self.class_counts(),
        }

    def clear(self) -> None:
        self._records.clear()
        self.max_active = 0
        self._active_now = 0


# --------------------------------------------------------------------------- detection hygiene
def _is_valid_detection(d: Any) -> bool:
    if not isinstance(d, Detection):
        return False
    try:
        if isinstance(d.class_id, bool) or not isinstance(d.class_id, int):
            return False
        if not isinstance(d.class_name, str) or not d.class_name:
            return False
        conf = float(d.confidence)
        if not math.isfinite(conf) or not 0.0 <= conf <= 1.0:
            return False
        if len(d.bbox) != 4:
            return False
        x1, y1, x2, y2 = (float(v) for v in d.bbox)
    except (TypeError, ValueError):
        return False
    return all(math.isfinite(v) for v in (x1, y1, x2, y2)) and x2 > x1 and y2 > y1


def sanitize_detections(detections: Iterable[Any] | None) -> tuple[list[Detection], int]:
    """Drop malformed detections instead of letting one bad box break a whole run.
    Returns the valid detections (original order) and how many were dropped."""
    if detections is None:
        return [], 0
    try:
        items = list(detections)
    except TypeError as exc:
        raise TrackerError("detections must be an iterable of Detection objects.") from exc
    valid = [d for d in items if _is_valid_detection(d)]
    return valid, len(items) - len(valid)


def _iou(a: Sequence[float], b: Sequence[float]) -> float:
    ix1, iy1 = max(a[0], b[0]), max(a[1], b[1])
    ix2, iy2 = min(a[2], b[2]), min(a[3], b[3])
    inter = max(0.0, ix2 - ix1) * max(0.0, iy2 - iy1)
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def suppress_cross_class_duplicates(
    detections: Sequence[Detection], iou_threshold: float
) -> tuple[list[Detection], int]:
    """Remove near-identical boxes that carry *different* classes (typically one
    vehicle detected as both 'car' and 'truck'), keeping the higher-confidence one.

    YOLO's own NMS only suppresses overlaps within a class, so such pairs reach the
    tracker, which compares boxes without regard to class and would flip-flop IDs
    between the two. The threshold is deliberately high: legitimate overlapping
    pairs such as a rider on a motorcycle overlap far less than 0.7 IoU.
    """
    n = len(detections)
    if iou_threshold <= 0 or n < 2:
        return list(detections), 0
    order = sorted(range(n), key=lambda i: -detections[i].confidence)  # stable
    kept: list[int] = []
    for i in order:
        clash = any(
            detections[j].class_id != detections[i].class_id
            and _iou(detections[i].bbox, detections[j].bbox) >= iou_threshold
            for j in kept
        )
        if not clash:
            kept.append(i)
    kept.sort()  # back to detector order so ByteTrack's detection indices stay predictable
    return [detections[i] for i in kept], n - len(kept)


# --------------------------------------------------------------------------- protocol
class Tracker(Protocol):
    """What the rest of the system needs from a tracker."""

    config: TrackerConfig
    registry: TrackRegistry
    stats: TrackerStats

    def update(self, detections: Sequence[Detection], *, frame_index: int, timestamp_s: float) -> TrackUpdate: ...

    def reset(self) -> None: ...


# --------------------------------------------------------------------------- ByteTrack adapter
class _DetectionBatch:
    """The small numpy-backed 'results' object Ultralytics' BYTETracker expects:
    `conf`, `cls`, `xywh` (centre x/y, width, height) and boolean-mask indexing."""

    def __init__(self, xyxy: np.ndarray, conf: np.ndarray, cls: np.ndarray):
        self.xyxy = np.asarray(xyxy, dtype=np.float32).reshape(-1, 4)
        self.conf = np.asarray(conf, dtype=np.float32).reshape(-1)
        self.cls = np.asarray(cls, dtype=np.float32).reshape(-1)

    @classmethod
    def from_detections(cls, detections: Sequence[Detection]) -> "_DetectionBatch":
        return cls(
            np.array([d.bbox for d in detections], dtype=np.float32),
            np.array([d.confidence for d in detections], dtype=np.float32),
            np.array([d.class_id for d in detections], dtype=np.float32),
        )

    @property
    def xywh(self) -> np.ndarray:
        x1, y1, x2, y2 = self.xyxy.T
        return np.stack([(x1 + x2) / 2, (y1 + y2) / 2, x2 - x1, y2 - y1], axis=1)

    def __len__(self) -> int:
        return len(self.conf)

    def __getitem__(self, mask: np.ndarray) -> "_DetectionBatch":
        return _DetectionBatch(self.xyxy[mask], self.conf[mask], self.cls[mask])


def _load_bytetrack():
    # A server must never pip-install packages while handling a request; Ultralytics
    # would otherwise try to fetch a missing 'lap' at first use.
    os.environ.setdefault("YOLO_AUTOINSTALL", "False")
    try:
        from ultralytics.trackers.byte_tracker import BYTETracker
        from ultralytics.utils import IterableSimpleNamespace
    except ImportError as exc:
        raise TrackerConfigError(
            "ByteTrack needs the 'ultralytics' and 'lap' packages. "
            f"Install them with: pip install \"{MIN_ULTRALYTICS_HINT}\" lap"
        ) from exc
    if not hasattr(BYTETracker, "reset_id"):
        raise TrackerConfigError(
            f"The installed ultralytics is too old for per-tracker track IDs; install {MIN_ULTRALYTICS_HINT}."
        )
    return BYTETracker, IterableSimpleNamespace


def ensure_available() -> None:
    """Raise TrackerConfigError if ByteTrack cannot be used. Cheap; for fail-fast checks."""
    _load_bytetrack()


class ByteTrackTracker:
    """ByteTrack tracking over `Detection` objects (see module docstring)."""

    name = TRACKER_NAME

    def __init__(self, config: TrackerConfig | None = None):
        self.config = config or TrackerConfig()
        bytetrack_cls, namespace_cls = _load_bytetrack()
        self._args = namespace_cls(
            track_high_thresh=self.config.track_high_thresh,
            track_low_thresh=self.config.track_low_thresh,
            new_track_thresh=self.config.new_track_thresh,
            track_buffer=self.config.track_buffer,
            match_thresh=self.config.match_thresh,
            fuse_score=self.config.fuse_score,
        )
        self._bytetrack_cls = bytetrack_cls
        self._bt = bytetrack_cls(self._args)
        self.registry = TrackRegistry(self.config.history_length)
        self.stats = TrackerStats()
        self._last_frame_index: int | None = None
        # (tracker frame counter, source frame index, timestamp) of recent updates. A track
        # is confirmed one update after it is created, so only the latest few are needed
        # to translate its start frame back to a source frame.
        self._recent: deque[tuple[int, int, float]] = deque(maxlen=16)
        self._failed = False
        self._malformed_logged = 0

    def reset(self) -> None:
        self._bt = self._bytetrack_cls(self._args)   # fresh state and a fresh ID counter
        self.registry.clear()
        self.stats = TrackerStats()
        self._last_frame_index = None
        self._recent.clear()
        self._failed = False
        self._malformed_logged = 0

    # ------------------------------------------------------------------ update
    def update(self, detections: Sequence[Detection], *, frame_index: int, timestamp_s: float) -> TrackUpdate:
        if self._failed:
            raise TrackerError("The tracker failed earlier and must be reset() before reuse.", frame_index=frame_index)
        if isinstance(frame_index, bool) or not isinstance(frame_index, int) or frame_index < 0:
            raise TrackerError("frame_index must be a non-negative integer.", frame_index=None)
        if self._last_frame_index is not None and frame_index <= self._last_frame_index:
            # Rejected before any state changes, so a caller can recover with a valid frame.
            raise FrameOrderError(
                f"Frames must be tracked in increasing order: got {frame_index} after {self._last_frame_index}.",
                frame_index=frame_index,
            )

        started = time.perf_counter()
        valid, malformed = sanitize_detections(detections)
        kept, suppressed = suppress_cross_class_duplicates(valid, self.config.duplicate_iou)

        try:
            rows = self._bt.update(_DetectionBatch.from_detections(kept))
            tracks, ended = self._collect(rows, kept, frame_index, timestamp_s)
        except TrackerError:
            self._failed = True
            raise
        except Exception as exc:  # the library gives no typed errors; treat any failure as fatal
            self._failed = True
            raise TrackerError(f"ByteTrack update failed: {exc}", frame_index=frame_index) from exc

        self._last_frame_index = frame_index
        elapsed = time.perf_counter() - started
        self.stats.frames += 1
        self.stats.malformed_detections += malformed
        self.stats.suppressed_duplicates += suppressed
        self.stats.tracking_seconds += elapsed
        if malformed and self._malformed_logged < _MALFORMED_LOG_LIMIT:
            self._malformed_logged += 1
            _log(logging.WARNING, "tracker_malformed_detections_dropped",
                 frame_index=frame_index, dropped=malformed, received=len(valid) + malformed)
        return TrackUpdate(tracks, ended, malformed, suppressed, elapsed * 1000.0)

    # ------------------------------------------------------------------ internals
    def _collect(self, rows: np.ndarray, kept: Sequence[Detection], frame_index: int,
                 timestamp_s: float) -> tuple[list[TrackedObject], tuple[int, ...]]:
        bt = self._bt
        self._recent.append((bt.frame_id, frame_index, timestamp_s))
        frame_map = {n: (fi, ts) for n, fi, ts in self._recent}
        start_frames = {t.track_id: t.start_frame for t in bt.tracked_stracks}

        tracks: list[TrackedObject] = []
        for row in np.asarray(rows).reshape(-1, 8) if len(rows) else []:
            track_id, det_index = int(row[4]), int(row[7])
            if not 0 <= det_index < len(kept):
                raise TrackerError(f"ByteTrack returned an unknown detection index {det_index}.", frame_index=frame_index)
            det = kept[det_index]

            first_frame, first_s = frame_index, timestamp_s
            if track_id not in self.registry:
                first_frame, first_s = frame_map.get(start_frames.get(track_id, bt.frame_id), (frame_index, timestamp_s))
            record = self.registry.observe(
                track_id, det, frame_index=frame_index, timestamp_s=timestamp_s,
                first_seen_frame=first_frame, first_seen_s=first_s,
            )
            x1, y1, x2, y2 = det.bbox
            stable_id = record.stable_class_id()
            tracks.append(TrackedObject(
                track_id=track_id, class_id=stable_id, class_name=record.class_names[stable_id],
                frame_class_name=det.class_name, confidence=float(det.confidence), bbox=det.bbox,
                center=((x1 + x2) / 2.0, (y1 + y2) / 2.0), reference_point=((x1 + x2) / 2.0, y2),
                first_seen_frame=record.first_seen_frame, first_seen_s=record.first_seen_s,
                last_seen_frame=frame_index, last_seen_s=timestamp_s,
                frame_index=frame_index, timestamp_s=timestamp_s, hits=record.hits,
                trail=tuple(record.trail),
            ))
        tracks.sort(key=lambda t: t.track_id)

        ended = sorted({t.track_id for t in getattr(bt, "removed_stracks_frame", ()) if self.registry.end(t.track_id)})
        self.registry.end_frame(t.track_id for t in tracks)
        return tracks, tuple(ended)
