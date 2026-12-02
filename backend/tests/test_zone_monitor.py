"""Pure-logic tests for cv/zone_monitor.py (no model, no database)."""
from __future__ import annotations

import pytest

from cv.tracker import TrackedObject
from cv.zone_monitor import (
    ENTER, EXIT, Zone, ZoneError, ZoneMonitor, ZoneMonitorConfig, is_self_intersecting,
    point_in_polygon, polygon_area, validate_polygon,
)

SQUARE = [(100.0, 100.0), (200.0, 100.0), (200.0, 200.0), (100.0, 200.0)]


def obj(tid, x, y, cls="person", frame=0):
    return TrackedObject(
        track_id=tid, class_id=0, class_name=cls, frame_class_name=cls, confidence=0.9,
        bbox=(x - 5, y - 40, x + 5, y), center=(x, y - 20), reference_point=(float(x), float(y)),
        first_seen_frame=0, first_seen_s=0.0, last_seen_frame=frame, last_seen_s=frame / 10,
        frame_index=frame, timestamp_s=frame / 10, hits=1,
    )


def monitor(enter=3, exit_=3, zones=None):
    zs = zones if zones is not None else [Zone(1, "gate", tuple(SQUARE))]
    return ZoneMonitor(zs, ZoneMonitorConfig(enter, exit_))


def step(m, frame, tracks=(), ended=()):
    return m.update(list(tracks), ended, frame_index=frame, timestamp_s=frame / 10)


# ---- geometry ---------------------------------------------------------------------------
@pytest.mark.parametrize("pt,expected", [
    ((150, 150), True), ((50, 150), False), ((250, 150), False), ((150, 50), False), ((150, 250), False),
    ((100, 150), True), ((200, 200), True), ((100, 100), True),      # edge and vertex are inside
    ((200.001, 150), False),
])
def test_point_in_square(pt, expected):
    assert point_in_polygon(pt, SQUARE) is expected


def test_point_in_concave_polygon():
    L = [(0, 0), (100, 0), (100, 40), (40, 40), (40, 100), (0, 100)]
    assert point_in_polygon((20, 80), L) and point_in_polygon((80, 20), L)
    assert not point_in_polygon((80, 80), L)          # the notch of the L
    tri = [(0, 0), (100, 0), (50, 100)]
    assert point_in_polygon((50, 50), tri) and not point_in_polygon((5, 90), tri)


def test_area_and_winding_independent():
    assert polygon_area(SQUARE) == 10000
    assert polygon_area(list(reversed(SQUARE))) == 10000
    assert point_in_polygon((150, 150), list(reversed(SQUARE)))


def test_self_intersection_detection():
    assert is_self_intersecting([(0, 0), (10, 10), (10, 0), (0, 10)])      # bow tie
    assert not is_self_intersecting(SQUARE)
    assert not is_self_intersecting([(0, 0), (100, 0), (100, 40), (40, 40), (40, 100), (0, 100)])


# ---- validation ----------------------------------------------------------------------------
def test_valid_polygon_returned_as_float_tuples():
    out = validate_polygon([[100, 100], [200, 100], [150, 200]], 640, 480)
    assert out == [(100.0, 100.0), (200.0, 100.0), (150.0, 200.0)]


@pytest.mark.parametrize("pts,msg", [
    ([], "at least 3"),
    ([[0, 0], [10, 10]], "at least 3"),
    ("abc", "list"),
    ([[0, 0], [10, 10], "x"], "pair"),
    ([[0, 0], [10, 10], [5]], "pair"),
    ([[0, 0], [10, 10], ["a", 5]], "numbers"),
    ([[0, 0], [10, 10], [True, 5]], "numbers"),
    ([[0, 0], [10, 10], [float("nan"), 5]], "finite"),
    ([[0, 0], [10, 10], [float("inf"), 5]], "outside|finite"),
    ([[0, 0], [10, 10], [641, 5]], "outside"),
    ([[0, 0], [10, 10], [5, -1]], "outside"),
    ([[0, 0], [10, 10], [5, 481]], "outside"),
    ([[0, 0], [100, 100], [200, 200]], "degenerate"),            # collinear
    ([[0, 0], [0, 0], [100, 100]], "repeat"),
    ([[10, 10], [10.5, 10], [10, 10.5]], "degenerate"),          # tiny sliver
    ([[0, 0], [100, 100], [100, 0], [0, 100]], "crosses itself"),
    ([[i, 0] for i in range(101)], "at most"),
])
def test_invalid_polygons_rejected(pts, msg):
    with pytest.raises(ZoneError, match=msg):
        validate_polygon(pts, 640, 480)


def test_points_on_frame_border_are_allowed():
    assert validate_polygon([[0, 0], [640, 0], [640, 480], [0, 480]], 640, 480)


def test_config_validation():
    for bad in (0, -1, 1.5, True, 1001):
        with pytest.raises(ZoneError):
            ZoneMonitorConfig(enter_frames=bad)
    with pytest.raises(ZoneError):
        Zone(1, "x", ((0, 0), (1, 1)))
    with pytest.raises(ZoneError):
        ZoneMonitor([Zone(1, "a", tuple(SQUARE)), Zone(1, "b", tuple(SQUARE))])


# ---- enter / exit ------------------------------------------------------------------------------
def test_enter_after_debounce_then_exit_after_debounce():
    m = monitor()
    events = []
    xs = [50, 50, 150, 150, 150, 150, 150, 250, 250, 250]
    for f, x in enumerate(xs):
        events += step(m, f, [obj(7, x, 150, frame=f)]).events
    assert [(e.type, e.frame_index, e.since_frame_index) for e in events] == [(ENTER, 4, 2), (EXIT, 9, 7)]
    assert events[0].track_id == 7 and events[0].zone_name == "gate" and events[0].class_name == "person"
    assert events[0].reason == "debounced" and events[0].timestamp_s == 0.4
    assert m.occupancy() == {1: 0}
    snap = m.snapshot()["1"]
    assert (snap["entries"], snap["exits"], snap["max_occupancy"]) == (1, 1, 1)
    assert snap["entries_by_class"] == {"person": 1}


def test_boundary_flicker_produces_no_events():
    m = monitor()
    events = []
    # hovering on the edge: alternating in/out never reaches 3 consecutive
    for f in range(20):
        x = 150 if f % 2 else 250
        events += step(m, f, [obj(1, x, 150, frame=f)]).events
    assert events == []
    assert m.occupancy() == {1: 0}


def test_flicker_after_entering_does_not_exit():
    m = monitor()
    events = []
    for f in range(5):
        events += step(m, f, [obj(1, 150, 150, frame=f)]).events
    for f in range(5, 15):                       # one-frame excursions outside
        x = 250 if f % 3 == 0 else 150
        events += step(m, f, [obj(1, x, 150, frame=f)]).events
    assert [e.type for e in events] == [ENTER]
    assert m.occupancy() == {1: 1}


def test_debounce_of_one_reacts_immediately():
    m = monitor(1, 1)
    assert [e.type for e in step(m, 0, [obj(1, 150, 150)]).events] == [ENTER]
    assert [e.type for e in step(m, 1, [obj(1, 50, 150, frame=1)]).events] == [EXIT]


def test_track_first_seen_inside_still_needs_debounce():
    m = monitor()
    assert step(m, 0, [obj(1, 150, 150)]).events == []
    assert step(m, 1, [obj(1, 150, 150, frame=1)]).events == []
    assert [e.type for e in step(m, 2, [obj(1, 150, 150, frame=2)]).events] == [ENTER]


def test_track_missing_keeps_state_and_ended_track_exits():
    m = monitor()
    for f in range(3):
        step(m, f, [obj(1, 150, 150, frame=f)])
    assert m.occupancy() == {1: 1}
    for f in range(3, 10):                        # lost by the tracker for a while: no events, not counted as visible
        up = step(m, f)
        assert up.events == [] and up.occupancy == {1: 0}
        assert m.open_stays() == [(1, 1)]         # but the stay is still open until the track ends
    up = step(m, 10, ended=[1])
    assert [(e.type, e.reason, e.since_frame_index) for e in up.events] == [(EXIT, "track_ended", 2)]
    assert up.occupancy == {1: 0}
    assert step(m, 11, ended=[1]).events == []     # idempotent
    assert m.open_stays() == []


def test_ended_track_that_was_outside_emits_nothing():
    m = monitor()
    step(m, 0, [obj(1, 50, 50)])
    assert step(m, 1, ended=[1]).events == []


def test_multiple_tracks_and_occupancy_by_zone():
    z2 = Zone(2, "fence", ((300.0, 100.0), (400.0, 100.0), (400.0, 200.0), (300.0, 200.0)))
    m = monitor(zones=[Zone(1, "gate", tuple(SQUARE)), z2])
    last = None
    for f in range(4):
        last = step(m, f, [obj(1, 150, 150, frame=f), obj(2, 160, 160, "car", f), obj(3, 350, 150, frame=f),
                           obj(4, 10, 10, frame=f)])
    assert last.occupancy == {1: 2, 2: 1}
    assert last.inside_track_ids == {1: frozenset({1, 2}), 2: frozenset({3})}
    assert last.highlighted_track_ids == frozenset({1, 2, 3})
    snap = m.snapshot()
    assert snap["1"]["entries_by_class"] == {"person": 1, "car": 1} and snap["2"]["entries"] == 1
    assert snap["1"]["max_occupancy"] == 2
    assert m.open_stays() == [(1, 1), (1, 2), (2, 3)]


def test_reentry_counts_a_second_entry():
    m = monitor(1, 1)
    types = []
    for f, x in enumerate([150, 250, 150, 250]):
        types += [e.type for e in step(m, f, [obj(1, x, 150, frame=f)]).events]
    assert types == [ENTER, EXIT, ENTER, EXIT]
    assert m.snapshot()["1"]["entries"] == 2


def test_overlapping_zones_report_both():
    inner = Zone(2, "inner", ((120.0, 120.0), (180.0, 120.0), (180.0, 180.0), (120.0, 180.0)))
    m = monitor(1, 1, zones=[Zone(1, "outer", tuple(SQUARE)), inner])
    up = step(m, 0, [obj(1, 150, 150)])
    assert sorted(e.zone_id for e in up.events) == [1, 2]


def test_no_zones_and_empty_tracks_are_fine():
    m = ZoneMonitor([])
    up = step(m, 0, [obj(1, 1, 1)])
    assert up.events == [] and up.occupancy == {} and up.highlighted_track_ids == frozenset()
    assert monitor().snapshot()["1"]["occupancy"] == 0


def test_frame_order_enforced():
    m = monitor()
    step(m, 5)
    for bad in (5, 4):
        with pytest.raises(ZoneError, match="increasing"):
            step(m, bad)
    with pytest.raises(ZoneError):
        m.update([], frame_index=-1, timestamp_s=0)
    step(m, 6)


def test_track_with_non_finite_position_is_ignored():
    m = monitor(1, 1)
    bad = obj(1, 150, 150)
    object.__setattr__(bad, "reference_point", (float("nan"), 150.0))
    assert step(m, 0, [bad]).events == []
    assert m.occupancy() == {1: 0}


def test_point_in_polygon_agrees_with_opencv_on_random_points():
    import cv2
    import numpy as np
    rng = np.random.default_rng(7)
    poly = [(10.5, 20.0), (300.0, 40.0), (250.5, 200.0), (150.0, 90.0), (20.0, 220.0)]     # concave
    cnt = np.array(poly, dtype=np.float32).reshape(-1, 1, 2)
    for x, y in rng.uniform(0, 320, size=(2000, 2)):
        expected = cv2.pointPolygonTest(cnt, (float(x), float(y)), False) >= 0
        assert point_in_polygon((float(x), float(y)), poly) == expected
