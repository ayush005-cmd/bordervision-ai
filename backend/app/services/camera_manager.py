"""Live camera lifecycle (Milestone 10): start, stop, status, resource limits.

One CameraWorker per running camera, each with its own capture/processing threads, tracker, zone and line monitors and
session row; the only thing cameras share is the detection backend (one YOLO model) behind a single inference lock.
A failing camera therefore affects nobody else. The manager enforces `MAX_LIVE_CAMERAS`, refuses double starts, and shuts
every worker down cleanly (threads joined, OpenCV handles released) on stop and on application shutdown.
"""
from __future__ import annotations

import logging
import os
import threading
import time
from collections import deque
from datetime import datetime, timezone
from typing import Any, Callable

import cv2
import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.logging import log_event
from app.models.analysis import ACTIVE_STATUSES, Analysis
from app.models.camera import Camera
from app.services import camera_service
from app.services.camera_worker import CameraWorker, InferenceGate
from app.services.detection_backend import DetectionBackend
from app.services.errors import ServiceError
from app.services.line_service import enabled_cv_lines_for_camera
from app.services.zone_service import enabled_cv_zones_for_camera
from cv.camera_source import CameraSource, CameraSourceError, SourceSpec, grab_frame
from cv.detector import DetectorError
from cv.tracker import ByteTrackTracker, Tracker, TrackerConfig, TrackerError

try:                                      # psutil ships with the detection stack; the manager works without it
    import psutil
except ImportError:                       # pragma: no cover
    psutil = None

logger = logging.getLogger(__name__)


def _now() -> datetime:
    return datetime.now(timezone.utc)


class CameraManager:
    def __init__(self, session_factory: Callable[[], Session], backend: DetectionBackend, settings: Settings,
                 tracker_factory: Callable[[TrackerConfig], Tracker] = ByteTrackTracker,
                 source_factory: Callable[[SourceSpec, float], CameraSource] | None = None):
        self._session_factory, self._backend, self._settings = session_factory, backend, settings
        self._tracker_factory = tracker_factory
        self._source_factory = source_factory
        self._workers: dict[int, CameraWorker] = {}
        self._lock = threading.Lock()
        self._gate = InferenceGate()
        self._restarts: dict[int, deque[float]] = {}      # watchdog restart times per camera (monotonic)
        self._watchdog: threading.Thread | None = None
        self._watchdog_stop = threading.Event()
        self._jpeg_cache: dict[tuple[int, bool], tuple[int, bytes]] = {}   # (camera, annotated) -> (frame_seq, jpeg)
        self._jpeg_lock = threading.Lock()
        self.watchdog_restarts_total = 0
        self._proc = psutil.Process(os.getpid()) if psutil else None
        if self._proc:
            self._proc.cpu_percent(None)     # prime: the next call reports usage since this one

    # ------------------------------------------------------------------ lifecycle
    def _reap(self) -> None:
        for cid in [c for c, w in self._workers.items() if not w.alive]:
            del self._workers[cid]

    def is_running(self, camera_id: int) -> bool:
        with self._lock:
            self._reap()
            return camera_id in self._workers

    def start(self, db: Session, camera_id: int) -> dict[str, Any]:
        camera = camera_service.get_camera(db, camera_id)
        if not camera.enabled:
            raise ServiceError("This camera is disabled. Enable it before starting it.", 409)
        self._backend.preflight()
        spec = camera_service.build_spec(db, camera, self._settings)
        tracker_cfg = self._settings.tracker_config
        try:
            self._tracker_factory(tracker_cfg)               # fail fast if tracking is unusable
        except TrackerError as exc:
            raise ServiceError(f"Tracking is unavailable: {exc}", 503) from exc
        cam_settings = camera.settings or {}
        det_cfg = camera_service.detector_config(cam_settings, self._settings)
        max_fps = float(cam_settings.get("max_fps", self._settings.live_max_fps))
        zones = enabled_cv_zones_for_camera(db, camera.id)
        lines = enabled_cv_lines_for_camera(db, camera.id)
        try:
            detector = self._backend.create_detector(det_cfg)
        except DetectorError as exc:
            raise ServiceError(f"Detection is unavailable: {exc}", 503) from exc

        with self._lock:
            self._reap()
            if camera.id in self._workers:
                raise ServiceError("This camera is already running.", 409)
            if len(self._workers) >= self._settings.max_live_cameras:
                raise ServiceError(f"At most {self._settings.max_live_cameras} cameras can run at the same time. Stop one first.", 409)
            session = Analysis(
                video_id=None, camera_id=camera.id, status="running", model_name=self._backend.model_name, device=det_cfg.device,
                confidence=det_cfg.confidence, iou=det_cfg.iou, imgsz=det_cfg.imgsz, frame_skip=1, started_at=_now(),
                tracking_enabled=True, tracker_name="bytetrack", tracker_settings=tracker_cfg.as_dict())
            if zones:
                session.zone_monitoring, session.zone_settings = True, self._settings.zone_config.as_dict()
                session.zones_used = [{"id": z.id, "name": z.name, "points": [list(p) for p in z.polygon]} for z in zones]
            if lines:
                session.line_monitoring, session.line_settings = True, self._settings.line_config.as_dict()
                session.lines_used = [{"id": ln.id, "name": ln.name, "points": [list(ln.p1), list(ln.p2)]} for ln in lines]
            db.add(session)
            camera.status, camera.last_error = "connecting", None
            db.commit()
            worker = CameraWorker(
                camera=camera, analysis_id=session.id, spec=spec, detector=detector,
                tracker_factory=lambda: self._tracker_factory(tracker_cfg), zones=zones, lines=lines, settings=self._settings,
                session_factory=self._session_factory, gate=self._gate, max_fps=max_fps,
                **({"source_factory": self._source_factory} if self._source_factory else {}))
            self._workers[camera.id] = worker
            worker.start()
            self._ensure_watchdog()
        log_event(logger, logging.INFO, "camera_started", camera_id=camera.id, source_type=camera.source_type,
                  zones=len(zones), lines=len(lines), max_fps=max_fps, session_id=session.id)
        return worker.snapshot()

    def stop(self, camera_id: int, timeout: float = 12.0) -> bool:
        """Ask a camera to stop and wait for its threads. True when it ended (or was not running)."""
        with self._lock:
            worker = self._workers.get(camera_id)
        if worker is None:
            return True
        worker.request_stop()
        ended = worker.join(timeout)
        with self._lock:
            self._reap()
        return ended

    def shutdown(self, timeout: float = 15.0) -> None:
        self._watchdog_stop.set()                         # no restarts while shutting down
        if self._watchdog is not None and self._watchdog is not threading.current_thread():
            self._watchdog.join(2.0)
        with self._lock:
            workers = list(self._workers.values())
        for w in workers:
            w.request_stop()
        deadline = time.monotonic() + timeout
        for w in workers:
            w.join(max(0.0, deadline - time.monotonic()))
        with self._lock:
            self._reap()
            self._jpeg_cache.clear()
        stuck = [w.camera_id for w in workers if w.alive]
        if stuck:
            log_event(logger, logging.ERROR, "camera_shutdown_incomplete", cameras=stuck, timeout_s=timeout)

    def reset_after_restart(self) -> int:
        """No worker survives a restart: close live sessions left 'running' and clear stale camera states."""
        with self._session_factory() as db:
            rows = list(db.scalars(select(Analysis).where(Analysis.status.in_(ACTIVE_STATUSES), Analysis.camera_id.is_not(None))))
            for row in rows:
                row.status, row.finished_at = "stopped", _now()
                row.error = "The server restarted while this camera was running."
            for cam in db.scalars(select(Camera)):
                cam.status = "disabled" if not cam.enabled else "offline"
            db.commit()
            return len(rows)

    # ------------------------------------------------------------------ state
    def runtime(self, camera_id: int) -> dict[str, Any] | None:
        with self._lock:
            w = self._workers.get(camera_id)
        return w.snapshot() if w else None

    def runtimes(self) -> dict[int, dict[str, Any]]:
        with self._lock:
            self._reap()
            workers = dict(self._workers)
        return {cid: w.snapshot() for cid, w in workers.items()}

    def frame(self, camera_id: int, annotated: bool = True) -> np.ndarray | None:
        with self._lock:
            w = self._workers.get(camera_id)
        if w is None:
            return None
        raw, ann, _ = w.runtime.frames()
        return ann if annotated else raw

    def frame_jpeg(self, camera_id: int, annotated: bool = True, quality: int = 70) -> tuple[bytes, int] | None:
        """JPEG of the latest frame, encoded once per processed frame however many viewers poll it. -> (bytes, frame_seq)."""
        with self._lock:
            w = self._workers.get(camera_id)
        if w is None:
            return None
        raw, ann, seq = w.runtime.frames()
        img = ann if annotated else raw
        if img is None:
            return None
        key = (camera_id, annotated)
        with self._jpeg_lock:
            hit = self._jpeg_cache.get(key)
            if hit is not None and hit[0] == seq:
                return hit[1], seq
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, quality])
        if not ok:
            return None
        data = buf.tobytes()
        with self._jpeg_lock:
            self._jpeg_cache[key] = (seq, data)           # one entry per camera: memory stays bounded
        return data, seq

    # ------------------------------------------------------------------ watchdog
    def _ensure_watchdog(self) -> None:
        if self._watchdog is not None and self._watchdog.is_alive():
            return
        self._watchdog_stop.clear()
        self._watchdog = threading.Thread(target=self._watchdog_main, name="camera-watchdog", daemon=True)
        self._watchdog.start()

    def _watchdog_main(self) -> None:
        interval = self._settings.live_watchdog_interval_s
        while not self._watchdog_stop.wait(interval):
            try:
                self.check_workers()
            except Exception:                              # the supervisor itself must never die
                logger.error("Camera watchdog pass failed", exc_info=True)

    def check_workers(self) -> list[dict[str, Any]]:
        """One watchdog pass: find workers that crashed or stopped making progress and restart them (bounded).
        Returns what it did (also logged), which keeps the behaviour directly testable."""
        actions: list[dict[str, Any]] = []
        with self._lock:
            workers = list(self._workers.items())
        for cid, w in workers:
            h = w.health()
            if h["stop_requested"]:
                continue
            reason = None
            if h["capture_alive"] != h["process_alive"]:
                reason = "a worker thread died"
            elif h["capture_stalled"]:
                reason = "capture is blocked in the video source"
            elif h["process_stalled"]:
                reason = "frames arrive but are not being processed"
            if reason:
                actions.append(self._recover(cid, w, reason))
        return actions

    def _recover(self, camera_id: int, worker: CameraWorker, reason: str) -> dict[str, Any]:
        now = time.monotonic()
        window = self._settings.live_watchdog_window_s
        history = self._restarts.setdefault(camera_id, deque())
        while history and now - history[0] > window:
            history.popleft()
        log_event(logger, logging.ERROR, "camera_watchdog_triggered", camera_id=camera_id, reason=reason, recent_restarts=len(history))
        worker.request_stop()
        ended = worker.join(self._settings.live_open_timeout_s + 4.0)
        if not ended:                                      # a thread blocked in C code cannot be killed: abandon it, never wait forever
            log_event(logger, logging.ERROR, "camera_worker_abandoned", camera_id=camera_id, reason=reason)
            worker.abandon()
            self._gate.rotate()                            # the wedged call may hold the shared lock for ever; free the other cameras
        with self._lock:
            if self._workers.get(camera_id) is worker:
                del self._workers[camera_id]
        action = {"camera_id": camera_id, "reason": reason, "abandoned": not ended}
        if len(history) >= self._settings.live_watchdog_max_restarts or self._watchdog_stop.is_set():
            self._mark_error(camera_id, f"Stopped after {len(history)} automatic restarts within {int(window)} s. Last cause: {reason}.")
            action["restarted"] = False
            return action
        history.append(now)
        self.watchdog_restarts_total += 1
        try:
            with self._session_factory() as db:
                self.start(db, camera_id)
            action["restarted"] = True
        except Exception as exc:                           # e.g. the camera was deleted meanwhile
            self._mark_error(camera_id, f"Automatic restart failed: {type(exc).__name__}")
            action["restarted"] = False
        return action

    def _mark_error(self, camera_id: int, message: str) -> None:
        try:
            with self._session_factory() as db:
                cam = db.get(Camera, camera_id)
                if cam is not None:
                    cam.status, cam.last_error = "error", message[:300]
                    db.commit()
        except Exception:
            logger.warning("Could not record the error state of camera %s", camera_id, exc_info=True)

    def health(self) -> dict[str, Any]:
        """Worker-level health for /api/health/ready: unhealthy workers, the shared inference gauge, watchdog totals."""
        with self._lock:
            workers = list(self._workers.items())
        unhealthy = {}
        for cid, w in workers:
            h = w.health()
            problems = [k for k in ("capture_stalled", "process_stalled") if h[k]]
            if h["capture_alive"] != h["process_alive"] and not h["stop_requested"]:
                problems.append("thread_died")
            if problems:
                unhealthy[cid] = problems
        running_for = self._gate.running_for_s
        return {"running": len(workers), "unhealthy": unhealthy, "inference_running_for_s": None if running_for is None else round(running_for, 1),
                "inference_stuck": running_for is not None and running_for > self._settings.live_inference_timeout_s * 2,
                "inferences_completed": self._gate.completed, "inference_lock_rotations": self._gate.rotations, "watchdog_restarts_total": self.watchdog_restarts_total,
                "watchdog_active": bool(self._watchdog and self._watchdog.is_alive())}

    def probe(self, db: Session, camera_id: int) -> dict[str, Any]:
        """Try to connect once (no processing). Records the frame size on success; errors are credential-free."""
        camera = camera_service.get_camera(db, camera_id)
        if self.is_running(camera_id):
            rt = self.runtime(camera_id) or {}
            return {"ok": rt.get("status") == "online", "width": camera.width, "height": camera.height, "error": None, "note": "Camera is running."}
        spec = camera_service.build_spec(db, camera, self._settings)
        try:
            frame, info = grab_frame(spec, self._settings.live_open_timeout_s)
        except CameraSourceError as exc:
            msg = camera_service.redact_text(str(exc), camera)
            camera.last_error = msg[:300]
            db.commit()
            return {"ok": False, "width": camera.width, "height": camera.height, "error": msg}
        camera.width, camera.height, camera.last_error = info.width, info.height, None
        db.commit()
        return {"ok": True, "width": info.width, "height": info.height, "fps": info.fps, "error": None}

    def still(self, db: Session, camera_id: int) -> np.ndarray:
        """One raw frame for drawing zones: the live frame if running, otherwise a one-off connection."""
        camera = camera_service.get_camera(db, camera_id)
        frame = self.frame(camera_id, annotated=False)
        if frame is not None:
            return frame
        spec = camera_service.build_spec(db, camera, self._settings)
        try:
            frame, info = grab_frame(spec, self._settings.live_open_timeout_s)
        except CameraSourceError as exc:
            raise ServiceError(camera_service.redact_text(str(exc), camera) or "The camera is not reachable.", 502) from None
        if (camera.width, camera.height) != (info.width, info.height):
            camera.width, camera.height = info.width, info.height
            db.commit()
        return frame

    def live_status(self, db: Session) -> dict[str, Any]:
        cams = list(db.scalars(select(Camera)))
        rts = self.runtimes()
        states = {"online": 0, "connecting": 0, "offline": 0, "error": 0, "disabled": 0}
        for c in cams:
            st = rts[c.id]["status"] if c.id in rts else ("disabled" if not c.enabled else (c.status if c.status == "error" else "offline"))
            states[st] = states.get(st, 0) + 1
        fps = [r["processing_fps"] for r in rts.values() if r["processing_fps"] is not None]
        behind = [cid for cid, r in rts.items() if r["status"] == "online" and ((r["drop_ratio"] or 0) > 0.5)]
        load1 = os.getloadavg()[0] if hasattr(os, "getloadavg") else None
        cpus = os.cpu_count() or 1
        resources: dict[str, Any] = {"cpu_count": cpus, "load_avg_1m": round(load1, 2) if load1 is not None else None}
        if self._proc is not None:
            try:
                with self._proc.oneshot():
                    resources.update({"process_cpu_percent": round(self._proc.cpu_percent(None), 1),
                                      "process_rss_mb": round(self._proc.memory_info().rss / 1048576, 1), "threads": self._proc.num_threads()})
                resources["system_memory_percent"] = round(psutil.virtual_memory().percent, 1)
            except Exception:                                   # pragma: no cover - platform specific
                pass
        level = "normal"
        if behind or (load1 is not None and load1 / cpus > 1.5):
            level = "high"
        elif rts and load1 is not None and load1 / cpus > 1.0:
            level = "elevated"
        return {
            "cameras": {"total": len(cams), "enabled": sum(1 for c in cams if c.enabled), "running": len(rts), **states},
            "aggregate": {"processing_fps": round(sum(fps), 2) if fps else None,
                          "processed_frames": sum(r["processed_frames"] for r in rts.values()),
                          "dropped_frames": sum(r["dropped_frames"] for r in rts.values()),
                          "active_tracks": sum(r["active_tracks"] for r in rts.values()),
                          "alerts": sum(r["alerts"] for r in rts.values()),
                          "reconnects": sum(r["total_reconnects"] for r in rts.values())},
            "limits": {"max_live_cameras": self._settings.max_live_cameras, "default_max_fps": self._settings.live_max_fps},
            "resources": resources,
            "pressure": {"level": level, "falling_behind": sorted(behind),
                         "basis": "high when a running camera drops over half its frames or the 1-minute load average exceeds 1.5 per CPU; "
                                  "elevated above 1.0 per CPU while cameras run"},
        }
