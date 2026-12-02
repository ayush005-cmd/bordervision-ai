"""Pure-logic tests for cv/line_monitor.py (no model, no database)."""
from __future__ import annotations

import numpy as np
import pytest

from cv.annotate import LINE_COLOR, LINE_FLASH_COLOR, draw_lines, draw_tracks
from cv.geometry import segment_intersection_point, segments_intersect
from cv.line_monitor import (
    A_TO_B, B_TO_A, Line, LineError, LineMonitor, LineMonitorConfig, validate_line,
)
from cv.tracker import TrackedObject

H = Line(1, "gate", (0.0, 100.0), (200.0, 100.0))          # horizontal; A side = below (y > 100)
V = Line(2, "door", (100.0, 0.0), (100.0, 200.0))          # vertical;   A side = left  (x < 100)
D = Line(3, "path", (0.0, 0.0), (100.0, 100.0))            # diagonal;   A side = below-left (y > x)


def obj(tid, x, y, cls="person"):
    return TrackedObject(
        track_id=tid, class_id=0, class_name=cls, frame_class_name=cls, confidence=0.9,
        bbox=(x - 5, y - 40, x + 5, y), center=(x, y - 20), reference_point=(float(x), float(y)),
        first_seen_frame=0, first_seen_s=0.0, last_seen_frame=0, last_seen_s=0.0,
        frame_index=0, timestamp_s=0.0, hits=1,
    )


def mon(*lines, margin=4.0, highlight=10):
    return LineMonitor(lines or [H], LineMonitorConfig(margin, highlight))


def walk(m, positions, tid=1, start=0, step=1, cls="person"):
    """Feed one track through `positions`; returns all events."""
    events = []
    for i, (x, y) in enumerate(positions):
        f = start + i * step
        events += m.update([obj(tid, x, y, cls)], frame_index=f, timestamp_s=f / 10).events
    return events


# ---- validation ------------------------------------------------------------------------------
def test_valid_line_returned_as_float_tuples():
    assert validate_line([[10, 20], [300, 400]], 640, 480) == ((10.0, 20.0), (300.0, 400.0))
    assert validate_line(((0, 0), (640, 480)), 640, 480)          # frame corners are inside


@pytest.mark.parametrize("pts,msg", [
    ("abc", "list"), ([], "exactly 2"), ([[1, 1]], "exactly 2"), ([[1, 1], [50, 50], [90, 90]], "exactly 2"),
    ([[1, 1], "x"], "pair"), ([[1, 1], [5]], "pair"), ([[1, 1], [1, 2, 3]], "pair"),
    ([[1, 1], ["a", 5]], "numbers"), ([[1, 1], [True, 5]], "numbers"),
    ([[1, 1], [float("nan"), 5]], "finite"), ([[1, 1], [float("inf"), 5]], "outside|finite"),
    ([[1, 1], [641, 5]], "outside"), ([[1, 1], [5, 481]], "outside"), ([[-1, 1], [5, 5]], "outside"),
    ([[10, 10], [10, 10]], "identical"), ([[10, 10], [11, 11]], "degenerate"),
    ([[10, 10], [10, 13]], "degenerate"),
])
def test_invalid_lines_rejected_with_clear_message(pts, msg):
    with pytest.raises(LineError, match=msg):
        validate_line(pts, 640, 480)


def test_unknown_frame_size_rejected():
    with pytest.raises(LineError, match="frame size"):
        validate_line([[1, 1], [50, 50]], 0, 480)


def test_line_and_config_construction_checks():
    with pytest.raises(LineError):
        Line(1, "x", (5.0, 5.0), (5.0, 5.0))
    with pytest.raises(LineError):
        Line(1, "x", (5.0, 5.0), (6.0, 5.0))                       # shorter than the minimum length
    for bad in ({"margin_px": -1}, {"margin_px": float("nan")}, {"margin_px": 201}, {"margin_px": True},
                {"highlight_frames": 0}, {"highlight_frames": 1.5}, {"highlight_frames": True}):
        with pytest.raises(LineError):
            LineMonitorConfig(**bad)
    with pytest.raises(LineError, match="unique"):
        LineMonitor([H, Line(1, "other", (0.0, 0.0), (10.0, 10.0))])


def test_signed_distance_and_normal_conventions():
    assert H.signed_distance((50, 150)) == pytest.approx(50)       # below: A side, positive
    assert H.signed_distance((50, 40)) == pytest.approx(-60)       # above: B side, negative
    assert V.signed_distance((60, 50)) == pytest.approx(40)        # left of a downward line: A side
    assert H.normal_towards_b() == pytest.approx((0.0, -1.0))      # B side is up on screen
    assert V.normal_towards_b() == pytest.approx((1.0, 0.0))
    nx, ny = D.normal_towards_b()
    assert D.signed_distance((50 + 10 * nx, 50 + 10 * ny)) < 0


# ---- geometry helpers --------------------------------------------------------------------------
def test_segment_helpers():
    assert segments_intersect((0, 0), (10, 10), (0, 10), (10, 0))
    assert not segments_intersect((0, 0), (4, 4), (0, 10), (10, 0))
    assert segments_intersect((0, 0), (5, 5), (5, 5), (9, 0))                      # touching end point
    assert segment_intersection_point((0, 0), (10, 10), (0, 10), (10, 0)) == pytest.approx((5, 5))
    assert segment_intersection_point((0, 0), (10, 0), (0, 5), (10, 5)) is None    # parallel
    assert segment_intersection_point((0, 0), (4, 4), (0, 10), (10, 0)) is None    # lines meet outside


# ---- crossing directions ---------------------------------------------------------------------------
@pytest.mark.parametrize("line,start,end,direction", [
    (H, (100, 150), (100, 50), A_TO_B), (H, (100, 50), (100, 150), B_TO_A),
    (V, (50, 100), (150, 100), A_TO_B), (V, (150, 100), (50, 100), B_TO_A),
    (D, (20, 80), (80, 20), A_TO_B), (D, (80, 20), (20, 80), B_TO_A),
])
def test_crossing_direction_for_horizontal_vertical_and_diagonal_lines(line, start, end, direction):
    m = mon(line)
    xs = np.linspace(start[0], end[0], 9)
    ys = np.linspace(start[1], end[1], 9)
    events = walk(m, list(zip(xs, ys)))
    assert [e.direction for e in events] == [direction]
    e = events[0]
    assert e.line_id == line.id and e.line_name == line.name and e.track_id == 1 and e.class_name == "person"
    assert e.type == "line_cross"
    assert abs(line.signed_distance(e.crossing_point)) < 1e-6                         # on the line
    assert line.signed_distance(e.from_point) * line.signed_distance(e.point) < 0       # opposite sides
    counts = m.counts()[line.id]
    assert counts["total"] == 1 and counts[direction] == 1


def test_crossing_point_and_frames_are_reported():
    m = mon()
    events = walk(m, [(80, 150), (120, 50)], start=7)
    e = events[0]
    assert e.crossing_point == pytest.approx((100.0, 100.0))
    assert (e.from_frame_index, e.frame_index, e.timestamp_s) == (7, 8, 0.8)
    assert e.from_point == (80.0, 150.0) and e.point == (120.0, 50.0)


def test_no_crossing_when_staying_on_one_side():
    m = mon()
    assert walk(m, [(x, 150) for x in range(0, 200, 20)]) == []
    assert walk(m, [(x, 40) for x in range(0, 200, 20)], tid=2, start=100) == []
    assert m.counts()[1]["total"] == 0


def test_movement_along_the_line_is_not_a_crossing():
    m = mon()
    assert walk(m, [(x, 100) for x in range(0, 200, 10)]) == []                  # exactly on the line
    assert walk(m, [(x, 102) for x in range(0, 200, 10)], tid=2, start=100) == []  # within the margin
    assert walk(m, [(x, 150) for x in range(10)] + [(x, 100) for x in range(10, 20)], tid=3, start=200) == []


def test_track_that_starts_on_the_line_has_no_side_until_it_moves_away():
    m = mon()
    assert walk(m, [(100, 100), (100, 100), (100, 60), (100, 40)]) == []            # appears on the line, leaves
    assert [e.direction for e in walk(m, [(100, 150), (100, 100), (100, 50)], tid=2, start=10)] == [A_TO_B]


def test_zero_margin_still_ignores_points_exactly_on_the_line():
    m = mon(margin=0)
    assert [e.direction for e in walk(m, [(100, 150), (100, 100), (100, 50)])] == [A_TO_B]
    assert walk(m, [(x, 100) for x in range(0, 200, 10)], tid=2, start=10) == []


def test_path_around_the_end_of_the_segment_is_not_a_crossing():
    seg = Line(1, "short", (50.0, 100.0), (150.0, 100.0))
    m = mon(seg)
    assert walk(m, [(10, 150), (10, 50)]) == []                     # passes left of the segment's end
    # state follows the object: it is now on the B side, so coming back across the segment is B -> A
    assert [e.direction for e in walk(m, [(100, 50), (100, 150)], start=2)] == [B_TO_A]


def test_touching_an_end_point_counts_as_meeting_the_line():
    seg = Line(1, "short", (50.0, 100.0), (150.0, 100.0))
    assert [e.direction for e in walk(mon(seg), [(50, 150), (50, 50)])] == [A_TO_B]
    assert walk(mon(seg), [(49, 150), (49, 50)]) == []              # one pixel outside the end


# ---- duplicate prevention / noise ----------------------------------------------------------------------
def test_one_crossing_is_counted_once_however_long_the_object_stays():
    m = mon()
    events = walk(m, [(100, 150)] + [(100, 50)] * 30)
    assert len(events) == 1 and m.counts()[1]["total"] == 1


def test_hovering_on_the_line_does_not_double_count():
    m = mon()
    path = [(100, 150), (100, 98), (100, 103), (100, 99), (100, 102), (100, 97), (100, 50)]
    assert [e.direction for e in walk(m, path)] == [A_TO_B]


def test_jitter_within_margin_after_crossing_is_ignored():
    m = mon()
    path = [(100, 150), (100, 60)] + [(100, 100 - d) for d in (6, 4.5, 6, 4.5, 6, 4.5)]
    assert len(walk(m, path)) == 1


def test_going_back_across_is_a_new_crossing_in_the_other_direction():
    m = mon()
    events = walk(m, [(100, 150), (100, 50), (100, 150), (100, 50)])
    assert [e.direction for e in events] == [A_TO_B, B_TO_A, A_TO_B]
    c = m.counts()[1]
    assert (c["total"], c[A_TO_B], c[B_TO_A]) == (3, 2, 1)


def test_repeated_calls_with_same_position_never_recount():
    m = mon()
    walk(m, [(100, 150), (100, 50)])
    for f in range(2, 20):
        assert m.update([obj(1, 100, 50)], frame_index=f, timestamp_s=f / 10).events == []


# ---- multiple tracks / lines ------------------------------------------------------------------------------
def test_multiple_tracks_are_independent():
    m = mon()
    out = []
    for f in range(8):
        y1 = 150 - 14 * f                       # track 1 goes A -> B
        y2 = 50 + 14 * f                        # track 2 goes B -> A
        out += m.update([obj(1, 60, y1), obj(2, 140, y2, "car"), obj(3, 100, 160)], frame_index=f,
                        timestamp_s=f / 10).events
    assert sorted((e.track_id, e.direction) for e in out) == [(1, A_TO_B), (2, B_TO_A)]
    snap = m.snapshot()["1"]
    assert (snap["total"], snap["a_to_b"], snap["b_to_a"]) == (2, 1, 1)
    assert snap["by_class"] == {"person": {"a_to_b": 1, "b_to_a": 0}, "car": {"a_to_b": 0, "b_to_a": 1}}


def test_several_lines_are_monitored_separately():
    m = mon(H, V)
    events = walk(m, [(50, 150), (150, 50)])                         # crosses both lines
    assert sorted((e.line_id, e.direction) for e in events) == [(1, A_TO_B), (2, A_TO_B)]
    assert m.counts() == {1: {"total": 1, A_TO_B: 1, B_TO_A: 0}, 2: {"total": 1, A_TO_B: 1, B_TO_A: 0}}


# ---- frame skipping and lost / ended tracks -----------------------------------------------------------------
def test_fast_object_jumping_across_between_processed_frames_is_caught():
    m = mon()
    events = walk(m, [(100, 190), (100, 10)], step=5)                 # frame_skip = 5, one big jump
    assert [(e.direction, e.from_frame_index, e.frame_index) for e in events] == [(A_TO_B, 0, 5)]


def test_frame_skip_gives_same_result_as_consecutive_frames():
    path = [(100, 150), (100, 130), (100, 108), (100, 80), (100, 60), (100, 40)]
    a = [(e.direction, e.line_id) for e in walk(mon(), path)]
    b = [(e.direction, e.line_id) for e in walk(mon(), path, step=3)]
    assert a == b == [(A_TO_B, 1)]


def test_crossing_is_found_when_a_lost_track_returns_on_the_other_side():
    m = mon()
    walk(m, [(100, 150), (100, 140)])
    for f in range(2, 12):                                           # tracker lost it: not reported
        assert m.update([], frame_index=f, timestamp_s=f / 10).events == []
    assert m.tracked_state_count() == 1                              # state kept for a lost track
    ev = m.update([obj(1, 100, 40)], frame_index=12, timestamp_s=1.2).events
    assert [e.direction for e in ev] == [A_TO_B] and ev[0].from_frame_index == 1


def test_ended_track_state_is_freed_and_no_event_is_invented():
    m = mon(H, V)
    walk(m, [(50, 150), (50, 140)])
    assert m.tracked_state_count() == 2
    up = m.update([], [1], frame_index=2, timestamp_s=0.2)
    assert up.events == [] and m.tracked_state_count() == 0
    assert m.update([], [1], frame_index=3, timestamp_s=0.3).events == []          # idempotent
    assert m.update([], [99], frame_index=4, timestamp_s=0.4).events == []         # unknown id is fine
    assert m.counts()[1]["total"] == 0


def test_counts_survive_track_ending():
    m = mon()
    walk(m, [(100, 150), (100, 50)])
    m.update([], [1], frame_index=2, timestamp_s=0.2)
    assert m.counts()[1]["total"] == 1 and m.snapshot()["1"]["total"] == 1


# ---- robustness ------------------------------------------------------------------------------------------------
def test_frame_order_enforced():
    m = mon()
    m.update([], frame_index=5, timestamp_s=0.5)
    for bad in (5, 4):
        with pytest.raises(LineError, match="increasing"):
            m.update([], frame_index=bad, timestamp_s=0)
    for bad in (-1, True, 1.5):
        with pytest.raises(LineError):
            m.update([], frame_index=bad, timestamp_s=0)
    m.update([], frame_index=6, timestamp_s=0.6)


def test_non_finite_position_is_ignored():
    m = mon()
    bad = obj(1, 100, 150)
    object.__setattr__(bad, "reference_point", (float("nan"), 150.0))
    assert m.update([bad], frame_index=0, timestamp_s=0).events == []
    assert m.tracked_state_count() == 0


def test_no_lines_and_no_tracks_are_fine():
    m = LineMonitor([])
    up = m.update([obj(1, 1, 1)], frame_index=0, timestamp_s=0)
    assert up.events == [] and up.counts == {} and m.snapshot() == {}
    assert mon().update([], frame_index=0, timestamp_s=0).events == []


# ---- highlights and serialisation ---------------------------------------------------------------------------------
def test_recent_crossings_are_highlighted_then_expire():
    m = mon(highlight=3)
    walk(m, [(100, 150), (100, 50)])
    up = m.update([obj(1, 100, 50)], frame_index=2, timestamp_s=0.2)
    assert 1 in up.recent and up.crossed_track_ids == {1: A_TO_B}
    up = m.update([obj(1, 100, 50)], frame_index=3, timestamp_s=0.3)
    assert 1 in up.recent
    up = m.update([obj(1, 100, 50)], frame_index=4, timestamp_s=0.4)
    assert up.recent == {} and up.crossed_track_ids == {}


def test_event_to_dict_is_json_friendly():
    import json
    e = walk(mon(), [(80, 150.123), (120, 50)])[0].to_dict()
    json.dumps(e)
    assert set(e) == {"type", "line_id", "line_name", "track_id", "class_name", "direction", "frame_index",
                      "timestamp_s", "from_frame_index", "from_point", "point", "crossing_point"}
    assert e["from_point"] == [80.0, 150.1]


# ---- drawing --------------------------------------------------------------------------------------------------------
def test_draw_lines_draws_line_arrow_and_label_and_flashes_on_crossing():
    base = np.zeros((240, 320, 3), np.uint8)
    line = Line(1, "gate", (40.0, 120.0), (280.0, 120.0))
    idle, flash = base.copy(), base.copy()
    draw_lines(idle, [line], {1: {"a_to_b": 2, "b_to_a": 1}})
    ev = walk(mon(line), [(100, 150), (100, 50)])[0]
    draw_lines(flash, [line], {1: {"a_to_b": 3, "b_to_a": 1}}, {1: ev})
    near = lambda px, color: np.abs(px.astype(int) - np.array(color)).max() <= 12  # noqa: E731
    col = lambda img, x: img[117:124, x].reshape(-1, 3)                              # noqa: E731
    assert any(near(px, LINE_COLOR) for px in col(idle, 200))                        # plain line is cyan
    assert not any(near(px, LINE_FLASH_COLOR) for px in col(idle, 200))
    assert any(near(px, LINE_FLASH_COLOR) for px in col(flash, 200))                 # flashing line is green
    assert not np.array_equal(idle, flash)
    assert idle[120, 5].sum() == 0                                           # nothing outside the line
    assert idle[135:225, 160].any()                                          # arrow / label region is drawn
    assert draw_lines(base.copy(), []).sum() == 0


def test_draw_tracks_marks_recent_crossing():
    t = obj(5, 60, 100)
    plain, hot = np.zeros((140, 160, 3), np.uint8), np.zeros((140, 160, 3), np.uint8)
    draw_tracks(plain, [t]); draw_tracks(hot, [t], crossed={5: A_TO_B})
    assert not np.array_equal(plain, hot)
    ref = np.zeros((140, 160, 3), np.uint8)
    draw_tracks(ref, [t], crossed={99: A_TO_B})
    assert np.array_equal(ref, plain)
