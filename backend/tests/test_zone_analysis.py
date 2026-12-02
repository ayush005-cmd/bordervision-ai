"""Zone monitoring through AnalysisManager/API: real ByteTrack + real ZoneMonitor, scripted detections."""
from __future__ import annotations

import json

import cv2
import numpy as np
import pytest
from sqlalchemy import create_engine, inspect, text

from app.core.config import get_settings
from app.database.session import Base, add_missing_columns
from cv.annotate import draw_tracks, draw_zones
from cv.detector import Detection
from cv.tracker import TrackedObject
from cv.zone_monitor import Zone, ZoneError
from tests.test_analysis_api import upload, wait_for_status
from tests.test_tracker import SequenceDetector

ZONE = [[25, 0], [45, 0], [45, 48], [25, 48]]


def walker(n=20):
    """One person walking left to right at 2.5 px/frame: x = 5 .. 52.5, feet at y=40."""
    return [[Detection(0, "person", 0.9, (5 + 2.5 * i - 5, 10.0, 5 + 2.5 * i + 5, 40.0))] for i in range(n)]


def setup_zone(client, vid, points=ZONE, **kw):
    r = client.post(f"/api/videos/{vid['id']}/zones", json={"name": "gate", "points": points, **kw})
    assert r.status_code == 201, r.text
    return r.json()


def run(client, manager, vid, body=None):
    started = client.post(f"/api/videos/{vid['id']}/analyses", json=body or {})
    assert started.status_code == 201, started.text
    manager.wait(started.json()["id"], timeout=10)
    return wait_for_status(client, started.json()["id"], "completed")


@pytest.fixture()
def env(analysis_client, video_file):
    client, manager = analysis_client
    manager._backend.detector = SequenceDetector(walker())
    return client, manager, upload(client, video_file)


def test_enter_and_exit_events_with_occupancy(env):
    client, manager, vid = env
    zone = setup_zone(client, vid)
    final = run(client, manager, vid)
    assert final["status"] == "completed" and final["zone_monitoring"] is True
    assert final["zones_used"] == [{"id": zone["id"], "name": "gate", "points": [[25.0, 0.0], [45.0, 0.0], [45.0, 48.0], [25.0, 48.0]]}]
    stats = final["zone_stats"][str(zone["id"])]
    assert stats["entries"] == 1 and stats["exits"] == 1 and stats["occupancy"] == 0
    assert stats["max_occupancy"] == 1 and stats["entries_by_class"] == {"person": 1}
    assert final["zone_event_count"] == 2

    body = client.get(f"/api/analyses/{final['id']}/zone-events").json()
    assert body["total"] == 2 and body["stored"] == 2 and body["zone_monitoring"] is True
    enter, exit_ = body["events"]
    # x reaches 25 at frame 8; 3 consecutive inside frames confirm ENTER at frame 10
    assert (enter["type"], enter["frame_index"], enter["since_frame_index"]) == ("enter", 10, 8)
    # x leaves 45 at frame 17 (47.5); EXIT confirmed at frame 19
    assert (exit_["type"], exit_["frame_index"], exit_["since_frame_index"]) == ("exit", 19, 17)
    assert enter["zone_id"] == zone["id"] and enter["track_id"] == exit_["track_id"] and enter["class_name"] == "person"
    assert enter["timestamp_s"] == pytest.approx(1.0)


def test_results_file_has_per_frame_zone_data(env):
    client, manager, vid = env
    zone = setup_zone(client, vid)
    final = run(client, manager, vid)
    rows = [json.loads(l) for l in client.get(f"/api/analyses/{final['id']}/results").text.splitlines()]
    assert len(rows) == 20 and all("zone_occupancy" in r and "zone_events" in r for r in rows)
    zid = str(zone["id"])
    assert [r["zone_occupancy"][zid] for r in rows] == [0] * 10 + [1] * 9 + [0]
    assert rows[10]["zone_events"][0]["type"] == "enter"
    assert rows[12]["tracks"][0]["zone_ids"] == [zone["id"]] and rows[2]["tracks"][0]["zone_ids"] == []
    assert sum(len(r["zone_events"]) for r in rows) == 2


def _decode(client, manager, aid):
    f = manager._settings.analysis_path / f"_tmp_{aid}.mp4"
    f.write_bytes(client.get(f"/api/analyses/{aid}/output").content)
    cap, out = cv2.VideoCapture(str(f)), []
    while True:
        ok, im = cap.read()
        if not ok:
            break
        out.append(im)
    cap.release()
    f.unlink()
    return out


def test_output_video_shows_zone_overlay(env):
    client, manager, vid = env
    with_zone = run(client, manager, vid)                    # no zones yet: baseline
    setup_zone(client, vid)
    manager._backend.detector = SequenceDetector(walker())
    zoned = run(client, manager, vid)
    base, z = _decode(client, manager, with_zone["id"]), _decode(client, manager, zoned["id"])
    assert len(base) == len(z) == 20
    # frame 2: the walker is far left of the zone; the zone area (x 25..45) is only tinted in the zoned video
    diff = np.abs(base[2][5:45, 28:44].astype(int) - z[2][5:45, 28:44].astype(int)).mean()
    assert diff > 5
    assert np.abs(base[2][5:45, 0:20].astype(int) - z[2][5:45, 0:20].astype(int)).mean() < diff   # left of zone ~unchanged


def test_zone_event_storage_is_capped_but_counts_are_true(env, monkeypatch):
    client, manager, vid = env
    setup_zone(client, vid)
    monkeypatch.setattr(manager._settings, "max_stored_zone_events", 1)
    final = run(client, manager, vid)
    body = client.get(f"/api/analyses/{final['id']}/zone-events").json()
    assert body["total"] == 2 and body["stored"] == 1 and len(body["events"]) == 1


def test_disabled_zone_and_no_zones_are_not_monitored(env):
    client, manager, vid = env
    final = run(client, manager, vid)
    assert final["zone_monitoring"] is False and final["zone_stats"] == {} and final["zone_event_count"] == 0
    rows = [json.loads(l) for l in client.get(f"/api/analyses/{final['id']}/results").text.splitlines()]
    assert "zone_events" not in rows[0]
    setup_zone(client, vid, enabled=False)
    manager._backend.detector = SequenceDetector(walker())
    assert run(client, manager, vid)["zone_monitoring"] is False


def test_zone_monitoring_needs_tracking(env):
    client, manager, vid = env
    setup_zone(client, vid)
    final = run(client, manager, vid, {"tracking": False})
    assert final["tracking_enabled"] is False and final["zone_monitoring"] is False and final["zone_stats"] == {}


def test_zones_are_snapshotted_at_start(env):
    client, manager, vid = env
    zone = setup_zone(client, vid)
    final = run(client, manager, vid)
    client.put(f"/api/zones/{zone['id']}", json={"name": "moved", "points": [[1, 1], [5, 1], [5, 5]]})
    client.delete(f"/api/zones/{zone['id']}")
    again = client.get(f"/api/analyses/{final['id']}").json()
    assert again["zones_used"][0]["name"] == "gate" and again["zones_used"][0]["points"][0] == [25.0, 0.0]
    assert again["zone_stats"][str(zone["id"])]["entries"] == 1


def test_multiple_zones_each_report(env):
    client, manager, vid = env
    a = setup_zone(client, vid)
    b = setup_zone(client, vid, points=[[0, 0], [12, 0], [12, 48], [0, 48]])      # left strip: walker starts there
    final = run(client, manager, vid)
    assert final["zone_stats"][str(a["id"])]["entries"] == 1
    assert final["zone_stats"][str(b["id"])]["entries"] == 1 and final["zone_stats"][str(b["id"])]["exits"] == 1
    assert final["zone_event_count"] == 4


def test_object_that_never_enters_gives_no_events(env):
    client, manager, vid = env
    setup_zone(client, vid, points=[[50, 0], [63, 0], [63, 10], [50, 10]])          # above the walker's feet line
    final = run(client, manager, vid)
    assert final["zone_monitoring"] is True and final["zone_event_count"] == 0


def test_zone_monitor_failure_fails_the_analysis(env, monkeypatch):
    client, manager, vid = env
    setup_zone(client, vid)

    def boom(self, *a, **k):
        raise ZoneError("scripted zone failure")

    monkeypatch.setattr("cv.zone_monitor.ZoneMonitor.update", boom)
    started = client.post(f"/api/videos/{vid['id']}/analyses", json={}).json()
    manager.wait(started["id"], timeout=10)
    final = wait_for_status(client, started["id"], "failed")
    assert final["status"] == "failed" and "scripted zone failure" in final["error"] and not final["has_output"]


def test_tracking_only_analysis_unchanged_when_video_has_no_zones(env):
    client, manager, vid = env
    final = run(client, manager, vid)
    assert final["tracking_enabled"] and final["total_tracks"] == 1 and final["zones_used"] == []


# ---- annotation ---------------------------------------------------------------------------------
def _track(tid, x, y):
    return TrackedObject(tid, 0, "person", "person", 0.9, (x - 8, y - 30, x + 8, y), (x, y - 15), (x, y),
                         0, 0.0, 1, 0.1, 1, 0.1, 2)


def test_draw_zones_tints_polygon_and_colours_by_occupancy():
    zone = Zone(1, "gate", ((20.0, 20.0), (120.0, 20.0), (120.0, 100.0), (20.0, 100.0)))
    idle = np.full((140, 160, 3), 100, np.uint8)
    busy = idle.copy()
    draw_zones(idle, [zone], {1: 0}); draw_zones(busy, [zone], {1: 2})
    assert not np.array_equal(idle[60, 70], np.array([100, 100, 100]))          # tinted inside
    assert np.array_equal(idle[130, 10], np.array([100, 100, 100]))             # untouched outside
    assert not np.array_equal(idle[60, 70], busy[60, 70])                       # colour differs by occupancy
    assert busy[60, 70][2] > busy[60, 70][0]                                    # red channel dominates when busy
    assert draw_zones(idle.copy(), []).shape == idle.shape


def test_draw_tracks_highlights_tracks_inside_zone():
    t = _track(5, 60, 100)
    plain, hot = np.zeros((140, 160, 3), np.uint8), np.zeros((140, 160, 3), np.uint8)
    draw_tracks(plain, [t]); draw_tracks(hot, [t], highlighted={5})
    assert not np.array_equal(plain, hot)
    assert tuple(hot[70, 52]) == (40, 40, 235)                                   # red box edge at left side
    ref = np.zeros((140, 160, 3), np.uint8)
    draw_tracks(ref, [t], highlighted={99})
    assert np.array_equal(ref, plain)                                            # other ids: no highlight


# ---- DB upgrade ---------------------------------------------------------------------------------
def test_m4_database_is_upgraded_with_zone_columns_and_table():
    engine = create_engine("sqlite://")
    import app.models  # noqa: F401
    with engine.begin() as c:
        c.execute(text("CREATE TABLE videos (id INTEGER PRIMARY KEY)"))
        c.execute(text("CREATE TABLE analyses (id INTEGER PRIMARY KEY, video_id INTEGER, status VARCHAR(12), "
                       "confidence FLOAT, iou FLOAT, imgsz INTEGER, frame_skip INTEGER)"))
        c.execute(text("INSERT INTO analyses VALUES (1, 1, 'completed', 0.3, 0.5, 640, 1)"))
    Base.metadata.create_all(engine)                      # what init_db does first: creates the new zones table
    assert "zones" in inspect(engine).get_table_names()
    added = add_missing_columns(engine)
    assert {"analyses.zone_monitoring", "analyses.zones_used", "analyses.zone_events"} <= set(added)
    with engine.connect() as c:
        row = c.execute(text("SELECT zone_monitoring, zone_event_count, zones_used FROM analyses")).one()
    assert tuple(row) == (0, 0, "[]")
