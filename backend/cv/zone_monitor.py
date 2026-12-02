"""Restricted-zone monitoring: which tracked objects are inside which polygon, and
when they ENTER and EXIT. Pure computer vision; no FastAPI, database or frontend code.

    TrackUpdate.tracks (TrackedObject.reference_point, track_id)
        -> ZoneMonitor.update(...) -> ZoneUpdate(events, occupancy)

Rules (all covered by tests):
- A track's position is its `reference_point` (bottom-centre of the box, i.e. where it
  touches the ground). A point on a polygon edge or vertex counts as INSIDE.
- Debounce: a track must be observed inside for `enter_frames` consecutive processed
  frames before an ENTER event, and outside for `exit_frames` consecutive processed
  frames before an EXIT event. A one-frame wobble across the edge therefore produces
  no events. The ENTER event carries `since_frame_index`, the first frame of the
  confirmed stay. Debounce counts *processed* frames, so it spans more video time
  when frame_skip > 1.
- A track that is not reported in a frame (briefly lost by the tracker) keeps its
  state; it is neither inside nor outside evidence. When the tracker ends the track
  for good, an EXIT with reason "track_ended" is emitted if it was inside.
- Occupancy is the number of confirmed-inside tracks that are *visible in the current
  frame*. Pending (not yet debounced) tracks and tracks the tracker has temporarily
  lost are not counted, so a person who has walked away is not counted as present
  while ByteTrack keeps their track alive. Because of that buffer, an EXIT with reason
  "track_ended" can be confirmed up to TRACK_BUFFER processed frames after the object was
  last seen; its `since_frame_index` is that last-seen frame.
- Events are never invented: every ENTER has a matching later EXIT, except for
  tracks still inside when the video ends (see ZoneMonitor.open_stays()).
"""
from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

from cv.geometry import on_segment as _on_segment
from cv.geometry import segments_intersect as _segments_intersect
from cv.tracker import TrackedObject

ENTER = "enter"
EXIT = "exit"
MIN_POINTS = 3
MAX_POINTS = 100
MIN_AREA_FRACTION = 1e-4      # polygon must cover at least 0.01% of the frame
MIN_AREA_PX = 4.0             # ... and at least this many square pixels


class ZoneError(ValueError):
    """An invalid zone polygon or configuration (message is user-readable)."""


# --------------------------------------------------------------------------- geometry
def polygon_area(points: Sequence[Sequence[float]]) -> float:
    """Absolute area by the shoelace formula."""
    s = 0.0
    n = len(points)
    for i in range(n):
        x1, y1 = points[i]
        x2, y2 = points[(i + 1) % n]
        s += x1 * y2 - x2 * y1
    return abs(s) / 2.0


def point_in_polygon(point: Sequence[float], polygon: Sequence[Sequence[float]]) -> bool:
    """Ray casting, with points on an edge or vertex counted as inside."""
    x, y = point
    n = len(polygon)
    inside = False
    for i in range(n):
        a, b = polygon[i], polygon[(i + 1) % n]
        if _on_segment((x, y), a, b):
            return True
        (x1, y1), (x2, y2) = a, b
        if (y1 > y) != (y2 > y):
            x_cross = x1 + (y - y1) * (x2 - x1) / (y2 - y1)
            if x < x_cross:
                inside = not inside
    return inside


def is_self_intersecting(points: Sequence[Sequence[float]]) -> bool:
    n = len(points)
    for i in range(n):
        a1, a2 = points[i], points[(i + 1) % n]
        for j in range(i + 1, n):
            if j == i or (j + 1) % n == i or j == (i + 1) % n:
                continue  # adjacent edges share a vertex by definition
            if _segments_intersect(a1, a2, points[j], points[(j + 1) % n]):
                return True
    return False


def validate_polygon(points: Any, width: float, height: float) -> list[tuple[float, float]]:
    """Return the cleaned polygon, or raise ZoneError with a clear message.

    Rejects: fewer than 3 or more than MAX_POINTS points, non-numeric or non-finite
    values, points outside the frame, repeated points, (near-)zero area (including all
    points collinear) and self-intersecting outlines. Coordinates are frame pixels.
    """
    if not isinstance(points, (list, tuple)):
        raise ZoneError("points must be a list of [x, y] pairs.")
    if len(points) < MIN_POINTS:
        raise ZoneError(f"A zone needs at least {MIN_POINTS} points.")
    if len(points) > MAX_POINTS:
        raise ZoneError(f"A zone can have at most {MAX_POINTS} points.")
    if not (width > 0 and height > 0):
        raise ZoneError("The frame size is unknown.")

    cleaned: list[tuple[float, float]] = []
    for i, p in enumerate(points):
        if not isinstance(p, (list, tuple)) or len(p) != 2:
            raise ZoneError(f"Point {i + 1} must be an [x, y] pair.")
        try:
            if any(isinstance(v, bool) for v in p):
                raise TypeError
            x, y = float(p[0]), float(p[1])
        except (TypeError, ValueError):
            raise ZoneError(f"Point {i + 1} must contain numbers.") from None
        if not (math.isfinite(x) and math.isfinite(y)):
            raise ZoneError(f"Point {i + 1} must be a finite number.")
        if not (0 <= x <= width and 0 <= y <= height):
            raise ZoneError(f"Point {i + 1} ({x:g}, {y:g}) is outside the {width:g}x{height:g} video frame.")
        cleaned.append((x, y))

    if len(set(cleaned)) != len(cleaned):
        raise ZoneError("A zone cannot repeat the same point.")
    if is_self_intersecting(cleaned):   # first: a bow-tie also has ~zero signed area
        raise ZoneError("The zone outline crosses itself. Order the points around the edge.")
    if polygon_area(cleaned) < max(MIN_AREA_PX, MIN_AREA_FRACTION * width * height):
        raise ZoneError("The zone is degenerate: its area is (almost) zero, e.g. all points are on one line.")
    return cleaned


# --------------------------------------------------------------------------- configuration / data
@dataclass(frozen=True)
class ZoneMonitorConfig:
    enter_frames: int = 3   # consecutive processed frames inside before ENTER
    exit_frames: int = 3    # consecutive processed frames outside before EXIT

    def __post_init__(self) -> None:
        for name in ("enter_frames", "exit_frames"):
            v = getattr(self, name)
            if isinstance(v, bool) or not isinstance(v, int) or not 1 <= v <= 1000:
                raise ZoneError(f"{name} must be an integer between 1 and 1000.")

    def as_dict(self) -> dict[str, int]:
        return {"enter_frames": self.enter_frames, "exit_frames": self.exit_frames}


@dataclass(frozen=True)
class Zone:
    id: int
    name: str
    polygon: tuple[tuple[float, float], ...]

    def __post_init__(self) -> None:
        if len(self.polygon) < MIN_POINTS:
            raise ZoneError(f"Zone '{self.name}' needs at least {MIN_POINTS} points.")

    def contains(self, point: Sequence[float]) -> bool:
        return point_in_polygon(point, self.polygon)


@dataclass(frozen=True)
class ZoneEvent:
    type: str                  # "enter" | "exit"
    zone_id: int
    zone_name: str
    track_id: int
    class_name: str
    frame_index: int           # frame at which the event was confirmed
    timestamp_s: float
    since_frame_index: int     # ENTER: first frame of the stay; EXIT: first frame outside / last seen
    reason: str                # "debounced" (ENTER, EXIT moved) | "track_ended"
    point: tuple[float, float]

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.type, "zone_id": self.zone_id, "zone_name": self.zone_name,
            "track_id": self.track_id, "class_name": self.class_name,
            "frame_index": self.frame_index, "timestamp_s": round(self.timestamp_s, 3),
            "since_frame_index": self.since_frame_index, "reason": self.reason,
            "point": [round(self.point[0], 1), round(self.point[1], 1)],
        }


@dataclass(frozen=True)
class ZoneUpdate:
    events: list[ZoneEvent]
    occupancy: dict[int, int]                 # zone id -> tracks inside now
    inside_track_ids: dict[int, frozenset]    # zone id -> track ids inside now

    @property
    def highlighted_track_ids(self) -> frozenset:
        """Every track that is inside at least one zone."""
        ids: set[int] = set()
        for s in self.inside_track_ids.values():
            ids |= s
        return frozenset(ids)


@dataclass
class _TrackZoneState:
    inside: bool = False            # confirmed state
    streak: int = 0                 # consecutive observations contradicting `inside`
    streak_start: int = -1          # frame index where that streak began
    class_name: str = ""
    last_point: tuple[float, float] = (0.0, 0.0)
    last_frame: int = -1
    last_ts: float = 0.0
    entered_frame: int = -1


@dataclass
class _ZoneStats:
    entries: int = 0
    exits: int = 0
    max_occupancy: int = 0
    entries_by_class: Counter = field(default_factory=Counter)


# --------------------------------------------------------------------------- monitor
class ZoneMonitor:
    def __init__(self, zones: Iterable[Zone], config: ZoneMonitorConfig | None = None):
        self.zones: list[Zone] = list(zones)
        ids = [z.id for z in self.zones]
        if len(set(ids)) != len(ids):
            raise ZoneError("Zone ids must be unique.")
        self.config = config or ZoneMonitorConfig()
        self._state: dict[tuple[int, int], _TrackZoneState] = {}   # (zone id, track id)
        self._stats: dict[int, _ZoneStats] = {z.id: _ZoneStats() for z in self.zones}
        self._last_frame: int | None = None
        self._visible: set[int] = set()      # track ids reported in the latest frame
        self.total_events = 0

    # ---- main entry -----------------------------------------------------------
    def update(self, tracks: Sequence[TrackedObject], ended_track_ids: Iterable[int] = (),
               *, frame_index: int, timestamp_s: float) -> ZoneUpdate:
        if isinstance(frame_index, bool) or not isinstance(frame_index, int) or frame_index < 0:
            raise ZoneError("frame_index must be a non-negative integer.")
        if self._last_frame is not None and frame_index <= self._last_frame:
            raise ZoneError(f"Frames must be monitored in increasing order: got {frame_index} after {self._last_frame}.")
        self._last_frame = frame_index
        self._visible = {t.track_id for t in tracks}

        events: list[ZoneEvent] = []
        cfg = self.config
        for zone in self.zones:
            for t in tracks:
                p = t.reference_point
                if not (isinstance(p, tuple) and len(p) == 2 and all(math.isfinite(v) for v in p)):
                    continue  # a track without a usable position is no evidence either way
                st = self._state.setdefault((zone.id, t.track_id), _TrackZoneState())
                st.class_name, st.last_point, st.last_frame, st.last_ts = t.class_name, p, frame_index, timestamp_s
                now_inside = zone.contains(p)
                if now_inside == st.inside:
                    st.streak = 0
                    continue
                if st.streak == 0:
                    st.streak_start = frame_index
                st.streak += 1
                needed = cfg.enter_frames if now_inside else cfg.exit_frames
                if st.streak >= needed:
                    st.inside = now_inside
                    st.streak = 0
                    events.append(self._emit(zone, t.track_id, st, ENTER if now_inside else EXIT,
                                             frame_index, timestamp_s, st.streak_start,
                                             "debounced", p))
                    if now_inside:
                        st.entered_frame = st.streak_start

        for track_id in ended_track_ids:
            for zone in self.zones:
                st = self._state.get((zone.id, track_id))
                if st is not None and st.inside:
                    st.inside = False
                    events.append(self._emit(zone, track_id, st, EXIT, frame_index, timestamp_s,
                                             st.last_frame, "track_ended", st.last_point))
                if st is not None:
                    del self._state[(zone.id, track_id)]   # the ID is never reused; free the state

        events.sort(key=lambda e: (e.zone_id, e.track_id, e.type))
        inside = self._inside_ids()
        occupancy = {z.id: len(inside[z.id]) for z in self.zones}
        for zid, n in occupancy.items():
            s = self._stats[zid]
            s.max_occupancy = max(s.max_occupancy, n)
        return ZoneUpdate(events, occupancy, {k: frozenset(v) for k, v in inside.items()})

    def _emit(self, zone: Zone, track_id: int, st: _TrackZoneState, kind: str, frame_index: int,
              ts: float, since: int, reason: str, point: tuple[float, float]) -> ZoneEvent:
        stats = self._stats[zone.id]
        if kind == ENTER:
            stats.entries += 1
            stats.entries_by_class[st.class_name] += 1
        else:
            stats.exits += 1
        self.total_events += 1
        return ZoneEvent(kind, zone.id, zone.name, track_id, st.class_name, frame_index, ts, since, reason, point)

    def _inside_ids(self) -> dict[int, set[int]]:
        out: dict[int, set[int]] = {z.id: set() for z in self.zones}
        for (zid, tid), st in self._state.items():
            if st.inside and tid in self._visible:
                out[zid].add(tid)
        return out

    # ---- reporting (occupancy figures count visible tracks only) -----------------------------------------------------------------
    def occupancy(self) -> dict[int, int]:
        return {zid: len(ids) for zid, ids in self._inside_ids().items()}

    def open_stays(self) -> list[tuple[int, int]]:
        """(zone id, track id) pairs still inside right now, e.g. at the end of a video."""
        return sorted((zid, tid) for (zid, tid), st in self._state.items() if st.inside)

    def snapshot(self) -> dict[str, dict[str, Any]]:
        """Per-zone summary keyed by zone id (as a string, JSON-friendly)."""
        inside = self._inside_ids()
        out: dict[str, dict[str, Any]] = {}
        for z in self.zones:
            s = self._stats[z.id]
            out[str(z.id)] = {
                "name": z.name, "occupancy": len(inside[z.id]), "max_occupancy": s.max_occupancy,
                "entries": s.entries, "exits": s.exits, "entries_by_class": dict(s.entries_by_class),
            }
        return out
