"""Milestone 4 through the existing AnalysisManager/API (fake detector, REAL ByteTrack)."""
from __future__ import annotations

import json
import logging

import pytest
from sqlalchemy import create_engine, inspect, text

from app.core.config import Settings
from app.database.session import Base, add_missing_columns
from app.services.errors import ServiceError
from cv.detector import Detection
from cv.tracker import TrackerConfig, TrackerError
from tests.fakes import ScriptedDetector
from tests.test_analysis_api import upload, wait_for_status


def run_job(client, manager, video_file, body=None):
    video = upload(client, video_file)
    started = client.post(f"/api/videos/{video['id']}/analyses", json=body or {})
    assert started.status_code == 201, started.text
    aid = started.json()["id"]
    manager.wait(aid, timeout=10)
    return wait_for_status(client, aid, "completed") if started.json() else None, aid


def test_tracking_job_reports_tracks_and_output(analysis_client, video_file):
    client, manager = analysis_client
    manager._backend.detector = ScriptedDetector(per_frame=[
        Detection(0, "person", 0.9, (5.0, 5.0, 30.0, 40.0)),
        Detection(2, "car", 0.8, (100.0, 20.0, 180.0, 60.0)),
    ])
    final, aid = run_job(client, manager, video_file)
    assert final["status"] == "completed"
    assert final["tracking_enabled"] is True and final["tracker_name"] == "bytetrack"
    assert final["total_tracks"] == 2 and final["active_tracks"] == 2 and final["max_active_tracks"] == 2
    assert final["track_counts"] == {"person": 1, "car": 1}
    assert final["counts"] == {"person": 20, "car": 20}        # per-frame detections unchanged
    assert final["avg_tracking_ms"] is not None and final["fps"] > 0
    assert final["has_output"]
    out = client.get(f"/api/analyses/{aid}/output")
    assert out.status_code == 200 and len(out.content) > 0

    lines = [json.loads(l) for l in client.get(f"/api/analyses/{aid}/results").text.splitlines()]
    assert len(lines) == 20 and all("tracks" in l for l in lines)
    ids = {t["track_id"] for l in lines for t in l["tracks"]}
    assert ids == {1, 2}                                         # real IDs from ByteTrack
    assert lines[-1]["tracks"][0]["first_seen_frame"] == 0


def test_tracking_can_be_disabled_per_request_and_matches_m3(analysis_client, video_file):
    client, manager = analysis_client
    final, aid = run_job(client, manager, video_file, {"tracking": False})
    assert final["tracking_enabled"] is False and final["tracker_name"] is None
    assert final["total_tracks"] == 0 and final["track_counts"] == {}
    assert final["counts"] == {"person": 20}
    line = json.loads(client.get(f"/api/analyses/{aid}/results").text.splitlines()[0])
    assert "tracks" not in line


def test_default_follows_settings(analysis_client, video_file):
    from app.core.config import get_settings
    client, manager = analysis_client
    off = Settings(_env_file=None, tracking_enabled=False, analysis_directory=str(manager._settings.analysis_path),
                   upload_directory=str(manager._settings.upload_path))
    client.app.dependency_overrides[get_settings] = lambda: off
    final, _ = run_job(client, manager, video_file)
    assert final["tracking_enabled"] is False
    final, _ = run_job(client, manager, video_file, {"tracking": True})
    assert final["tracking_enabled"] is True


def test_empty_detections_complete_with_zero_tracks(analysis_client, video_file):
    client, manager = analysis_client
    manager._backend.detector = ScriptedDetector(per_frame=[])
    final, _ = run_job(client, manager, video_file)
    assert final["status"] == "completed" and final["total_tracks"] == 0 and final["has_output"]


def test_tracker_failure_fails_analysis_and_logs(analysis_client, video_file, caplog):
    client, manager = analysis_client

    class Boom:
        name = "bytetrack"
        def __init__(self, config):
            from cv.tracker import TrackRegistry, TrackerStats
            self.config, self.registry, self.stats = config, TrackRegistry(), TrackerStats()
        def update(self, *a, **k):
            raise TrackerError("scripted tracker failure", frame_index=3)
        def reset(self):
            pass

    manager._tracker_factory = Boom
    video = upload(client, video_file)
    with caplog.at_level(logging.ERROR):
        started = client.post(f"/api/videos/{video['id']}/analyses").json()
        manager.wait(started["id"], timeout=10)
    final = wait_for_status(client, started["id"], "failed")
    assert final["status"] == "failed" and "scripted tracker failure" in final["error"]
    assert not final["has_output"]
    rec = [r for r in caplog.records if getattr(r, "event", "") == "tracker_failed"]
    assert rec and rec[0].fields["frame_index"] == 3


def test_tracker_unavailable_gives_503(analysis_client, video_file):
    client, manager = analysis_client

    def unavailable(_cfg):
        raise TrackerError("lap missing")

    manager._tracker_factory = unavailable
    video = upload(client, video_file)
    r = client.post(f"/api/videos/{video['id']}/analyses", json={})
    assert r.status_code == 503 and "unavailable" in r.json()["detail"].lower()
    assert client.post(f"/api/videos/{video['id']}/analyses", json={"tracking": False}).status_code == 201


def test_stop_keeps_tracking_stats(analysis_client, video_file):
    import threading
    client, manager = analysis_client
    gate, reached = threading.Event(), threading.Event()
    manager._backend.detector = ScriptedDetector(gate=gate, gate_after=6, reached_gate=reached)
    video = upload(client, video_file)
    started = client.post(f"/api/videos/{video['id']}/analyses", json={}).json()
    assert reached.wait(5)
    assert client.post(f"/api/analyses/{started['id']}/stop").status_code == 200
    gate.set()
    manager.wait(started["id"], timeout=10)
    final = wait_for_status(client, started["id"], "stopped")
    assert final["status"] == "stopped" and final["total_tracks"] == 1 and final["has_output"]


def test_invalid_tracking_field_rejected(analysis_client, video_file):
    client, _ = analysis_client
    video = upload(client, video_file)
    assert client.post(f"/api/videos/{video['id']}/analyses", json={"tracking": "maybe"}).status_code == 422


# ---- settings -----------------------------------------------------------------------------
def test_settings_defaults_come_from_tracker_config():
    s = Settings(_env_file=None)
    assert s.tracker_config == TrackerConfig()


@pytest.mark.parametrize("env", [{"TRACK_BUFFER": "0"}, {"TRACK_LOW_THRESH": "0.9"}, {"LOG_FORMAT": "xml"}])
def test_invalid_tracking_settings_fail_at_startup(monkeypatch, env):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    with pytest.raises(ValueError):
        Settings(_env_file=None)


# ---- DB upgrade from an M3 database ------------------------------------------------------------
def test_m3_database_is_upgraded_in_place():
    engine = create_engine("sqlite://")
    import app.models  # noqa: F401
    with engine.begin() as c:
        c.execute(text("CREATE TABLE videos (id INTEGER PRIMARY KEY)"))
        c.execute(text(
            "CREATE TABLE analyses (id INTEGER PRIMARY KEY, video_id INTEGER, status VARCHAR(12), "
            "confidence FLOAT, iou FLOAT, imgsz INTEGER, frame_skip INTEGER)"))
        c.execute(text("INSERT INTO analyses VALUES (1, 1, 'completed', 0.3, 0.5, 640, 1)"))
    added = add_missing_columns(engine)
    assert "analyses.total_tracks" in added and "analyses.tracking_enabled" in added
    cols = {c["name"] for c in inspect(engine).get_columns("analyses")}
    assert {"tracking_enabled", "track_counts", "tracker_settings", "avg_tracking_ms"} <= cols
    with engine.connect() as c:
        row = c.execute(text("SELECT tracking_enabled, total_tracks, track_counts FROM analyses")).one()
    assert tuple(row) == (0, 0, "{}")
    assert add_missing_columns(engine) == []                      # idempotent
