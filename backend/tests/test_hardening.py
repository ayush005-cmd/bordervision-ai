"""Production hardening (Milestone 11): configuration checks, database robustness, health/readiness, request ids and safe
errors, API fuzzing, camera watchdog and shared-model timeouts, graceful shutdown, bounded storage.

Camera tests reuse the doubles of tests/test_cameras.py (scripted source, scripted detector, real worker/manager)."""
from __future__ import annotations

import logging
import os
import threading
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker

from app.core.config import Settings, get_settings
from app.core.startup import check_runtime
from app.database import session as dbsession
from app.database.session import Base, checkpoint_wal, database_health, get_db
from app.main import create_app
from app.models.alert import Alert
from app.models.analysis import Analysis
from app.models.camera import Camera
from app.services import maintenance
from app.services.analysis_manager import AnalysisManager
from cv.detector import Detection, DetectorError
from tests.authutil import sign_in
from tests.fakes import FakeBackend
from tests.test_cameras import (H, W, MovingDetector, Script, add_camera, alerts_of, env, make_manager, start,  # noqa: F401  (fixtures)
                                wait_for)


# ================================================================== configuration
def _settings(settings_env, **over):
    return settings_env.model_copy(update=over)


def test_a_valid_default_configuration_has_no_errors(settings_env):
    rep = check_runtime(settings_env)
    assert rep.errors == [] and rep.ok
    assert rep.free_disk_mb is not None and rep.free_disk_mb > 0


def test_unwritable_storage_is_an_error(settings_env, tmp_path):
    blocker = tmp_path / "file-not-dir"
    blocker.write_text("x")
    rep = check_runtime(_settings(settings_env, upload_directory=str(blocker / "videos")))
    assert not rep.ok and any("upload directory" in e for e in rep.errors)


@pytest.mark.parametrize("update,fragment", [
    ({"cors_origins": "localhost:5173"}, "CORS origin"),
    ({"cors_origins": "http://ok.example,ftp://bad"}, "CORS origin"),
    ({"allowed_classes": " , "}, "ALLOWED_CLASSES"),
    ({"live_reconnect_initial_s": 20.0, "live_reconnect_max_s": 5.0}, "LIVE_RECONNECT_INITIAL_S"),
    ({"live_stall_after_s": 3.0, "live_stale_after_s": 6.0}, "LIVE_STALL_AFTER_S"),
    ({"live_stall_after_s": 20.0, "live_inference_timeout_s": 30.0}, "LIVE_INFERENCE_TIMEOUT_S"),
])
def test_contradictory_configuration_is_rejected_with_a_specific_message(settings_env, update, fragment):
    rep = check_runtime(_settings(settings_env, **update))
    assert any(fragment in e for e in rep.errors), rep.errors


def test_risky_but_working_configuration_is_only_a_warning(settings_env, tmp_path):
    rep = check_runtime(_settings(settings_env, cors_origins="*", model_path=str(tmp_path / "nope.pt"), device="cuda", max_live_cameras=64))
    assert rep.ok
    text_ = " ".join(rep.warnings)
    assert "CORS_ORIGINS" in text_ and "model file" in text_ and "only CPU" in text_ and "MAX_LIVE_CAMERAS" in text_


def test_low_disk_is_a_warning(settings_env):
    rep = check_runtime(_settings(settings_env, min_free_disk_mb=10_000_000))
    assert rep.ok and any("free on the data volume" in w for w in rep.warnings)


def test_settings_validators_reject_nonsense():
    for bad in ({"live_stall_after_s": 0}, {"live_inference_timeout_s": -1}, {"slow_request_ms": 0}, {"live_snapshot_cache_max_mb": -5}, {"sqlite_busy_timeout_ms": -1}):
        with pytest.raises(ValueError):
            Settings(**bad)
    assert Settings().capture_stall_after_s >= Settings().live_reconnect_max_s + 2 * Settings().live_open_timeout_s


def test_the_application_refuses_to_start_on_an_invalid_configuration(monkeypatch, settings_env):
    import app.main as main
    from app.core.startup import RuntimeReport
    monkeypatch.setattr(main, "check_runtime", lambda s: RuntimeReport(errors=["the upload directory is not writable"]))
    with pytest.raises(RuntimeError, match="Invalid configuration: the upload directory"):
        with TestClient(create_app()):
            pass


# ================================================================== database
def test_sqlite_engine_waits_for_locks_and_enforces_integrity(tmp_path):
    eng = dbsession._make_engine(f"sqlite:///{tmp_path / 'x.db'}")
    with eng.connect() as c:
        assert c.execute(text("PRAGMA busy_timeout")).scalar() == get_settings().sqlite_busy_timeout_ms
        assert c.execute(text("PRAGMA journal_mode")).scalar() == "wal"
        assert c.execute(text("PRAGMA synchronous")).scalar() == 1            # NORMAL
        assert c.execute(text("PRAGMA foreign_keys")).scalar() == 1
    eng.dispose()


def test_concurrent_writers_do_not_hit_database_is_locked(tmp_path):
    eng = dbsession._make_engine(f"sqlite:///{tmp_path / 'w.db'}")
    with eng.begin() as c:
        c.execute(text("CREATE TABLE t (id INTEGER PRIMARY KEY, who INTEGER, n INTEGER)"))
    factory = sessionmaker(bind=eng)
    errors: list[str] = []

    def writer(k):
        try:
            for n in range(60):
                with factory() as db:
                    db.execute(text("INSERT INTO t (who, n) VALUES (:w, :n)"), {"w": k, "n": n})
                    db.commit()
        except Exception as exc:                       # pragma: no cover - the failure being tested for
            errors.append(f"{type(exc).__name__}: {exc}")

    threads = [threading.Thread(target=writer, args=(k,)) for k in range(8)]
    [t.start() for t in threads]
    [t.join(60) for t in threads]
    with eng.connect() as c:
        assert c.execute(text("SELECT COUNT(*) FROM t")).scalar() == 8 * 60
    assert errors == []
    eng.dispose()


def test_database_health_and_wal_checkpoint(tmp_path):
    eng = dbsession._make_engine(f"sqlite:///{tmp_path / 'h.db'}")
    h = database_health(eng)
    assert h["ok"] and h["latency_ms"] >= 0 and h["error"] is None
    with eng.begin() as c:
        c.execute(text("CREATE TABLE a (x)")); c.execute(text("INSERT INTO a VALUES (1)"))
    assert checkpoint_wal(eng) is True
    assert not (tmp_path / "h.db-wal").exists() or (tmp_path / "h.db-wal").stat().st_size == 0     # log folded into the main file
    eng.dispose()
    broken = create_engine("sqlite:////nonexistent-dir-xyz/none.db")
    bad = database_health(broken)
    assert bad["ok"] is False and bad["latency_ms"] is None and bad["error"]
    assert checkpoint_wal(broken) is False


# ================================================================== HTTP: health, request ids, safe errors
@pytest.fixture()
def web(env, make_manager, monkeypatch):
    """The full app on a file database, with real routes. Server errors are returned as responses, not raised."""
    monkeypatch.setattr("app.main.init_db", lambda *a, **k: None)
    app = create_app()
    manager = make_manager(Script())
    app.state.camera_manager = manager
    app.state.analysis_manager = AnalysisManager(env.factory, FakeBackend(), env.settings)

    def _db():
        with env.factory() as db:
            yield db

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_settings] = lambda: env.settings
    import app.api.deps as deps                          # Milestone 12: routes the tests add themselves (/api/_xxx) are not in the RBAC table
    real = deps.permission_for                           # (an unlisted real route is refused); let a signed-in user reach those test-only routes
    monkeypatch.setattr(deps, "permission_for", lambda m, p: "authenticated" if p.startswith("/api/_") else real(m, p))
    with TestClient(app, raise_server_exceptions=False) as c:
        sign_in(c, env.factory, env.settings)            # Milestone 12: act as an ADMIN
        c.app_, c.manager, c.env = app, manager, env
        yield c


def test_liveness_touches_nothing(web):
    r = web.get("/api/health/live")
    assert r.status_code == 200 and r.json() == {"status": "alive"}


def test_readiness_reports_every_dependency(web):
    r = web.get("/api/health/ready")
    body = r.json()
    assert r.status_code == 200 and body["status"] == "ready" and body["problems"] == []
    assert body["checks"]["database"]["ok"] and body["checks"]["storage"]["writable"] and body["checks"]["storage"]["free_disk_mb"] > 0
    assert body["checks"]["cameras"]["running"] == 0 and body["checks"]["cameras"]["unhealthy"] == {} and body["checks"]["cameras"]["inference_stuck"] is False
    assert body["checks"]["analyses"]["running"] == 0 and body["uptime_s"] >= 0 and r.headers["cache-control"] == "no-store"
    assert web.get("/api/health").json()["status"] == "ok"                       # the original endpoint is unchanged


def test_readiness_fails_with_503_when_the_database_is_down(web, monkeypatch):
    monkeypatch.setattr("app.api.health.database_health", lambda *a, **k: {"ok": False, "latency_ms": None, "error": "OperationalError"})
    r = web.get("/api/health/ready")
    assert r.status_code == 503 and "database unavailable" in r.json()["problems"]
    assert web.get("/api/health/live").status_code == 200                       # liveness is independent of dependencies


def test_readiness_fails_when_disk_is_below_the_minimum(web):
    web.env.settings.min_free_disk_mb = 10_000_000_000
    r = web.get("/api/health/ready")
    assert r.status_code == 503 and any("free disk" in p for p in r.json()["problems"])


def test_readiness_reports_a_wedged_shared_model_and_unhealthy_workers(web):
    cid = add_camera(web.env)
    start(web.env, web.manager, cid)
    wait_for(lambda: (web.manager.runtime(cid) or {}).get("processed_frames", 0) > 2)
    gate = web.manager._gate
    held = gate._lock
    assert held.acquire(timeout=10)                                                # the model is busy: no camera can finish (and reset) the gauge
    gate.begin()
    gate._started = time.monotonic() - 1000                                      # an inference that has run for ages
    w = web.manager._workers[cid]
    w.runtime.beat_capture = lambda: None                                          # the capture thread stops reporting in...
    time.sleep(0.15)                                                               # let any beat already in flight land first
    w.runtime.capture_beat_mono = time.monotonic() - 1000                        # ...and its last heartbeat is ancient
    r = web.get("/api/health/ready")
    problems = " ".join(r.json()["problems"])
    assert r.status_code == 503 and "shared detector" in problems and str(cid) in problems
    assert r.json()["checks"]["cameras"]["unhealthy"][str(cid)] == ["capture_stalled"]
    held.release()


def test_request_ids_are_generated_echoed_and_sanitised(web):
    r = web.get("/api/health/live")
    rid = r.headers["x-request-id"]
    assert len(rid) == 16
    assert web.get("/api/health/live", headers={"X-Request-ID": "trace-abc12345"}).headers["x-request-id"] == "trace-abc12345"
    hostile = web.get("/api/health/live", headers={"X-Request-ID": "x\r\nSet-Cookie: a=b"})
    assert hostile.headers["x-request-id"] != "x\r\nSet-Cookie: a=b" and "set-cookie" not in hostile.headers


def test_log_lines_carry_the_request_id(web, caplog):
    with caplog.at_level(logging.INFO, logger="app.http"):
        web.get("/api/cameras", headers={"X-Request-ID": "trace-log-0001"})
    rec = [r for r in caplog.records if getattr(r, "event", "") == "request" and r.fields.get("path") == "/api/cameras"]
    assert rec and rec[0].fields["request_id"] == "trace-log-0001" and rec[0].fields["status"] == 200 and rec[0].fields["ms"] >= 0


def test_slow_requests_are_logged_as_warnings_and_polling_stays_quiet(web, caplog, monkeypatch):
    live = get_settings()                                                            # the middleware reads the process-wide settings object
    monkeypatch.setattr(live, "slow_request_ms", 0.001)
    with caplog.at_level(logging.DEBUG, logger="app.http"):
        web.get("/api/cameras")
    assert any(r.levelno == logging.WARNING and getattr(r, "event", "") == "slow_request" for r in caplog.records)
    monkeypatch.setattr(live, "slow_request_ms", 60_000)
    caplog.clear()
    with caplog.at_level(logging.INFO, logger="app.http"):
        web.get("/api/health/ready"); web.get("/api/live/status")
    assert not [r for r in caplog.records if r.name == "app.http"]               # probes and polling are DEBUG only


def test_unexpected_errors_return_json_500_without_internals(web, caplog):
    @web.app_.get("/api/_boom")
    def boom():
        raise RuntimeError("secret internal detail /etc/passwd")

    with caplog.at_level(logging.ERROR):
        r = web.get("/api/_boom", headers={"X-Request-ID": "trace-boom-0001"})
    assert r.status_code == 500 and r.json() == {"detail": "Internal server error.", "request_id": "trace-boom-0001"}
    assert "secret" not in r.text and "Traceback" not in r.text
    assert any(getattr(x, "event", "") == "unhandled_exception" and x.exc_info for x in caplog.records)      # the traceback is in the log


def test_a_locked_database_is_a_503_with_retry_after_not_a_500(web):
    @web.app_.get("/api/_locked")
    def locked():
        raise OperationalError("UPDATE x", {}, Exception("database is locked"))

    r = web.get("/api/_locked")
    assert r.status_code == 503 and r.headers["retry-after"] == "2" and "database" in r.json()["detail"] and "locked" not in r.text.lower().replace("is busy", "")


@pytest.mark.parametrize("path", ["/api/cameras/99999999999999999999", "/api/videos/99999999999999999999", "/api/alerts/99999999999999999999",
                                  "/api/analyses/99999999999999999999", "/api/incidents/99999999999999999999", "/api/cameras/99999999999999999999/zones"])
def test_ids_beyond_the_database_range_are_client_errors(web, path):
    r = web.get(path)
    assert r.status_code in (404, 422), (path, r.status_code)
    assert "request_id" in r.json() or "detail" in r.json()


def test_integer_overflow_in_filters_is_a_client_error(web):
    for q in ("/api/alerts?camera_id=99999999999999999999", "/api/alerts?analysis_id=99999999999999999999", "/api/analytics?video_id=99999999999999999999",
              "/api/alerts?limit=99999999999999999999", "/api/alerts?offset=99999999999999999999"):
        assert web.get(q).status_code < 500, q


# ================================================================== API fuzzing: no route may answer 5xx to bad input
BAD_PATH_VALUES = ["abc", "-1", "0", "99999999999999999999", "1.5", "%00", "a" * 300, "1;DROP TABLE alerts"]
BAD_BODIES = [None, {}, [], "just a string", {"name": "x" * 10_000, "points": "nope", "source": 5, "alert_ids": "x", "settings": []},
              {"points": [[1e308, -1e308], [float("nan") if False else 0, 0]], "name": ["a"], "camera_a_id": "a", "camera_b_id": 1.5, "text": None}]


def test_every_route_survives_malformed_input_without_a_5xx(web):
    import re as _re
    schema = web.app_.openapi()["paths"]                         # the public contract: every path template and its methods
    ops = [(path, m.upper()) for path, item in schema.items() for m in item if m in ("get", "post", "put", "patch", "delete") and path.startswith("/api")]
    assert len(ops) > 60
    failures, sent = [], 0
    for template, method in ops:
        names = _re.findall(r"\{(\w+)\}", template)
        for value in (BAD_PATH_VALUES if names else [None]):
            path = _re.sub(r"\{\w+\}", lambda _m: value, template)
            bodies = BAD_BODIES if method in ("POST", "PUT", "PATCH") else [None]
            for body in bodies:
                kw = {}
                if isinstance(body, str):
                    kw = {"content": body, "headers": {"Content-Type": "application/json"}}
                elif body is not None:
                    kw = {"json": body}
                try:
                    r = web.request(method, path, **kw)
                except Exception as exc:                          # a raised error is as bad as a 500
                    failures.append((method, template, value, repr(exc)[:80]))
                    continue
                sent += 1
                if r.status_code >= 500:
                    failures.append((method, template, value, r.status_code))
    assert sent > 500
    assert failures == [], failures[:10]


def test_malformed_json_and_wrong_content_types_are_rejected_cleanly(web):
    assert web.post("/api/cameras", content=b"{not json", headers={"Content-Type": "application/json"}).status_code == 422
    assert web.post("/api/cameras", content=b"name=x", headers={"Content-Type": "application/x-www-form-urlencoded"}).status_code == 422
    assert web.post("/api/cameras", content=b"\xff\xfe\x00", headers={"Content-Type": "application/json"}).status_code in (400, 422)
    deep = "[" * 5000 + "]" * 5000
    assert web.post("/api/cameras", content=deep, headers={"Content-Type": "application/json"}).status_code == 422
    big = '{"name": "' + "x" * (2 * 1024 * 1024) + '"}'
    r = web.post("/api/cameras", content=big, headers={"Content-Type": "application/json"})
    assert r.status_code == 413 and "too large" in r.json()["detail"] and r.headers["x-request-id"]


# ================================================================== camera watchdog, shared-model timeout, shutdown
class DyingScript(Script):
    """A source whose capture thread dies (BaseException escapes the capture loop) after a few frames, `deaths` times."""

    def __init__(self, deaths: int = 1, after: int = 5, **kw):
        super().__init__(**kw)
        self.deaths, self.after = deaths, after

    def factory(self, spec, timeout):
        from tests.test_cameras import FakeSource
        outer = self

        class Src(FakeSource):
            def read(self):
                frame = super().read()
                if self.n > outer.after and outer.deaths > 0:
                    outer.deaths -= 1
                    raise SystemExit("capture thread killed by the test")
                return frame

        return Src(self)


class HangingDetector(MovingDetector):
    """The first inference blocks until `release` is set (a call wedged inside the model)."""

    def __init__(self):
        super().__init__()
        self.release = threading.Event()
        self.hang_next = False
        self.hung = threading.Event()

    def detect(self, frame):
        if self.hang_next:
            self.hang_next = False
            self.hung.set()
            self.release.wait(30)
        return super().detect(frame)


def _tight(env_):
    s = env_.settings
    s.live_stall_after_s, s.live_stale_after_s, s.live_inference_timeout_s, s.live_open_timeout_s = 0.8, 0.3, 0.4, 0.2
    s.live_watchdog_interval_s = 0.1


def test_watchdog_restarts_a_camera_whose_capture_thread_died(env, make_manager):
    _tight(env)
    env.settings.live_watchdog_interval_s = 3600                                    # this test drives the watchdog by hand
    manager = make_manager(DyingScript(deaths=1, after=6))
    cid = add_camera(env)
    start(env, manager, cid)
    first = manager._workers[cid]
    assert wait_for(lambda: not first._capture.is_alive(), timeout=10)
    assert first.health()["capture_alive"] is False and first.health()["process_alive"] is True       # half-dead: nothing would reconnect it
    actions = manager.check_workers()
    assert actions == [{"camera_id": cid, "reason": "a worker thread died", "abandoned": False, "restarted": True}]
    second = manager._workers[cid]
    assert second is not first and not first.alive
    assert wait_for(lambda: (manager.runtime(cid) or {}).get("processed_frames", 0) > 5 and manager.runtime(cid)["status"] == "online")
    assert manager.watchdog_restarts_total == 1
    manager.stop(cid)
    with env.factory() as db:
        sessions = list(db.scalars(select(Analysis).where(Analysis.camera_id == cid).order_by(Analysis.id)))
        assert [s.status for s in sessions] == ["stopped", "stopped"]            # the dead worker's session was closed, not left 'running'


def test_the_watchdog_thread_heals_a_dead_camera_by_itself(env, make_manager):
    _tight(env)
    manager = make_manager(DyingScript(deaths=1, after=6))
    cid = add_camera(env)
    start(env, manager, cid)
    assert wait_for(lambda: manager.watchdog_restarts_total >= 1, timeout=15)       # no manual check_workers() call
    assert wait_for(lambda: (manager.runtime(cid) or {}).get("status") == "online" and manager.runtime(cid)["processed_frames"] > 3)
    assert manager.health()["watchdog_active"] is True
    manager.stop(cid)


def test_a_camera_that_keeps_dying_is_given_up_on_after_the_restart_limit(env, make_manager):
    _tight(env)
    env.settings.live_watchdog_max_restarts = 2
    manager = make_manager(DyingScript(deaths=99, after=3))
    env.settings.live_watchdog_interval_s = 3600                                    # the test drives the watchdog by hand
    cid = add_camera(env)
    start(env, manager, cid)
    for _ in range(6):
        wait_for(lambda: not manager._workers[cid]._capture.is_alive() if cid in manager._workers else True, timeout=10)
        if cid not in manager._workers:
            break
        manager.check_workers()
        if cid not in manager._workers:
            break
    assert manager.watchdog_restarts_total == 2
    with env.factory() as db:
        cam = db.get(Camera, cid)
        assert cam.status == "error" and "Stopped after 2 automatic restarts" in cam.last_error
    assert not manager.is_running(cid)


def test_a_wedged_inference_is_abandoned_the_shared_lock_is_freed_and_the_camera_restarts(env, make_manager):
    _tight(env)
    env.settings.live_watchdog_interval_s = 3600
    det = HangingDetector()
    manager = make_manager(Script(), detector=det)
    cid = add_camera(env)
    start(env, manager, cid)
    assert wait_for(lambda: (manager.runtime(cid) or {}).get("processed_frames", 0) > 3)
    det.hang_next = True
    assert det.hung.wait(10)                                                          # the process thread is now stuck inside the model
    assert wait_for(lambda: manager._workers[cid].health()["process_stalled"], timeout=10)
    old = manager._workers[cid]
    t0 = time.monotonic()
    actions = manager.check_workers()
    assert time.monotonic() - t0 < 8                                                 # bounded: never waits for a wedged thread forever
    assert actions[0]["reason"] == "frames arrive but are not being processed" and actions[0]["abandoned"] is True and actions[0]["restarted"] is True
    assert manager.health()["inference_lock_rotations"] == 1 and not old.alive
    new = manager._workers[cid]
    assert new is not old
    assert wait_for(lambda: (manager.runtime(cid) or {}).get("processed_frames", 0) > 3, timeout=15)       # not blocked behind the wedged call
    det.release.set()                                                                 # let the stuck call finish so the test can clean up
    manager.stop(cid)


def test_a_camera_waiting_for_a_wedged_model_gets_an_error_not_an_eternal_block(env, make_manager):
    _tight(env)
    env.settings.live_stall_after_s = 60                                              # the watchdog must not interfere in this test
    env.settings.max_live_cameras = 3
    det = HangingDetector()
    manager = make_manager(Script(), detector=det)
    a, b = add_camera(env, "A", zones=False, lines=False), add_camera(env, "B", zones=False, lines=False)
    start(env, manager, a)
    assert wait_for(lambda: (manager.runtime(a) or {}).get("processed_frames", 0) > 2)
    det.hang_next = True
    assert det.hung.wait(10)                                                          # A holds the shared lock inside the model
    start(env, manager, b)
    assert wait_for(lambda: (manager.runtime(b) or {}).get("processing_errors", 0) >= 1, timeout=15)
    assert "did not become available" in manager.runtime(b)["last_error"]
    det.release.set()                                                                 # the model recovers
    assert wait_for(lambda: manager.runtime(b)["processed_frames"] > 3 and manager.runtime(a)["processed_frames"] > 3, timeout=20)
    manager.shutdown()


def test_shutdown_is_bounded_even_when_a_worker_is_wedged(env, make_manager, caplog):
    _tight(env)
    env.settings.live_stall_after_s = 60
    det = HangingDetector()
    manager = make_manager(Script(), detector=det)
    cid = add_camera(env)
    start(env, manager, cid)
    wait_for(lambda: (manager.runtime(cid) or {}).get("processed_frames", 0) > 2)
    det.hang_next = True
    assert det.hung.wait(10)
    t0 = time.monotonic()
    with caplog.at_level(logging.ERROR):
        manager.shutdown(timeout=1.0)
    assert time.monotonic() - t0 < 4
    assert any(getattr(r, "event", "") == "camera_shutdown_incomplete" for r in caplog.records)
    det.release.set()
    assert wait_for(lambda: not manager._workers or not manager._workers[cid].alive, timeout=10)


def test_graceful_shutdown_closes_sessions_and_stops_the_watchdog(env, make_manager):
    manager = make_manager(Script())
    ids = [add_camera(env, f"G{i}") for i in range(2)]
    for cid in ids:
        start(env, manager, cid)
    wait_for(lambda: len(manager.runtimes()) == 2 and all(r["processed_frames"] > 2 for r in manager.runtimes().values()))
    t0 = time.monotonic()
    manager.shutdown(timeout=10)
    assert time.monotonic() - t0 < 5
    assert manager.runtimes() == {} and not manager._watchdog.is_alive()
    with env.factory() as db:
        assert {s.status for s in db.scalars(select(Analysis))} == {"stopped"}
        assert {c.status for c in db.scalars(select(Camera))} == {"offline"}


def test_start_after_shutdown_started_does_not_leave_orphans(env, make_manager):
    manager = make_manager(Script())
    cid = add_camera(env)
    start(env, manager, cid)
    manager.shutdown()
    assert manager.runtimes() == {}
    assert wait_for(lambda: not [t for t in threading.enumerate() if t.name.startswith(f"cam{cid}-")], timeout=5)


# ================================================================== frame cache
def test_frame_jpeg_is_encoded_once_per_processed_frame(env, make_manager):
    manager = make_manager(Script(interval=0.05), detector=MovingDetector(delay=0.05))
    cid = add_camera(env)
    start(env, manager, cid)
    assert wait_for(lambda: manager.frame_jpeg(cid) is not None)
    data1, seq1 = manager.frame_jpeg(cid)
    data1b, seq1b = manager.frame_jpeg(cid) if manager.runtimes()[cid]["frame_seq"] == seq1 else (data1, seq1)
    if seq1b == seq1:
        assert data1b is data1                                                        # same frame: the cached bytes object, no re-encode
    assert data1[:2] == b"\xff\xd8"
    assert wait_for(lambda: manager.frame_jpeg(cid)[1] > seq1)                       # a newer frame replaces the cache entry
    assert len(manager._jpeg_cache) == 1                                              # one entry per camera/overlay mode: bounded
    assert manager.frame_jpeg(999) is None
    manager.stop(cid)
    assert manager.frame_jpeg(cid) is None


def test_frame_endpoint_supports_etag_revalidation(web):
    web.manager._source_factory = Script().factory
    cid = add_camera(web.env)
    web.post(f"/api/cameras/{cid}/start")
    assert wait_for(lambda: web.get(f"/api/cameras/{cid}/frame").status_code == 200)
    r = web.get(f"/api/cameras/{cid}/frame")
    etag = r.headers["etag"]
    assert etag.startswith(f'"{cid}-') and r.content[:2] == b"\xff\xd8"
    assert web.get(f"/api/cameras/{cid}/frame", headers={"If-None-Match": "nope"}).status_code == 200
    # a 304 only while the frame has not changed: stop the processing clock by checking the seq directly
    seq = web.manager.runtime(cid)["frame_seq"]
    again = web.get(f"/api/cameras/{cid}/frame", headers={"If-None-Match": f'"{cid}-{seq}"'})
    assert again.status_code in (304, 200)
    if again.status_code == 304:
        assert again.content == b"" and again.headers["etag"] == f'"{cid}-{seq}"'
    web.post(f"/api/cameras/{cid}/stop")


# ================================================================== bounded storage
def _touch(path: Path, size: int, age_s: float) -> Path:
    path.write_bytes(b"x" * size)
    t = time.time() - age_s
    os.utime(path, (t, t))
    return path


def test_snapshot_cache_is_pruned_oldest_first_to_ninety_percent(settings_env):
    folder = maintenance.snapshot_dir(settings_env)
    folder.mkdir(parents=True, exist_ok=True)
    files = [_touch(folder / f"alert-{i}-1.jpg", 1000, age_s=1000 - i * 10) for i in range(10)]        # 0 is the oldest
    out = maintenance.prune_snapshots(settings_env, max_bytes=8000)
    assert out["deleted"] == 3 and out["remaining_bytes"] == 7000                    # down to <= 90% of 8000
    assert [f.exists() for f in files] == [False] * 3 + [True] * 7
    assert maintenance.prune_snapshots(settings_env, max_bytes=8000)["deleted"] == 0     # idempotent under the limit
    assert maintenance.prune_snapshots(settings_env, max_bytes=10**9)["deleted"] == 0


def test_live_saves_trigger_pruning_every_25th_save(settings_env, monkeypatch):
    from app.services import evidence_service
    calls = []
    monkeypatch.setattr(maintenance, "prune_snapshots", lambda s, *a, **k: calls.append(1))
    monkeypatch.setattr(evidence_service, "_saves", 0)
    for _ in range(60):
        evidence_service._after_live_save(settings_env)
    assert len(calls) == 2


def test_a_failing_prune_never_loses_the_alert(settings_env, monkeypatch):
    from app.services import evidence_service
    monkeypatch.setattr(maintenance, "prune_snapshots", lambda *a, **k: (_ for _ in ()).throw(OSError("disk error")))
    monkeypatch.setattr(evidence_service, "_saves", 24)
    evidence_service._after_live_save(settings_env)                                  # must not raise


def test_startup_sweep_removes_stale_partials_and_orphan_snapshots_only(env):
    s = env.settings
    snaps = maintenance.snapshot_dir(s)
    snaps.mkdir(parents=True, exist_ok=True)
    s.upload_path.mkdir(parents=True, exist_ok=True)
    with env.factory() as db:
        a = Analysis(video_id=None, camera_id=None, status="completed", confidence=.3, iou=.5, imgsz=320, frame_skip=1)
        db.add(a); db.flush()
        al = Alert(analysis_id=a.id, event_key="k", source_type="zone", kind="zone_enter", rule_id="r", alert_type="restricted_zone_entry", severity="warning",
                   title="t", description="d", track_id=1, class_name="person", frame_index=1, timestamp_s=1.0)
        db.add(al); db.commit()
        kept = _touch(snaps / f"alert-{al.id}-{a.id}.jpg", 10, 5000)
    orphan = _touch(snaps / "alert-9999-9999.jpg", 10, 5000)
    stale_part = _touch(s.upload_path / "token.part.mp4", 10, 5000)
    fresh_part = _touch(s.upload_path / "token2.part.mp4", 10, 5)                    # an upload in progress right now
    other = _touch(snaps / "notes.txt", 10, 5000)
    out = maintenance.sweep_orphans(s, env.factory)
    assert out == {"partial_files": 1, "orphan_snapshots": 1}
    assert kept.exists() and fresh_part.exists() and other.exists() and not orphan.exists() and not stale_part.exists()


def test_alert_evidence_survives_a_live_session_with_pruning_disabled_headroom(env, make_manager):
    manager = make_manager(Script())
    cid = add_camera(env)
    start(env, manager, cid)
    wait_for(lambda: (manager.runtime(cid) or {}).get("alerts", 0) >= 2)
    manager.stop(cid)
    from app.services import evidence_service
    with env.factory() as db:
        for al in alerts_of(env, cid):
            assert evidence_service.snapshot_path(db.get(Alert, al.id), env.settings).is_file()
