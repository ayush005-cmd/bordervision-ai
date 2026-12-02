"""Virtual line crossing: counts tracked objects that cross a straight line, per direction.
Pure computer vision; no FastAPI, database or frontend code.

    TrackUpdate.tracks (TrackedObject.reference_point, track_id)
        -> LineMonitor.update(...) -> LineUpdate(events, counts, highlights)

Geometry and direction
- A line runs from point A (`p1`) to point B (`p2`), in frame pixels. Its two *sides* are named after
  the line, not the screen: the **A side** is the right-hand side when you look from A towards B as
  drawn on screen (image coordinates, y down), the **B side** is the left-hand side.
  `a_to_b` means an object moved from the A side to the B side; `b_to_a` is the reverse.
  The annotated video draws an arrow across the line that points from the A side to the B side.
- A crossing is decided with real segment geometry, not proximity: the straight path between an
  object's last confirmed position and its current one must intersect the line *segment* (the
  finite line between A and B). Walking around the end of the line is not a crossing.

Duplicate-crossing prevention and noise
- Each track remembers the last *confirmed side*. A position only confirms a side when it is more
  than `margin_px` away from the line, so an object hovering on the line, or a box that jitters by a
  few pixels, cannot flip sides repeatedly. A crossing is reported once, when the confirmed side
  changes and the path between the two confirmed positions intersects the segment.
- Positions within the margin (including exactly on the line) are ignored, so moving *along* the
  line produces nothing, and a track that first appears on the line has no side yet.
- A track that goes back across the line is a new crossing in the opposite direction (so a person
  pacing back and forth is counted each time, like a turnstile would).
- Touching an end point of the line counts as meeting the segment.

Other behaviour
- Frame skipping needs no special handling: the path is drawn between consecutive *observations*,
  however many frames apart. A fast object that jumps across the line between two processed frames is
  still caught. The converse limit: an object that crosses out and back between two processed frames
  looks like no crossing at all.
- A track the tracker has lost keeps its state and its path continues if it returns. When the tracker
  ends a track for good its state is dropped; no crossing is invented for an ended track.
- Frames must be monitored in increasing order.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

from cv.geometry import cross, segment_intersection_point, segments_intersect
from cv.tracker import TrackedObject

A_TO_B = "a_to_b"
B_TO_A = "b_to_a"
EVENT_TYPE = "line_cross"
MIN_LENGTH_PX = 4.0


class LineError(ValueError):
    """An invalid line or configuration (message is user-readable)."""


def validate_line(points: Any, width: float, height: float) -> tuple[tuple[float, float], tuple[float, float]]:
    """Return the cleaned (A, B) pair or raise LineError with a clear message.

    Rejects: anything other than exactly two points, non-numeric or non-finite values, points
    outside the frame, identical points, and lines shorter than MIN_LENGTH_PX.
    """
    if not isinstance(points, (list, tuple)):
        raise LineError("points must be a list of two [x, y] pairs.")
    if len(points) != 2:
        raise LineError("A line needs exactly 2 points.")
    if not (width > 0 and height > 0):
        raise LineError("The frame size is unknown.")
    cleaned: list[tuple[float, float]] = []
    for i, p in enumerate(points):
        label = "Start point (A)" if i == 0 else "End point (B)"
        if not isinstance(p, (list, tuple)) or len(p) != 2:
            raise LineError(f"{label} must be an [x, y] pair.")
        try:
            if any(isinstance(v, bool) for v in p):
                raise TypeError
            x, y = float(p[0]), float(p[1])
        except (TypeError, ValueError):
            raise LineError(f"{label} must contain numbers.") from None
        if not (math.isfinite(x) and math.isfinite(y)):
            raise LineError(f"{label} must be a finite number.")
        if not (0 <= x <= width and 0 <= y <= height):
            raise LineError(f"{label} ({x:g}, {y:g}) is outside the {width:g}x{height:g} video frame.")
        cleaned.append((x, y))
    a, b = cleaned
    if a == b:
        raise LineError("The two points of a line cannot be identical.")
    if math.dist(a, b) < MIN_LENGTH_PX:
        raise LineError(f"The line is degenerate: it must be at least {MIN_LENGTH_PX:g} pixels long.")
    return a, b


@dataclass(frozen=True)
class LineMonitorConfig:
    margin_px: float = 4.0        # an object must be this far from the line to confirm a side
    highlight_frames: int = 10    # processed frames a crossing stays highlighted in the output video

    def __post_init__(self) -> None:
        m = self.margin_px
        if isinstance(m, bool) or not isinstance(m, (int, float)) or not math.isfinite(m) or not 0 <= m <= 200:
            raise LineError("margin_px must be a number between 0 and 200.")
        h = self.highlight_frames
        if isinstance(h, bool) or not isinstance(h, int) or not 1 <= h <= 1000:
            raise LineError("highlight_frames must be an integer between 1 and 1000.")

    def as_dict(self) -> dict[str, float]:
        return {"margin_px": float(self.margin_px), "highlight_frames": self.highlight_frames}


@dataclass(frozen=True)
class Line:
    id: int
    name: str
    p1: tuple[float, float]   # A
    p2: tuple[float, float]   # B

    def __post_init__(self) -> None:
        if len(self.p1) != 2 or len(self.p2) != 2 or self.p1 == self.p2 or self.length < MIN_LENGTH_PX:
            raise LineError(f"Line '{self.name}' is not a valid line.")

    @property
    def length(self) -> float:
        return math.dist(self.p1, self.p2)

    def signed_distance(self, point: Sequence[float]) -> float:
        """Distance of `point` from the infinite line, positive on the A side, negative on the B side."""
        return cross(self.p1, self.p2, point) / self.length

    def normal_towards_b(self) -> tuple[float, float]:
        """Unit vector perpendicular to the line pointing from the A side to the B side."""
        dx, dy = self.p2[0] - self.p1[0], self.p2[1] - self.p1[1]
        n = math.hypot(dx, dy)
        return (dy / n, -dx / n)


@dataclass(frozen=True)
class LineEvent:
    line_id: int
    line_name: str
    track_id: int
    class_name: str
    direction: str                         # "a_to_b" | "b_to_a"
    frame_index: int                       # frame at which the crossing was detected
    timestamp_s: float
    from_frame_index: int                  # frame of the last confirmed position before the crossing
    from_point: tuple[float, float]
    point: tuple[float, float]             # position at detection
    crossing_point: tuple[float, float]    # where the path met the line
    type: str = EVENT_TYPE

    def to_dict(self) -> dict[str, Any]:
        r = lambda p: [round(p[0], 1), round(p[1], 1)]  # noqa: E731
        return {
            "type": self.type, "line_id": self.line_id, "line_name": self.line_name,
            "track_id": self.track_id, "class_name": self.class_name, "direction": self.direction,
            "frame_index": self.frame_index, "timestamp_s": round(self.timestamp_s, 3),
            "from_frame_index": self.from_frame_index, "from_point": r(self.from_point),
            "point": r(self.point), "crossing_point": r(self.crossing_point),
        }


@dataclass(frozen=True)
class LineUpdate:
    events: list[LineEvent]
    counts: dict[int, dict[str, int]]          # line id -> total / a_to_b / b_to_a (cumulative)
    recent: dict[int, LineEvent]               # line id -> latest crossing still highlighted
    crossed_track_ids: dict[int, str]          # track id -> direction of its recent crossing


@dataclass
class _TrackLineState:
    side: int = 0                              # confirmed side: +1 (A), -1 (B), 0 unknown
    anchor: tuple[float, float] = (0.0, 0.0)   # last confirmed position
    anchor_frame: int = -1


@dataclass
class _LineStats:
    a_to_b: int = 0
    b_to_a: int = 0
    by_class: dict[str, Counter] = field(default_factory=lambda: defaultdict(Counter))

    @property
    def total(self) -> int:
        return self.a_to_b + self.b_to_a


class LineMonitor:
    def __init__(self, lines: Iterable[Line], config: LineMonitorConfig | None = None):
        self.lines: list[Line] = list(lines)
        ids = [ln.id for ln in self.lines]
        if len(set(ids)) != len(ids):
            raise LineError("Line ids must be unique.")
        self.config = config or LineMonitorConfig()
        self._state: dict[tuple[int, int], _TrackLineState] = {}      # (line id, track id)
        self._stats: dict[int, _LineStats] = {ln.id: _LineStats() for ln in self.lines}
        self._last_frame: int | None = None
        self._tick = 0                                                 # processed frames so far
        self._recent: dict[int, tuple[LineEvent, int]] = {}            # line id -> (event, tick)
        self._crossed: dict[int, tuple[str, int]] = {}                 # track id -> (direction, tick)
        self.total_events = 0

    # ---- main entry -----------------------------------------------------------
    def update(self, tracks: Sequence[TrackedObject], ended_track_ids: Iterable[int] = (),
               *, frame_index: int, timestamp_s: float) -> LineUpdate:
        if isinstance(frame_index, bool) or not isinstance(frame_index, int) or frame_index < 0:
            raise LineError("frame_index must be a non-negative integer.")
        if self._last_frame is not None and frame_index <= self._last_frame:
            raise LineError(f"Frames must be monitored in increasing order: got {frame_index} after {self._last_frame}.")
        self._last_frame = frame_index
        self._tick += 1

        events: list[LineEvent] = []
        margin = self.config.margin_px
        for line in self.lines:
            for t in tracks:
                p = t.reference_point
                if not (isinstance(p, tuple) and len(p) == 2 and all(math.isfinite(v) for v in p)):
                    continue  # no usable position: no evidence
                d = line.signed_distance(p)
                if abs(d) <= margin:
                    continue  # on or very near the line: side unknown, wait for a confident position
                side = 1 if d > 0 else -1
                st = self._state.setdefault((line.id, t.track_id), _TrackLineState())
                if st.side == 0:
                    st.side, st.anchor, st.anchor_frame = side, p, frame_index
                    continue
                if side == st.side:
                    st.anchor, st.anchor_frame = p, frame_index
                    continue
                # confirmed side changed: did the path really cut the finite line?
                if segments_intersect(st.anchor, p, line.p1, line.p2):
                    events.append(self._emit(line, t, st, side, frame_index, timestamp_s, p))
                st.side, st.anchor, st.anchor_frame = side, p, frame_index   # follow the object either way

        for track_id in ended_track_ids:
            for line in self.lines:
                self._state.pop((line.id, track_id), None)       # IDs are never reused; free the state
            self._crossed.pop(track_id, None)

        events.sort(key=lambda e: (e.line_id, e.track_id))
        self._expire()
        recent = {lid: ev for lid, (ev, tick) in self._recent.items()}
        crossed = {tid: d for tid, (d, tick) in self._crossed.items()}
        return LineUpdate(events, self.counts(), recent, crossed)

    def _emit(self, line: Line, t: TrackedObject, st: _TrackLineState, new_side: int, frame_index: int,
              ts: float, point: tuple[float, float]) -> LineEvent:
        direction = A_TO_B if new_side < 0 else B_TO_A           # from +1 (A side) to -1 (B side) is A -> B
        crossing = segment_intersection_point(st.anchor, point, line.p1, line.p2) or point
        ev = LineEvent(line.id, line.name, t.track_id, t.class_name, direction, frame_index, ts,
                       st.anchor_frame, st.anchor, point, crossing)
        stats = self._stats[line.id]
        if direction == A_TO_B:
            stats.a_to_b += 1
        else:
            stats.b_to_a += 1
        stats.by_class[t.class_name][direction] += 1
        self.total_events += 1
        self._recent[line.id] = (ev, self._tick)
        self._crossed[t.track_id] = (direction, self._tick)
        return ev

    def _expire(self) -> None:
        keep = self.config.highlight_frames
        self._recent = {k: v for k, v in self._recent.items() if self._tick - v[1] < keep}
        self._crossed = {k: v for k, v in self._crossed.items() if self._tick - v[1] < keep}

    # ---- reporting -------------------------------------------------------------------
    def counts(self) -> dict[int, dict[str, int]]:
        return {ln.id: {"total": self._stats[ln.id].total, A_TO_B: self._stats[ln.id].a_to_b,
                        B_TO_A: self._stats[ln.id].b_to_a} for ln in self.lines}

    def tracked_state_count(self) -> int:
        """Number of (line, track) states currently held (for tests and leak checks)."""
        return len(self._state)

    def snapshot(self) -> dict[str, dict[str, Any]]:
        """Per-line summary keyed by line id (as a string, JSON-friendly)."""
        out: dict[str, dict[str, Any]] = {}
        for ln in self.lines:
            s = self._stats[ln.id]
            out[str(ln.id)] = {
                "name": ln.name, "total": s.total, "a_to_b": s.a_to_b, "b_to_a": s.b_to_a,
                "by_class": {c: {"a_to_b": n[A_TO_B], "b_to_a": n[B_TO_A]} for c, n in s.by_class.items()},
            }
        return out
