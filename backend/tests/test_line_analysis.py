"""Line crossing through AnalysisManager/API: real ByteTrack + real LineMonitor, scripted detections."""
from __future__ import annotations

import json

import numpy as np
import pytest
from sqlalchemy import create_engine, inspect, text

from app.database.session import Base, add_missing_columns
from cv.line_monitor import LineError
from tests.test_analysis_api import upload, wait_for_status
from tests.test_tracker import SequenceDetector
from tests.test_zone_analysis import _decode, setup_zone, walker

VLINE = [[30, 0], [30, 48]]     # vertical line at x=30: A side = left, so left -> right is A -> B


def setup_line(client, vid, points=VLINE, name="gate", **kw):
    r = client.post(f"/api/videos/{vid['id']}/lines", json={"name": name, "points": points, **kw})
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
    manager._backend.detector = SequenceDetector(walker())     # walker: x = 5 .. 52.5 at 2.5 px/frame, feet y=40
    return client, manager, upload(client, video_file)


def test_crossing_is_reported_with_direction_and_counts(env):
    client, manager, vid = env
    line = setup_line(client, vid)
    final = run(client, manager, vid)
    assert final["status"] == "completed" and final["line_monitoring"] is True
    assert final["lines_used"] == [{"id": line["id"], "name": "gate", "points": [[30.0, 0.0], [30.0, 48.0]]}]
    stats = final["line_stats"][str(line["id"])]
    assert (stats["total"], stats["a_to_b"], stats["b_to_a"]) == (1, 1, 0)
    assert stats["by_class"] == {"person": {"a_to_b": 1, "b_to_a": 0}}
    assert final["line_event_count"] == 1

    body = client.get(f"/api/analyses/{final['id']}/line-events").json()
    assert body["total"] == 1 and body["stored"] == 1 and body["line_monitoring"] is True
    e = body["events"][0]
    assert e["type"] == "line_cross" and e["line_id"] == line["id"] and e["line_name"] == "gate"
    assert e["direction"] == "a_to_b" and e["class_name"] == "person"
    # x=35 is the first position more than the 4 px margin right of the line; frame 8 (x=25) was the last confirmed one
    assert (e["frame_index"], e["from_frame_index"]) == (12, 8)
    assert e["timestamp_s"] == pytest.approx(1.2)
    assert e["crossing_point"] == [30.0, 40.0] and e["from_point"] == [25.0, 40.0] and e["point"] == [35.0, 40.0]


def test_reversed_line_counts_b_to_a(env):
    client, manager, vid = env
    line = setup_line(client, vid, points=[[30, 48], [30, 0]])              # A and B swapped
    final = run(client, manager, vid)
    s = final["line_stats"][str(line["id"])]
    assert (s["a_to_b"], s["b_to_a"]) == (0, 1)
    assert client.get(f"/api/analyses/{final['id']}/line-events").json()["events"][0]["direction"] == "b_to_a"


def test_results_file_has_per_frame_line_data(env):
    client, manager, vid = env
    line = setup_line(client, vid)
    final = run(client, manager, vid)
    rows = [json.loads(l) for l in client.get(f"/api/analyses/{final['id']}/results").text.splitlines()]
    assert len(rows) == 20 and all("line_events" in r and "line_counts" in r for r in rows)
    lid = str(line["id"])
    assert [r["line_counts"][lid]["total"] for r in rows] == [0] * 12 + [1] * 8
    assert rows[12]["line_events"][0]["direction"] == "a_to_b"
    assert sum(len(r["line_events"]) for r in rows) == 1


def test_frame_skip_still_detects_the_crossing(env):
    client, manager, vid = env
    setup_line(client, vid)
    from cv.detector import Detection
    # the detector is called once per PROCESSED frame (every 2nd frame), so the walker moves 5 px per call
    manager._backend.detector = SequenceDetector(
        [[Detection(0, "person", 0.9, (5 + 5.0 * n - 5, 10.0, 5 + 5.0 * n + 5, 40.0))] for n in range(10)])
    final = run(client, manager, vid, {"frame_skip": 2})
    body = client.get(f"/api/analyses/{final['id']}/line-events").json()
    assert body["total"] == 1 and body["events"][0]["direction"] == "a_to_b"
    assert body["events"][0]["from_frame_index"] == 8 and body["events"][0]["frame_index"] == 12


def test_lines_and_zones_work_together(env):
    client, manager, vid = env
    line = setup_line(client, vid)
    zone = setup_zone(client, vid)                                           # x 25..45 box, same as the M5 tests
    final = run(client, manager, vid)
    assert final["zone_monitoring"] and final["line_monitoring"]
    assert final["zone_stats"][str(zone["id"])]["entries"] == 1 and final["zone_stats"][str(zone["id"])]["exits"] == 1
    assert final["line_stats"][str(line["id"])]["total"] == 1
    rows = [json.loads(l) for l in client.get(f"/api/analyses/{final['id']}/results").text.splitlines()]
    assert sum(len(r["zone_events"]) for r in rows) == 2 and sum(len(r["line_events"]) for r in rows) == 1


def test_object_that_never_crosses_gives_no_events(env):
    client, manager, vid = env
    setup_line(client, vid, points=[[60, 0], [60, 48]])                      # walker stops at x=52.5
    final = run(client, manager, vid)
    assert final["line_monitoring"] is True and final["line_event_count"] == 0
    assert client.get(f"/api/analyses/{final['id']}/line-events").json()["events"] == []


def test_line_event_storage_is_capped_but_counts_are_true(env, monkeypatch):
    client, manager, vid = env
    setup_line(client, vid)
    setup_line(client, vid, points=[[40, 0], [40, 48]], name="second")
    monkeypatch.setattr(manager._settings, "max_stored_line_events", 1)
    final = run(client, manager, vid)
    body = client.get(f"/api/analyses/{final['id']}/line-events").json()
    assert body["total"] == 2 and body["stored"] == 1 and len(body["events"]) == 1


def test_disabled_line_and_no_lines_are_not_monitored(env):
    client, manager, vid = env
    final = run(client, manager, vid)
    assert final["line_monitoring"] is False and final["line_stats"] == {} and final["line_event_count"] == 0
    rows = [json.loads(l) for l in client.get(f"/api/analyses/{final['id']}/results").text.splitlines()]
    assert "line_events" not in rows[0]
    setup_line(client, vid, enabled=False)
    manager._backend.detector = SequenceDetector(walker())
    assert run(client, manager, vid)["line_monitoring"] is False


def test_line_monitoring_needs_tracking(env):
    client, manager, vid = env
    setup_line(client, vid)
    final = run(client, manager, vid, {"tracking": False})
    assert final["tracking_enabled"] is False and final["line_monitoring"] is False and final["line_stats"] == {}


def test_lines_are_snapshotted_at_start(env):
    client, manager, vid = env
    line = setup_line(client, vid)
    final = run(client, manager, vid)
    client.put(f"/api/lines/{line['id']}", json={"name": "moved", "points": [[1, 1], [9, 9]]})
    client.delete(f"/api/lines/{line['id']}")
    again = client.get(f"/api/analyses/{final['id']}").json()
    assert again["lines_used"][0]["name"] == "gate" and again["lines_used"][0]["points"][0] == [30.0, 0.0]
    assert again["line_stats"][str(line["id"])]["total"] == 1


def test_line_monitor_failure_fails_the_analysis(env, monkeypatch):
    client, manager, vid = env
    setup_line(client, vid)

    def boom(self, *a, **k):
        raise LineError("scripted line failure")

    monkeypatch.setattr("cv.line_monitor.LineMonitor.update", boom)
    started = client.post(f"/api/videos/{vid['id']}/analyses", json={}).json()
    manager.wait(started["id"], timeout=10)
    final = wait_for_status(client, started["id"], "failed")
    assert final["status"] == "failed" and "scripted line failure" in final["error"] and not final["has_output"]


def test_output_video_shows_the_line_overlay(env):
    client, manager, vid = env
    base_run = run(client, manager, vid)                    # baseline: no lines yet
    setup_line(client, vid)
    manager._backend.detector = SequenceDetector(walker())
    lined = run(client, manager, vid)
    base, drawn = _decode(client, manager, base_run["id"]), _decode(client, manager, lined["id"])
    assert len(base) == len(drawn) == 20
    # frame 2: the walker is far from x=30, so the vertical line is the only difference in that column strip
    diff_line = np.abs(base[2][2:46, 28:33].astype(int) - drawn[2][2:46, 28:33].astype(int)).mean()
    diff_far = np.abs(base[2][2:46, 55:62].astype(int) - drawn[2][2:46, 55:62].astype(int)).mean()
    assert diff_line > 5 and diff_line > diff_far


def test_zone_only_and_tracking_only_analyses_are_unchanged(env):
    client, manager, vid = env
    zone = setup_zone(client, vid)
    final = run(client, manager, vid)
    assert final["line_monitoring"] is False and final["zone_stats"][str(zone["id"])]["entries"] == 1


# ---- DB upgrade ---------------------------------------------------------------------------------
def test_m5_database_is_upgraded_with_line_columns_and_table():
    engine = create_engine("sqlite://")
    import app.models  # noqa: F401
    with engine.begin() as c:
        c.execute(text("CREATE TABLE videos (id INTEGER PRIMARY KEY)"))
        c.execute(text("CREATE TABLE analyses (id INTEGER PRIMARY KEY, video_id INTEGER, status VARCHAR(12), "
                       "confidence FLOAT, iou FLOAT, imgsz INTEGER, frame_skip INTEGER)"))
        c.execute(text("INSERT INTO analyses VALUES (1, 1, 'completed', 0.3, 0.5, 640, 1)"))
    Base.metadata.create_all(engine)
    assert "lines" in inspect(engine).get_table_names()
    added = add_missing_columns(engine)
    assert {"analyses.line_monitoring", "analyses.lines_used", "analyses.line_events"} <= set(added)
    with engine.connect() as c:
        row = c.execute(text("SELECT line_monitoring, line_event_count, lines_used FROM analyses")).one()
    assert tuple(row) == (0, 0, "[]")


def test_settings_validation_for_line_config(monkeypatch):
    from app.core.config import Settings
    s = Settings(_env_file=None)
    assert s.line_config.margin_px == 4.0 and s.line_config.highlight_frames == 10
    for env_name, val in (("LINE_MARGIN_PX", "-1"), ("LINE_HIGHLIGHT_FRAMES", "0"), ("MAX_LINES_PER_VIDEO", "0")):
        monkeypatch.setenv(env_name, val)
        with pytest.raises(ValueError):
            Settings(_env_file=None)
        monkeypatch.delenv(env_name)
