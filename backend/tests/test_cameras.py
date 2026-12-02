"""Live cameras, multi-camera operation, camera-scoped zones/lines, live alerts and Related Activity (Milestone 10).

The YOLO model is replaced by a scripted detector and the camera by a scripted source; everything else (capture/processing
threads, ByteTrack, zone/line monitors, the Milestone 8 rule engine and alert tables, reconnect, limits) runs for real.
Tests that need a real network camera use scripts/camera_simulator.py over localhost.
"""
from __future__ import annotations

import importlib.util
import re
import socket
import sqlite3
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import sessionmaker

from app.core.config import get_settings
from app.database.session import Base, get_db, init_db, relax_not_null
from app.main import create_app
from app.models.alert import Alert
from app.models.analysis import Analysis
from app.models.camera import Camera, CameraLink
from app.models.line import Line
from app.models.video import Video
from app.models.zone import Zone
from app.services import camera_service as cs
from app.services.analysis_manager import AnalysisManager
from app.services.camera_manager import CameraManager
from app.services.camera_worker import LatestFrameBuffer
from app.services.errors import ServiceError
from cv.camera_source import CameraSource, CameraSourceError, SourceInfo, SourceSpec
from cv.detector import Detection
from tests.authutil import sign_in
from tests.fakes import FakeBackend, ScriptedDetector

W, H = 200, 100
ZONE = [[100, 0], [200, 0], [200, 100], [100, 100]]
LINE = [[100, 0], [100, 100]]


# ------------------------------------------------------------------ doubles
class MovingDetector(ScriptedDetector):
    """One person walking left to right across the frame: it crosses the line at x=100 and ends inside the zone."""

    def __init__(self, step: int = 6, delay: float = 0.0):
        super().__init__(delay=delay)
        self.step = step

    def detect(self, frame):
        self.calls += 1
        if self.delay:
            time.sleep(self.delay)
        x = min(170, 5 + self.step * self.calls)
        return [Detection(0, "person", 0.9, (float(x), 40.0, float(x + 20), 80.0))]


class Script:
    """Behaviour shared by every connection a FakeSource makes: lets a test break and heal a camera."""

    def __init__(self, fail_opens: int = 0, drop_after: int | None = None, always_fail: bool = False, interval: float = 0.012):
        self.fail_opens, self.drop_after, self.always_fail, self.interval = fail_opens, drop_after, always_fail, interval
        self.opens = self.closes = self.open_attempts = 0
        self.lock = threading.Lock()

    def factory(self, spec: SourceSpec, timeout: float):
        return FakeSource(self)


class FakeSource:
    def __init__(self, script: Script):
        self.s, self.n = script, 0

    def open(self) -> SourceInfo:
        with self.s.lock:
            self.s.open_attempts += 1
            if self.s.always_fail or self.s.fail_opens > 0:
                self.s.fail_opens -= 1
                raise CameraSourceError("The camera could not be opened (unreachable, refused, or not a video stream).")
            self.s.opens += 1
        return SourceInfo(W, H, 25.0)

    def read(self):
        time.sleep(self.s.interval)
        self.n += 1
        if self.s.drop_after is not None and self.n > self.s.drop_after:
            return None
        return np.full((H, W, 3), 90, dtype=np.uint8)

    def close(self):
        with self.s.lock:
            self.s.closes += 1


def wait_for(cond, timeout: float = 10.0, interval: float = 0.05):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        v = cond()
        if v:
            return v
        time.sleep(interval)
    return cond()


# ------------------------------------------------------------------ fixtures
@pytest.fixture()
def env(tmp_path, settings_env):
    """File-backed database (own connection per thread: several camera threads write concurrently), fast timings."""
    engine = create_engine(f"sqlite:///{tmp_path / 'cams.db'}", connect_args={"check_same_thread": False, "timeout": 15})
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    settings = settings_env.model_copy(update=dict(
        live_max_fps=60.0, live_reconnect_initial_s=0.05, live_reconnect_max_s=0.2, live_stale_after_s=1.0, live_flush_interval_s=0.2,
        live_max_reconnect_attempts=4, max_live_cameras=2, zone_enter_frames=2, zone_exit_frames=2))
    yield type("Env", (), {"engine": engine, "factory": factory, "settings": settings})
    engine.dispose()


@pytest.fixture()
def make_manager(env):
    managers: list[CameraManager] = []

    def _make(script: Script | dict | None = None, detector=None):
        scripts = script if isinstance(script, dict) else None
        default = script if isinstance(script, Script) else Script()

        def source_factory(spec, timeout):
            return (scripts[spec.target] if scripts else default).factory(spec, timeout)

        backend = FakeBackend(detector or MovingDetector())
        m = CameraManager(env.factory, backend, env.settings, source_factory=source_factory)
        managers.append(m)
        return m

    yield _make
    for m in managers:
        m.shutdown(timeout=10)


def add_camera(env, name="C01", *, zones=True, lines=True, source="http://127.0.0.1:1/x", **extra) -> int:
    with env.factory() as db:
        cam = Camera(name=name, source_type="http", source=source, width=W, height=H, location=extra.pop("location", "Gate A"),
                     status="offline", enabled=extra.pop("enabled", True), **extra)
        db.add(cam)
        db.flush()
        if zones:
            db.add(Zone(camera_id=cam.id, name=f"{name} zone", points=ZONE))
        if lines:
            db.add(Line(camera_id=cam.id, name=f"{name} line", points=LINE))
        db.commit()
        return cam.id


def start(env, manager, camera_id):
    with env.factory() as db:
        return manager.start(db, camera_id)


def alerts_of(env, camera_id):
    with env.factory() as db:
        return list(db.scalars(select(Alert).join(Analysis, Alert.analysis_id == Analysis.id).where(Analysis.camera_id == camera_id).order_by(Alert.id)))


@pytest.fixture()
def api(env, make_manager, monkeypatch):
    monkeypatch.setattr("app.main.init_db", lambda *a, **k: None)
    app = create_app()
    script = Script()
    manager = make_manager(script)
    app.state.camera_manager = manager
    app.state.analysis_manager = AnalysisManager(env.factory, FakeBackend(), env.settings)

    def _db():
        with env.factory() as db:
            yield db

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_settings] = lambda: env.settings
    with TestClient(app) as c:
        sign_in(c, env.factory, env.settings)            # Milestone 12: act as an ADMIN
        c.script, c.manager, c.env = script, manager, env
        yield c


# ================================================================== registry, validation, credentials
def test_create_camera_never_returns_or_stores_credentials_in_the_source(api):
    r = api.post("/api/cameras", json={"name": "Gate", "source_type": "rtsp", "source": "rtsp://admin:S3cr%40t@10.0.0.5:554/stream1?channel=1",
                                       "location": "North", "building": "Main", "gate": "A", "floor": "0", "latitude": 12.5, "longitude": 77.1})
    assert r.status_code == 201
    body = r.json()
    assert body["source"] == "rtsp://10.0.0.5:554/stream1?channel=1" and body["has_credentials"] is True
    assert "S3cr" not in r.text and "admin" not in r.text and "password" not in r.text
    with api.env.factory() as db:
        cam = db.get(Camera, body["id"])
        assert cam.auth_user == "admin" and cam.auth_password == "S3cr@t" and "@" not in cam.source
        assert cs.build_spec(db, cam, api.env.settings).target == "rtsp://admin:S3cr%40t@10.0.0.5:554/stream1?channel=1"
    for url in ("/api/cameras", f"/api/cameras/{body['id']}"):
        assert "S3cr" not in api.get(url).text


def test_separate_username_password_fields_are_split_too(api):
    r = api.post("/api/cameras", json={"name": "A", "source_type": "http", "source": "http://cam.local/stream.mjpg", "username": "u1", "password": "pw-1234"})
    assert r.status_code == 201 and r.json()["has_credentials"] and "pw-1234" not in r.text
    assert "pw-1234" not in r.text and '"u1"' not in r.text


@pytest.mark.parametrize("body,why", [
    ({"source_type": "rtsp", "source": "file:///etc/passwd"}, "file scheme"),
    ({"source_type": "rtsp", "source": "/etc/passwd"}, "plain path"),
    ({"source_type": "rtsp", "source": "ftp://host/x"}, "ftp"),
    ({"source_type": "rtsp", "source": "http://host/x"}, "http url for an rtsp camera"),
    ({"source_type": "http", "source": "rtsp://host/x"}, "rtsp url for an http camera"),
    ({"source_type": "rtsp", "source": "rtsp://"}, "no host"),
    ({"source_type": "rtsp", "source": "rtsp://host:99999/x"}, "bad port"),
    ({"source_type": "rtsp", "source": "rtsp://host/x y"}, "whitespace"),
    ({"source_type": "rtsp", "source": "rtsp://host/x#frag"}, "fragment"),
    ({"source_type": "webcam", "source": "12"}, "device index"),
    ({"source_type": "webcam", "source": "../../dev/video0"}, "path as webcam"),
    ({"source_type": "video_file", "source": "999"}, "unknown video id"),
    ({"source_type": "video_file", "source": "/etc/passwd"}, "path as video"),
    ({"source_type": "webcam", "source": "0", "password": "x"}, "credentials on webcam"),
    ({"source_type": "laser", "source": "x"}, "unknown type"),
    ({"source_type": "rtsp", "source": "rtsp://h/x", "latitude": 10}, "lat without lon"),
    ({"source_type": "rtsp", "source": "rtsp://h/x", "latitude": 99, "longitude": 10}, "lat range"),
    ({"source_type": "rtsp", "source": "rtsp://h/x", "settings": {"shell": "rm"}}, "unknown setting"),
    ({"source_type": "rtsp", "source": "rtsp://h/x", "settings": {"confidence": 5}}, "bad confidence"),
    ({"source_type": "rtsp", "source": "rtsp://h/x", "settings": {"imgsz": 7}}, "bad imgsz"),
    ({"source_type": "rtsp", "source": "rtsp://h/x", "settings": {"max_fps": 500}}, "bad max_fps"),
])
def test_invalid_sources_and_settings_are_rejected(api, body, why):
    assert api.post("/api/cameras", json={"name": "X", **body}).status_code == 422, why
    assert api.get("/api/cameras").json() == []


def test_names_are_unique_case_insensitively_and_required(api):
    ok = {"source_type": "http", "source": "http://h/s"}
    assert api.post("/api/cameras", json={"name": "Gate", **ok}).status_code == 201
    assert api.post("/api/cameras", json={"name": "gate", **ok}).status_code == 409
    assert api.post("/api/cameras", json={"name": "  ", **ok}).status_code == 422
    assert api.post("/api/cameras", json={"name": "x" * 101, **ok}).status_code == 422


def test_secret_query_values_are_masked_in_the_display_url(api):
    r = api.post("/api/cameras", json={"name": "Q", "source_type": "http", "source": "http://h/s?token=abc123&channel=2"})
    assert "abc123" not in r.text and "token=***" in r.json()["source"] and "channel=2" in r.json()["source"]


def test_video_file_camera_references_an_uploaded_video_only(api, env):
    with env.factory() as db:
        db.add(Video(original_name="a.avi", stored_name="x.avi", size_bytes=1, width=W, height=H, fps=10, frame_count=1, duration_s=1))
        db.commit()
    r = api.post("/api/cameras", json={"name": "Sim", "source_type": "video_file", "source": "1"})
    assert r.status_code == 201 and r.json()["source"] == "uploaded video #1"


def test_update_keeps_clears_and_replaces_credentials(api):
    cid = api.post("/api/cameras", json={"name": "U", "source_type": "http", "source": "http://u:p@h/s"}).json()["id"]
    assert api.put(f"/api/cameras/{cid}", json={"location": "Yard"}).json()["has_credentials"] is True
    with api.env.factory() as db:
        assert db.get(Camera, cid).auth_password == "p"
    assert api.put(f"/api/cameras/{cid}", json={"username": "", "password": ""}).json()["has_credentials"] is False
    r = api.put(f"/api/cameras/{cid}", json={"source": "http://new:pw@h2/s"})
    assert r.json()["has_credentials"] and r.json()["source"] == "http://h2/s" and "pw" not in r.text
    assert api.put(f"/api/cameras/{cid}", json={"floor": "2", "building": "B", "gate": "G"}).json()["floor"] == "2"


def test_redact_text_scrubs_credentials_from_messages():
    cam = Camera(name="x", auth_user="admin", auth_password="hunter22")
    msg = "open rtsp://admin:hunter22@10.0.0.5/x failed for admin with hunter22 (hunter22 %s)" % "hunter22"
    out = cs.redact_text(msg, cam)
    assert "hunter22" not in out and "admin:" not in out and "rtsp://10.0.0.5/x" in out


def test_source_errors_never_echo_the_address():
    s = CameraSource(SourceSpec("url", "http://user:topsecret@127.0.0.1:1/stream"), open_timeout_s=1)
    with pytest.raises(CameraSourceError) as e:
        s.open()
    assert "topsecret" not in str(e.value) and "127.0.0.1" not in str(e.value)
    assert "topsecret" not in repr(SourceSpec("url", "http://user:topsecret@h/x"))


def test_probe_reports_a_failure_without_credentials(api):
    cid = api.post("/api/cameras", json={"name": "P", "source_type": "http", "source": "http://usr:topsecret@127.0.0.1:1/x"}).json()["id"]
    r = api.post(f"/api/cameras/{cid}/probe").json()
    assert r["ok"] is False and "topsecret" not in str(r) and "usr" not in str(r["error"])


# ================================================================== live processing (single camera)
def test_live_camera_processes_frames_and_raises_alerts_through_the_m8_rules(env, make_manager):
    manager = make_manager(Script())
    cid = add_camera(env)
    start(env, manager, cid)
    assert wait_for(lambda: (manager.runtime(cid) or {}).get("alerts", 0) >= 2)
    rt = manager.runtime(cid)
    assert rt["status"] == "online" and rt["processed_frames"] > 5 and rt["processing_fps"] > 1 and rt["active_tracks"] == 1
    assert rt["frame_size"] == [W, H] and rt["frame_age_s"] is not None and rt["inference_ms"] >= 0 and rt["latency_ms"] > 0
    assert manager.stop(cid) is True
    alerts = alerts_of(env, cid)
    kinds = {a.kind for a in alerts}
    assert {"zone_enter", "line_cross"} <= kinds
    zone_entry = next(a for a in alerts if a.kind == "zone_enter")
    assert zone_entry.severity == "warning" and zone_entry.alert_type == "restricted_zone_entry"      # the M8 rule table is the source
    assert next(a for a in alerts if a.kind == "line_cross").severity == "normal"
    assert all(a.class_name == "person" and a.status == "new" for a in alerts)
    with env.factory() as db:
        session = db.scalar(select(Analysis).where(Analysis.camera_id == cid))
        assert session.status == "stopped" and session.video_id is None and session.finished_at is not None
        assert session.tracking_enabled and session.zone_monitoring and session.line_monitoring
        assert session.zone_event_count >= 1 and session.line_event_count == 1 and session.processed_frames > 0
        assert session.fps and session.total_tracks == 1 and session.counts["person"] > 0
        cam = db.get(Camera, cid)
        assert cam.status == "offline" and cam.last_seen_at is not None


def test_live_alerts_are_not_duplicated_for_an_ongoing_event(env, make_manager):
    manager = make_manager(Script())
    cid = add_camera(env)
    start(env, manager, cid)
    wait_for(lambda: (manager.runtime(cid) or {}).get("processed_frames", 0) > 60)     # the person has been standing in the zone for a while
    manager.stop(cid)
    alerts = alerts_of(env, cid)
    keys = [a.event_key for a in alerts]
    assert len(keys) == len(set(keys))
    assert sum(a.kind == "zone_enter" for a in alerts) == 1 and sum(a.kind == "line_cross" for a in alerts) == 1


def test_live_alert_has_real_evidence_and_camera_context(env, make_manager):
    from app.services import evidence_service
    manager = make_manager(Script())
    cid = add_camera(env, location="North gate", building="Main", gate="Gate A", floor="G")
    start(env, manager, cid)
    wait_for(lambda: (manager.runtime(cid) or {}).get("alerts", 0) >= 2)
    manager.stop(cid)
    with env.factory() as db:
        alert = alerts_of(env, cid)[0]
        alert = db.get(Alert, alert.id)
        path = evidence_service.snapshot_jpeg(alert, env.settings)
        assert path.is_file() and path.stat().st_size > 500
        ev = evidence_service.build_evidence(alert, env.settings)
        assert ev["camera"]["name"] == "C01" and ev["camera"]["gate"] == "Gate A" and ev["source_video_url"] is None and ev["video_id"] is None
        from app.services import alert_service
        d = alert_service.alert_to_dict(alert)
        assert d["camera_id"] == cid and d["camera_name"] == "C01" and d["camera_location"] == "North gate · Main · Gate A · G"


def test_a_live_session_does_not_block_a_recorded_analysis_and_is_hidden_from_recorded_lists(env, make_manager):
    from app.services import analysis_service
    manager = make_manager(Script())
    cid = add_camera(env)
    start(env, manager, cid)
    with env.factory() as db:
        assert analysis_service.list_all_analyses(db) == []
        am = AnalysisManager(env.factory, FakeBackend(), env.settings)
        assert am.mark_stale_as_failed() == 0                       # the running live session is not a stale recorded job
        assert db.scalar(select(Analysis.status).where(Analysis.camera_id == cid)) == "running"
    manager.stop(cid)


# ================================================================== reconnect and health
def test_reconnect_after_open_failures_then_online(env, make_manager):
    script = Script(fail_opens=2)
    manager = make_manager(script)
    cid = add_camera(env)
    seen: list[str] = []
    start(env, manager, cid)
    wait_for(lambda: seen.append((manager.runtime(cid) or {}).get("status")) or (seen[-1] == "online"), timeout=8, interval=0.01)
    assert {"connecting"} <= set(seen) and "offline" in seen                 # visible while retrying
    rt = manager.runtime(cid)
    assert rt["status"] == "online" and rt["total_reconnects"] == 2 and rt["reconnect_attempts"] == 0
    assert script.open_attempts == 3 and script.opens == 1
    manager.stop(cid)
    assert script.closes >= 1


def test_stream_dropping_mid_run_reconnects_and_resumes_processing(env, make_manager):
    script = Script(drop_after=15)
    manager = make_manager(script)
    cid = add_camera(env)
    start(env, manager, cid)
    assert wait_for(lambda: script.opens >= 2, timeout=10)                          # the first connection died, a second was made
    rt = wait_for(lambda: (r := manager.runtime(cid)) and r["total_reconnects"] >= 1 and r["status"] in ("online", "offline", "connecting") and r)
    assert rt["total_reconnects"] >= 1
    before = manager.runtime(cid)["processed_frames"]
    assert wait_for(lambda: manager.runtime(cid)["processed_frames"] > before + 3)  # frames keep flowing through the new connection
    manager.stop(cid)
    assert script.closes >= script.opens                                           # every connection that opened was released


def test_camera_gives_up_after_the_attempt_limit_and_becomes_error(env, make_manager):
    script = Script(always_fail=True)
    manager = make_manager(script)
    cid = add_camera(env)
    start(env, manager, cid)
    assert wait_for(lambda: (manager.runtime(cid) or {}).get("status") == "error" or not manager.is_running(cid), timeout=10)
    assert wait_for(lambda: not manager.is_running(cid), timeout=10)                # worker ended on its own, nothing left running
    with env.factory() as db:
        cam = db.get(Camera, cid)
        assert cam.status == "error" and "Gave up" in cam.last_error
        assert db.scalar(select(Analysis.status).where(Analysis.camera_id == cid)) == "stopped"
    assert script.open_attempts == env.settings.live_max_reconnect_attempts + 1


def test_stale_stream_is_reported_offline_even_while_capture_is_blocked(env, make_manager):
    script = Script(interval=0.01)
    manager = make_manager(script)
    cid = add_camera(env)
    start(env, manager, cid)
    wait_for(lambda: (manager.runtime(cid) or {}).get("status") == "online")
    w = manager._workers[cid]
    w.runtime.last_frame_mono = time.monotonic() - 30                             # as if no frame had arrived for 30 s
    assert manager.runtime(cid)["status"] == "offline"
    manager.stop(cid)


# ================================================================== multi-camera isolation and limits
def test_cameras_are_independent_and_one_failure_does_not_stop_the_other(env, make_manager):
    env.settings.max_live_cameras = 3
    good, bad = Script(), Script(always_fail=True)
    manager = make_manager({"http://good": good, "http://bad": bad})
    a = add_camera(env, "C01", source="http://good")
    b = add_camera(env, "C02", source="http://bad")
    start(env, manager, a)
    start(env, manager, b)
    assert wait_for(lambda: (manager.runtime(b) or {}).get("status") == "error" or b not in manager.runtimes(), timeout=10)
    wait_for(lambda: not manager.is_running(b), timeout=10)
    assert manager.is_running(a) and manager.runtime(a)["status"] == "online"      # camera A never noticed
    before = manager.runtime(a)["processed_frames"]
    assert wait_for(lambda: manager.runtime(a)["processed_frames"] > before + 5)
    manager.stop(a)
    with env.factory() as db:
        assert db.get(Camera, a).status == "offline" and db.get(Camera, b).status == "error"


def test_two_cameras_keep_separate_tracking_state_zones_events_and_alerts(env, make_manager):
    env.settings.max_live_cameras = 4
    manager = make_manager(Script())
    a = add_camera(env, "C01", zones=True, lines=False)
    b = add_camera(env, "C02", zones=False, lines=True)
    start(env, manager, a)
    start(env, manager, b)
    wait_for(lambda: all((manager.runtime(c) or {}).get("alerts", 0) >= 1 for c in (a, b)))
    for c in (a, b):
        manager.stop(c)
    al_a, al_b = alerts_of(env, a), alerts_of(env, b)
    assert al_a and al_b
    assert {x.source_type for x in al_a} == {"zone"} and {x.source_type for x in al_b} == {"line"}     # no configuration leaks between cameras
    with env.factory() as db:
        sa = db.scalar(select(Analysis).where(Analysis.camera_id == a))
        sb = db.scalar(select(Analysis).where(Analysis.camera_id == b))
        assert sa.id != sb.id and sa.zone_monitoring and not sa.line_monitoring and sb.line_monitoring and not sb.zone_monitoring
        assert [z["name"] for z in sa.zones_used] == ["C01 zone"] and [ln["name"] for ln in sb.lines_used] == ["C02 line"]
        assert sa.total_tracks == 1 and sb.total_tracks == 1                    # each camera ran its own tracker from track id 1
        assert {x.analysis_id for x in al_a} == {sa.id} and {x.analysis_id for x in al_b} == {sb.id}


def test_start_limits_double_start_disabled_and_missing(env, make_manager):
    manager = make_manager(Script())
    ids = [add_camera(env, f"C0{i}") for i in range(3)]
    dis = add_camera(env, "OFF", enabled=False)
    start(env, manager, ids[0])
    with pytest.raises(ServiceError) as e:
        start(env, manager, ids[0])
    assert e.value.status_code == 409 and "already running" in e.value.message
    start(env, manager, ids[1])
    with pytest.raises(ServiceError) as e:
        start(env, manager, ids[2])
    assert e.value.status_code == 409 and "At most 2" in e.value.message
    with pytest.raises(ServiceError) as e:
        start(env, manager, dis)
    assert e.value.status_code == 409
    with pytest.raises(ServiceError) as e:
        start(env, manager, 999)
    assert e.value.status_code == 404
    manager.stop(ids[0])
    start(env, manager, ids[2])                                                  # a freed slot can be used
    manager.shutdown()


def test_stop_and_shutdown_release_every_connection_and_thread(env, make_manager):
    s1, s2 = Script(), Script()
    manager = make_manager({"http://a": s1, "http://b": s2})
    a, b = add_camera(env, "A", source="http://a"), add_camera(env, "B", source="http://b")
    start(env, manager, a)
    start(env, manager, b)
    wait_for(lambda: len(manager.runtimes()) == 2 and all(r["processed_frames"] > 2 for r in manager.runtimes().values()))
    threads = [t for t in threading.enumerate() if re.match(r"cam\d+-", t.name)]
    assert len(threads) == 4
    manager.shutdown(timeout=10)
    assert manager.runtimes() == {}
    assert s1.closes == s1.opens == 1 and s2.closes == s2.opens == 1                # handles released
    assert not [t for t in threading.enumerate() if re.match(r"cam\d+-", t.name)]       # no thread outlives its camera


def test_frame_buffer_is_bounded_and_counts_dropped_frames():
    buf = LatestFrameBuffer()
    img = np.zeros((2, 2, 3), np.uint8)
    for i in range(1000):
        buf.put(img, float(i))
    assert buf.captured == 1000 and buf.dropped == 999                              # one slot: memory cannot grow
    assert buf.get(0.01)[1] == 999.0                                                # the newest frame wins
    assert buf.get(0.01) is None


def test_when_processing_falls_behind_frames_are_dropped_not_queued(env, make_manager):
    manager = make_manager(Script(interval=0.002), detector=MovingDetector(delay=0.05))      # camera ~500 fps, detector 20 fps
    cid = add_camera(env)
    start(env, manager, cid)
    wait_for(lambda: (manager.runtime(cid) or {}).get("processed_frames", 0) >= 8)
    rt = manager.runtime(cid)
    assert rt["dropped_frames"] > rt["processed_frames"] and rt["drop_ratio"] > 0.5
    assert rt["processing_fps"] < 40 and rt["latency_ms"] < 400                      # latency stays bounded: no backlog builds up
    status = manager.live_status(__import__("sqlalchemy.orm", fromlist=["Session"]).Session(env.engine))
    assert status["pressure"]["level"] == "high" and cid in status["pressure"]["falling_behind"]
    manager.stop(cid)
    with env.factory() as db:
        assert db.scalar(select(Analysis.skipped_frames).where(Analysis.camera_id == cid)) > 0


def test_a_processing_error_is_recorded_and_recovers_without_stopping_other_cameras(env, make_manager):
    from cv.detector import DetectorError

    class Flaky(MovingDetector):
        def detect(self, frame):
            if self.calls == 3:
                self.calls += 1
                raise DetectorError("scripted model failure")
            return super().detect(frame)

    manager = make_manager(Script(), detector=Flaky())
    cid = add_camera(env)
    start(env, manager, cid)
    assert wait_for(lambda: (manager.runtime(cid) or {}).get("processing_errors", 0) >= 1, timeout=10)
    assert wait_for(lambda: manager.runtime(cid)["processed_frames"] > 3 and manager.runtime(cid)["status"] == "online", timeout=15)
    assert "scripted model failure" in manager.runtime(cid)["last_error"]
    manager.stop(cid)


def test_live_status_aggregates_cameras_and_resources(env, make_manager):
    from sqlalchemy.orm import Session
    env.settings.max_live_cameras = 3
    manager = make_manager(Script())
    a, b = add_camera(env, "A"), add_camera(env, "B")
    add_camera(env, "C", enabled=False)
    start(env, manager, a)
    start(env, manager, b)
    wait_for(lambda: all(r["processed_frames"] > 5 for r in manager.runtimes().values()) and len(manager.runtimes()) == 2)
    with Session(env.engine) as db:
        s = manager.live_status(db)
    assert s["cameras"]["total"] == 3 and s["cameras"]["running"] == 2 and s["cameras"]["disabled"] == 1 and s["cameras"]["online"] == 2
    assert s["aggregate"]["processed_frames"] > 10 and s["aggregate"]["processing_fps"] > 2
    assert s["limits"]["max_live_cameras"] == 3 and s["resources"]["cpu_count"] >= 1 and s["resources"]["process_rss_mb"] > 10
    manager.shutdown()


def test_reset_after_restart_closes_live_sessions(env, make_manager):
    manager = make_manager(Script())
    cid = add_camera(env)
    with env.factory() as db:
        db.add(Analysis(video_id=None, camera_id=cid, status="running", confidence=.3, iou=.5, imgsz=320, frame_skip=1))
        db.get(Camera, cid).status = "online"
        db.commit()
    assert manager.reset_after_restart() == 1
    with env.factory() as db:
        a = db.scalar(select(Analysis).where(Analysis.camera_id == cid))
        assert a.status == "stopped" and "restarted" in a.error and db.get(Camera, cid).status == "offline"


# ================================================================== camera-specific zones and lines
def test_camera_zone_and_line_crud_is_validated_against_the_camera_frame(api, env):
    cid = api.post("/api/cameras", json={"name": "Z", "source_type": "http", "source": "http://h/s"}).json()["id"]
    r = api.post(f"/api/cameras/{cid}/zones", json={"name": "A", "points": ZONE})
    assert r.status_code == 409 and "frame size" in r.json()["detail"]                 # size unknown until a frame has been read
    with env.factory() as db:
        db.get(Camera, cid).width, db.get(Camera, cid).height = W, H
        db.commit()
    z = api.post(f"/api/cameras/{cid}/zones", json={"name": "A", "points": ZONE})
    assert z.status_code == 201 and z.json()["camera_id"] == cid and z.json()["video_id"] is None
    assert api.post(f"/api/cameras/{cid}/zones", json={"name": "Out", "points": [[0, 0], [500, 0], [500, 50]]}).status_code == 422
    ln = api.post(f"/api/cameras/{cid}/lines", json={"name": "L", "points": LINE})
    assert ln.status_code == 201 and ln.json()["camera_id"] == cid
    assert api.post(f"/api/cameras/{cid}/lines", json={"name": "bad", "points": [[0, 0], [0, 0]]}).status_code == 422
    assert api.put(f"/api/zones/{z.json()['id']}", json={"points": [[0, 0], [900, 0], [900, 9]]}).status_code == 422
    assert api.put(f"/api/zones/{z.json()['id']}", json={"name": "Renamed"}).json()["name"] == "Renamed"
    assert [x["name"] for x in api.get(f"/api/cameras/{cid}/zones").json()] == ["Renamed"]
    assert api.get(f"/api/cameras/{cid}").json()["zone_count"] == 1 and api.get(f"/api/cameras/{cid}").json()["line_count"] == 1
    assert api.delete(f"/api/lines/{ln.json()['id']}").status_code == 204
    assert api.get("/api/cameras/999/zones").status_code == 404


def test_zones_and_lines_belong_to_one_camera_only(api, env):
    a = add_camera(env, "A")
    b = add_camera(env, "B", zones=False, lines=False)
    assert len(api.get(f"/api/cameras/{a}/zones").json()) == 1 and api.get(f"/api/cameras/{b}/zones").json() == []
    assert api.get(f"/api/cameras/{b}/lines").json() == []


def test_deleting_a_camera_removes_its_zones_lines_sessions_and_alerts(api, env):
    cid = add_camera(env, "Gone")
    with env.factory() as db:
        s = Analysis(video_id=None, camera_id=cid, status="stopped", confidence=.3, iou=.5, imgsz=320, frame_skip=1)
        db.add(s)
        db.flush()
        db.add(Alert(analysis_id=s.id, event_key="k", source_type="zone", kind="zone_enter", rule_id="r", alert_type="restricted_zone_entry",
                     severity="warning", title="t", description="d", track_id=1, class_name="person", frame_index=1, timestamp_s=1.0))
        db.commit()
    assert api.delete(f"/api/cameras/{cid}").status_code == 204
    with env.factory() as db:
        for model in (Zone, Line, Analysis, Alert, Camera):
            assert db.scalar(select(model).limit(1)) is None


# ================================================================== API lifecycle, frames, filters
def test_api_start_frame_stop_cycle(api, env):
    api.manager._source_factory = Script().factory
    cid = add_camera(env)
    assert api.get(f"/api/cameras/{cid}/frame").status_code == 404                  # nothing processed yet
    r = api.post(f"/api/cameras/{cid}/start")
    assert r.status_code == 200 and r.json()["running"] is True
    assert wait_for(lambda: api.get(f"/api/cameras/{cid}/frame").status_code == 200)
    frame = api.get(f"/api/cameras/{cid}/frame")
    assert frame.headers["content-type"] == "image/jpeg" and frame.content[:2] == b"\xff\xd8" and frame.headers["cache-control"] == "no-store"
    snap = api.get(f"/api/cameras/{cid}/snapshot")
    assert snap.status_code == 200 and snap.content[:2] == b"\xff\xd8"
    cam = api.get(f"/api/cameras/{cid}").json()
    assert cam["status"] == "online" and cam["runtime"]["processed_frames"] >= 0 and "password" not in str(cam)
    assert api.post(f"/api/cameras/{cid}/start").status_code == 409
    assert api.get("/api/live/status").json()["cameras"]["running"] == 1
    r = api.post(f"/api/cameras/{cid}/stop")
    assert r.json()["running"] is False and r.json()["status"] == "offline"
    assert api.get(f"/api/cameras/{cid}/frame").status_code == 404


def test_disabling_a_running_camera_stops_it_and_blocks_start(api, env):
    api.manager._source_factory = Script().factory
    cid = add_camera(env)
    api.post(f"/api/cameras/{cid}/start")
    wait_for(lambda: api.manager.runtime(cid) and api.manager.runtime(cid)["status"] == "online")
    r = api.put(f"/api/cameras/{cid}", json={"enabled": False})
    assert r.json()["enabled"] is False and r.json()["status"] == "disabled" and r.json()["running"] is False
    assert api.post(f"/api/cameras/{cid}/start").status_code == 409
    assert api.put(f"/api/cameras/{cid}", json={"enabled": True}).json()["status"] == "offline"


def test_alerts_can_be_filtered_by_camera_and_scope_and_carry_camera_context(api, env):
    api.manager._source_factory = Script().factory
    a, b = add_camera(env, "C01"), add_camera(env, "C02", location="Yard")
    for c in (a, b):
        api.post(f"/api/cameras/{c}/start")
    wait_for(lambda: all((api.manager.runtime(c) or {}).get("alerts", 0) >= 2 for c in (a, b)))
    for c in (a, b):
        api.post(f"/api/cameras/{c}/stop")
    only_a = api.get("/api/alerts", params={"camera_id": a, "limit": 200}).json()
    assert only_a["total"] > 0 and {x["camera_id"] for x in only_a["items"]} == {a} and {x["camera_name"] for x in only_a["items"]} == {"C01"}
    live = api.get("/api/alerts", params={"scope": "live", "limit": 200}).json()
    assert live["total"] == only_a["total"] + api.get("/api/alerts", params={"camera_id": b}).json()["total"]
    assert api.get("/api/alerts", params={"scope": "recorded"}).json()["total"] == 0
    assert api.get("/api/alerts", params={"scope": "bogus"}).status_code == 422
    kinds = api.get("/api/alerts", params={"camera_id": a, "alert_type": "restricted_zone_entry"}).json()
    assert kinds["total"] == 1 and kinds["items"][0]["severity"] == "warning"
    assert api.get("/api/alerts", params={"camera_id": a, "severity": "warning"}).json()["total"] == 1
    # an alert from a live camera works with the M8 lifecycle and incidents
    aid = only_a["items"][0]["id"]
    assert api.post(f"/api/alerts/{aid}/acknowledge").json()["status"] == "acknowledged"
    two = [x["id"] for x in only_a["items"][:2]]
    assert api.post("/api/incidents", json={"alert_ids": two, "title": "Gate activity"}).status_code in (200, 201)
    detail = api.get(f"/api/alerts/{aid}").json()
    assert detail["evidence"]["camera"]["name"] == "C01" and api.get(f"/api/alerts/{aid}/snapshot").status_code == 200


def test_analytics_excludes_live_sessions_unless_a_camera_is_selected(api, env):
    from app.services import analytics_service as an
    cid = add_camera(env)
    with env.factory() as db:
        db.add(Analysis(video_id=None, camera_id=cid, status="stopped", confidence=.3, iou=.5, imgsz=320, frame_skip=1, counts={"person": 12},
                        total_detections=12, processed_frames=6))
        db.commit()
    assert api.get("/api/analytics").json()["kpis"]["analyses"] == 0
    r = api.get("/api/analytics", params={"camera_id": cid}).json()
    assert r["kpis"]["analyses"] == 1 and r["kpis"]["detections"] == 12 and r["scope"]["filters"]["camera_id"] == cid


# ================================================================== Related Activity (correlation, not identity)
def _live_alert(db, camera_id, cls, at, kind="zone_enter", key=None):
    s = db.scalar(select(Analysis).where(Analysis.camera_id == camera_id))
    if s is None:
        s = Analysis(video_id=None, camera_id=camera_id, status="stopped", confidence=.3, iou=.5, imgsz=320, frame_skip=1)
        db.add(s)
        db.flush()
    a = Alert(analysis_id=s.id, event_key=key or f"{camera_id}-{cls}-{at.timestamp()}", source_type="zone", kind=kind, rule_id="r",
              alert_type="restricted_zone_entry", severity="warning", title="Restricted Zone Entry", description=f"{cls} entered", track_id=1,
              class_name=cls, frame_index=1, timestamp_s=1.0, created_at=at)
    db.add(a)
    db.flush()
    return a


def test_related_activity_needs_a_link_the_time_window_and_the_same_class(api, env):
    a, b, c = (add_camera(env, n, zones=False, lines=False) for n in ("C01", "C02", "C03"))
    now = datetime.now(timezone.utc)
    with env.factory() as db:
        src = _live_alert(db, a, "person", now)
        near = _live_alert(db, b, "person", now + timedelta(seconds=12))
        far = _live_alert(db, b, "person", now + timedelta(seconds=120), key="far")
        other_class = _live_alert(db, b, "car", now + timedelta(seconds=5), key="car")
        unlinked = _live_alert(db, c, "person", now + timedelta(seconds=3), key="unlinked")
        db.commit()
        ids = {x: y.id for x, y in dict(src=src, near=near, far=far, car=other_class, unlinked=unlinked).items()}
    assert api.get(f"/api/alerts/{ids['src']}/related").json()["related"] == []
    assert "not linked" in api.get(f"/api/alerts/{ids['src']}/related").json()["note"]
    assert api.post("/api/camera-links", json={"camera_a_id": a, "camera_b_id": b, "max_gap_s": 30, "label": "Gate to corridor"}).status_code == 201
    r = api.get(f"/api/alerts/{ids['src']}/related").json()
    assert [x["alert"]["id"] for x in r["related"]] == [ids["near"]]                  # not far (outside window), not car, not the unlinked camera
    entry = r["related"][0]
    assert entry["gap_s"] == pytest.approx(12, abs=0.01) and entry["alert"]["camera_name"] == "C02"
    assert any("linked" in x for x in entry["basis"]) and any("Same object class: person" in x for x in entry["basis"])
    assert "does not confirm" in r["disclaimer"] and "same person" not in str(r).lower().replace("does not confirm that the same individual", "")
    back = api.get(f"/api/alerts/{ids['near']}/related").json()                         # symmetric
    assert [x["alert"]["id"] for x in back["related"]] == [ids["src"]] and back["related"][0]["gap_s"] == pytest.approx(-12, abs=0.01)
    pairs = api.get("/api/live/related", params={"minutes": 10}).json()
    assert pairs["total"] == 1 and {pairs["pairs"][0]["a"]["id"], pairs["pairs"][0]["b"]["id"]} == {ids["src"], ids["near"]}
    assert api.get("/api/live/related", params={"minutes": 10, "camera_id": c}).json()["pairs"] == []


def test_recorded_alerts_have_no_related_activity(api, env):
    cid = add_camera(env)
    with env.factory() as db:
        v = Video(original_name="a.avi", stored_name="s.avi", size_bytes=1, width=W, height=H, fps=10, frame_count=1, duration_s=1)
        db.add(v)
        db.flush()
        an = Analysis(video_id=v.id, status="completed", confidence=.3, iou=.5, imgsz=320, frame_skip=1)
        db.add(an)
        db.flush()
        al = Alert(analysis_id=an.id, event_key="k", source_type="zone", kind="zone_enter", rule_id="r", alert_type="restricted_zone_entry", severity="warning",
                   title="t", description="d", track_id=1, class_name="person", frame_index=1, timestamp_s=1)
        db.add(al)
        db.commit()
        aid = al.id
    r = api.get(f"/api/alerts/{aid}/related").json()
    assert r["related"] == [] and "live camera" in r["note"]


def test_link_validation(api, env):
    a, b = add_camera(env, "A", zones=False, lines=False), add_camera(env, "B", zones=False, lines=False)
    assert api.post("/api/camera-links", json={"camera_a_id": a, "camera_b_id": a}).status_code == 422
    assert api.post("/api/camera-links", json={"camera_a_id": a, "camera_b_id": 99}).status_code == 404
    assert api.post("/api/camera-links", json={"camera_a_id": a, "camera_b_id": b, "max_gap_s": 0}).status_code == 422
    lid = api.post("/api/camera-links", json={"camera_a_id": b, "camera_b_id": a}).json()["id"]
    assert api.post("/api/camera-links", json={"camera_a_id": a, "camera_b_id": b}).status_code == 409           # either order
    assert len(api.get("/api/camera-links").json()) == 1
    assert api.delete(f"/api/camera-links/{lid}").status_code == 204 and api.delete(f"/api/camera-links/{lid}").status_code == 404


# ================================================================== real network source, file source, migration
def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class _Sim:
    """The simulated network camera runs as its own process (scripts/camera_simulator.py), as a real device would: OpenCV's
    blocking connect does not release the interpreter lock, so an in-process server could never answer it."""

    script = Path(__file__).resolve().parents[2] / "scripts" / "camera_simulator.py"

    def __init__(self, video, port, user=None, password=None):
        self.video, self.port, self.user, self.password, self.proc = str(video), port, user, password, None

    @property
    def url(self):
        return f"http://127.0.0.1:{self.port}/stream.mjpg"

    def start(self):
        import subprocess, sys, urllib.request
        cmd = [sys.executable, str(self.script), "--video", self.video, "--port", str(self.port)]
        if self.user:
            cmd += ["--user", self.user, "--password", self.password or ""]
        self.proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        end = time.monotonic() + 15
        while time.monotonic() < end:
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{self.port}/health", timeout=1).read()
                return self
            except Exception:
                time.sleep(0.1)
        self.stop()
        raise RuntimeError("camera simulator did not start")

    def stop(self):
        if self.proc is not None:
            self.proc.terminate()
            try:
                self.proc.wait(5)
            except Exception:
                self.proc.kill()
            self.proc = None


def _simulator():
    return _Sim


def test_real_network_camera_requires_credentials_and_disappears_when_stopped(tmp_path):
    from tests.conftest import make_video
    video = make_video(tmp_path / "v.avi", frames=40, fps=10.0, size=(96, 64), fourcc="MJPG")
    sim = _simulator()(video, _free_port(), user="cam", password="s3cret").start()
    try:
        with CameraSource(SourceSpec("url", sim.url.replace("http://", "http://cam:s3cret@")), open_timeout_s=5) as src:
            frames = [src.read() for _ in range(5)]
            assert all(f is not None and f.shape == (64, 96, 3) for f in frames) and (src.info.width, src.info.height) == (96, 64)
        for bad in (sim.url, sim.url.replace("http://", "http://cam:wrong@")):
            with pytest.raises(CameraSourceError) as e:
                CameraSource(SourceSpec("url", bad), open_timeout_s=3).open()
            assert "s3cret" not in str(e.value) and "wrong" not in str(e.value)
    finally:
        sim.stop()
    with pytest.raises(CameraSourceError):                                                # the camera is gone
        CameraSource(SourceSpec("url", sim.url.replace("http://", "http://cam:s3cret@")), open_timeout_s=2).open()


def test_manager_end_to_end_with_a_network_camera_that_goes_away_and_returns(env, tmp_path):
    from tests.conftest import make_video
    video = make_video(tmp_path / "v.avi", frames=60, fps=15.0, size=(W, H), fourcc="MJPG")
    port = _free_port()
    Sim = _simulator()
    sim = Sim(video, port, user="u", password="pw").start()
    manager = CameraManager(env.factory, FakeBackend(MovingDetector()), env.settings)
    with env.factory() as db:
        cam = cs.create_camera(db, __import__("app.schemas.camera", fromlist=["CameraCreate"]).CameraCreate(
            name="Net", source_type="http", source=f"http://u:pw@127.0.0.1:{port}/stream.mjpg"), env.settings)
        cid = cam.id
        db.add(Zone(camera_id=cid, name="z", points=ZONE))
        db.commit()
    try:
        start(env, manager, cid)
        assert wait_for(lambda: (manager.runtime(cid) or {}).get("status") == "online" and manager.runtime(cid)["processed_frames"] > 5, timeout=15)
        sim.stop()                                                                         # camera disappears
        assert wait_for(lambda: manager.runtime(cid)["status"] in ("offline", "connecting"), timeout=15)
        assert manager.is_running(cid)
        sim = Sim(video, port, user="u", password="pw").start()                          # and comes back
        assert wait_for(lambda: manager.runtime(cid)["status"] == "online" and manager.runtime(cid)["total_reconnects"] >= 1, timeout=20)
        n = manager.runtime(cid)["processed_frames"]
        assert wait_for(lambda: manager.runtime(cid)["processed_frames"] > n + 3, timeout=10)
        assert "pw" not in str(manager.runtime(cid)) and "pw@" not in str(manager.runtime(cid))
    finally:
        manager.shutdown(10)
        sim.stop()


def test_file_source_plays_in_real_time_and_loops(tmp_path):
    from tests.conftest import make_video
    video = make_video(tmp_path / "v.avi", frames=10, fps=20.0, size=(64, 48), fourcc="MJPG")
    with CameraSource(SourceSpec("file", str(video), loop=True)) as src:
        t0 = time.monotonic()
        n = 0
        while n < 30:                                       # 30 frames of a 10-frame file: it must loop
            assert src.read() is not None
            n += 1
        elapsed = time.monotonic() - t0
    assert 1.0 < elapsed < 2.4                              # 30 frames at 20 fps ~ 1.5 s: paced like a camera, not instant
    with pytest.raises(CameraSourceError):
        CameraSource(SourceSpec("file", str(tmp_path / "missing.avi"))).open()


def test_migration_relaxes_not_null_and_keeps_existing_rows(tmp_path):
    path = tmp_path / "legacy.db"
    con = sqlite3.connect(path)
    con.executescript("""
        CREATE TABLE videos (id INTEGER PRIMARY KEY, original_name VARCHAR(255) NOT NULL, stored_name VARCHAR(100) NOT NULL UNIQUE, size_bytes INTEGER NOT NULL,
            width INTEGER NOT NULL, height INTEGER NOT NULL, fps FLOAT NOT NULL, frame_count INTEGER NOT NULL, duration_s FLOAT, created_at DATETIME NOT NULL);
        CREATE TABLE zones (id INTEGER PRIMARY KEY, video_id INTEGER NOT NULL REFERENCES videos(id) ON DELETE CASCADE, name VARCHAR(100) NOT NULL,
            points JSON NOT NULL, enabled BOOLEAN NOT NULL DEFAULT 1, created_at DATETIME NOT NULL, updated_at DATETIME NOT NULL);
        CREATE INDEX ix_zones_video_id ON zones (video_id);
        INSERT INTO videos VALUES (1,'a','s',1,10,10,10,1,1,'2026-01-01');
        INSERT INTO zones VALUES (7,1,'old zone','[[0,0],[5,0],[5,5]]',1,'2026-01-01','2026-01-01');
    """)
    con.commit()
    con.close()
    engine = create_engine(f"sqlite:///{path}", connect_args={"check_same_thread": False})
    try:
        init_db(engine)
        with engine.connect() as c:
            cols = {r[1]: r[3] for r in c.execute(text("PRAGMA table_info(zones)"))}      # name -> notnull
            assert cols["video_id"] == 0 and "camera_id" in cols
            assert c.execute(text("SELECT id, video_id, name, camera_id FROM zones")).all() == [(7, 1, "old zone", None)]
            assert c.execute(text("PRAGMA foreign_key_check")).all() == []
            names = {r[0] for r in c.execute(text("SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='zones'"))}
            assert "ix_zones_video_id" in names
        assert relax_not_null(engine, [("zones", "video_id")]) == []                       # idempotent
        Session = sessionmaker(bind=engine)
        with Session() as db:
            db.add(Zone(camera_id=None, video_id=None, name="x", points=[]))                 # nullable now (no check at this layer)
            db.commit()
    finally:
        engine.dispose()


def test_redaction_masks_credentials_but_does_not_corrupt_ordinary_words():
    """Regression found during live validation: a user name of 'cam' turned 'camera' into '***era' in the logs."""
    cam = Camera(name="x", auth_user="cam", auth_password="s3cret")
    out = cs.redact_text("The camera could not be opened for cam with s3cret at http://cam:s3cret@h/x", cam)
    assert "s3cret" not in out and "camera could not be opened" in out and "http://h/x" in out and " for *** with " in out
    from app.services.camera_worker import CameraWorker
    w = CameraWorker.__new__(CameraWorker)
    w._secrets = ("cam", "s3cret")
    assert w._scrub("The camera stopped; cam used s3cret") == "The camera stopped; *** used ***"


def test_zone_occupancy_is_reported_by_zone_name(env, make_manager):
    manager = make_manager(Script())
    cid = add_camera(env)
    start(env, manager, cid)
    assert wait_for(lambda: "C01 zone" in ((manager.runtime(cid) or {}).get("zone_occupancy") or {}))
    assert manager.runtime(cid)["zone_occupancy"]["C01 zone"] >= 0
    manager.stop(cid)
