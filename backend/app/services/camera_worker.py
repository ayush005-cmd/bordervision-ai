"""One live camera: capture, process, report (Milestone 10).

    capture thread:  CameraSource.read()  ->  LatestFrameBuffer (holds ONE frame; an unread frame is replaced = dropped)
    process thread:  buffer -> DetectionPipeline -> TrackingPipeline -> ZoneMonitor / LineMonitor -> alerts -> runtime

The processing path reuses the recorded-video components unchanged: `_LiveFrameSource` is a frame source for the same
`DetectionPipeline` / `TrackingPipeline` the recorded analyses use, and zone/line events go through the same
`alert_rules` -> `alert_service.create_alerts` path as Milestone 8 (one alert system, not two).

Why this keeps a slow machine safe: the buffer is bounded to one frame, so memory never grows; when processing falls behind,
the newest frame replaces the unread one (counted as `dropped`) instead of queueing latency; detection is serialised by one
lock shared by all cameras, so N cameras share the inference capacity rather than oversubscribing the CPU.

A camera that cannot be reached is retried with exponential backoff (status `connecting` / `offline`) and only becomes `error`
after `live_max_reconnect_attempts`; an exception in one camera's thread is caught there and never touches another camera.
"""
from __future__ import annotations

import logging
import math
import re
import threading
import time
from collections import deque
from datetime import datetime, timezone
from types import SimpleNamespace
from typing import Any, Callable

import numpy as np
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.logging import log_event
from app.models.analysis import Analysis
from app.models.camera import Camera
from app.services import alert_service, evidence_service
from app.services.alert_rules import Severity, events_from_analysis
from app.services.analysis_manager import AnalysisManager
from cv.annotate import draw_lines, draw_tracks, draw_zones
from cv.camera_source import CameraSource, CameraSourceError, SourceSpec
from cv.detector import DetectorError
from cv.line_monitor import Line, LineError, LineMonitor
from cv.pipeline import DetectionPipeline, TrackingPipeline
from cv.tracker import Tracker, TrackerError
from cv.video_source import Frame, VideoInfo
from cv.zone_monitor import Zone, ZoneError, ZoneMonitor

logger = logging.getLogger(__name__)

FPS_WINDOW_S = 5.0
MAX_CONSECUTIVE_PROCESSING_ERRORS = 5
RECENT_EVENTS = 30


def _now() -> datetime:
    return datetime.now(timezone.utc)


class LatestFrameBuffer:
    """Holds at most one frame. `put` replaces an unread frame (and counts the drop); `get` waits for the next one."""

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._item: tuple[np.ndarray, float] | None = None
        self.dropped = 0
        self.captured = 0

    def put(self, image: np.ndarray, captured_at: float) -> None:
        with self._cond:
            if self._item is not None:
                self.dropped += 1
            self._item = (image, captured_at)
            self.captured += 1
            self._cond.notify()

    def get(self, timeout: float) -> tuple[np.ndarray, float] | None:
        with self._cond:
            if self._item is None:
                self._cond.wait(timeout)
            item, self._item = self._item, None
            return item

    def clear(self) -> None:
        with self._cond:
            self._item = None


class CameraRuntime:
    """Thread-safe live state of one camera (what the health panel and the monitoring grid read)."""

    def __init__(self, camera_id: int, name: str, stale_after_s: float, target_fps: float):
        self.camera_id, self.name = camera_id, name
        self._lock = threading.Lock()
        self._stale_after = stale_after_s
        self.target_fps = target_fps
        self.status = "connecting"
        self.started_at = _now()
        self.started_mono = time.monotonic()
        self.captured = self.processed = self.dropped = 0
        self.reconnect_attempts = 0          # consecutive, reset by the first frame after a reconnect
        self.total_reconnects = 0
        self.errors = 0
        self.last_error: str | None = None
        self.last_frame_mono: float | None = None
        self.last_processed_mono: float | None = None     # watchdog heartbeats (monotonic)
        self.capture_beat_mono = time.monotonic()
        self.process_beat_mono = time.monotonic()
        self.last_seen_at: datetime | None = None
        self._processed_times: deque[float] = deque(maxlen=2000)
        self._captured_times: deque[float] = deque(maxlen=2000)
        self.active_tracks = self.total_tracks = 0
        self.inference_ms = self.tracking_ms = self.latency_ms = 0.0
        self.latency_max_ms = 0.0
        self.frame_size: tuple[int, int] | None = None
        self.events_total = self.alerts_created = self.alerts_suppressed = 0
        self.recent: deque[dict] = deque(maxlen=RECENT_EVENTS)
        self._raw: np.ndarray | None = None
        self._annotated: np.ndarray | None = None
        self._frame_seq = 0
        self.zone_occupancy: dict[str, int] = {}

    # --- writers
    def set_status(self, status: str, error: str | None = None) -> None:
        with self._lock:
            self.status = status
            if error is not None:
                self.last_error = error

    def beat_capture(self) -> None:
        self.capture_beat_mono = time.monotonic()

    def beat_process(self) -> None:
        self.process_beat_mono = time.monotonic()

    def note_capture(self, image: np.ndarray) -> None:
        now = time.monotonic()
        with self._lock:
            self.captured += 1
            self.last_frame_mono = now
            self.last_seen_at = _now()
            self._captured_times.append(now)
            self._raw = image
            self.frame_size = (image.shape[1], image.shape[0])

    def note_processed(self, *, tracks: int, total: int, inference_ms: float, tracking_ms: float, latency_ms: float,
                       raw: np.ndarray, annotated: np.ndarray, occupancy: dict[str, int]) -> None:
        now = time.monotonic()
        self.process_beat_mono = self.last_processed_mono = now
        with self._lock:
            self.processed += 1
            self._processed_times.append(now)
            self.active_tracks, self.total_tracks = tracks, total
            a = 0.1 if self.processed > 1 else 1.0            # exponential moving averages
            self.inference_ms += a * (inference_ms - self.inference_ms)
            self.tracking_ms += a * (tracking_ms - self.tracking_ms)
            self.latency_ms += a * (latency_ms - self.latency_ms)
            self.latency_max_ms = max(self.latency_max_ms, latency_ms)
            self._annotated, self._frame_seq, self.zone_occupancy = annotated, self._frame_seq + 1, occupancy
            self._raw = raw

    def add_error(self, message: str) -> None:
        with self._lock:
            self.errors += 1
            self.last_error = message

    def add_event(self, entry: dict) -> None:
        with self._lock:
            self.events_total += 1
            self.recent.appendleft(entry)

    # --- readers
    def frames(self) -> tuple[np.ndarray | None, np.ndarray | None, int]:
        with self._lock:
            return self._raw, self._annotated, self._frame_seq

    def _rate(self, times: deque[float], now: float) -> float | None:
        recent = [t for t in times if now - t <= FPS_WINDOW_S]
        span = min(FPS_WINDOW_S, now - self.started_mono)
        if len(recent) < 2 or span <= 0:
            return None
        return round((len(recent) - 1) / max(recent[-1] - recent[0], 1e-6), 2)

    def snapshot(self, dropped: int) -> dict[str, Any]:
        now = time.monotonic()
        with self._lock:
            age = None if self.last_frame_mono is None else round(now - self.last_frame_mono, 2)
            status = self.status
            if status == "online" and age is not None and age > self._stale_after:
                status = "offline"        # no frame for too long, even if the capture thread is still blocked in read()
            drop_ratio = round(dropped / self.captured, 3) if self.captured else None
            return {
                "status": status, "uptime_s": round(now - self.started_mono, 1), "started_at": self.started_at.isoformat(),
                "processing_fps": self._rate(self._processed_times, now), "capture_fps": self._rate(self._captured_times, now),
                "target_fps": self.target_fps, "frame_age_s": age,
                "last_seen_at": self.last_seen_at.isoformat() if self.last_seen_at else None,
                "captured_frames": self.captured, "processed_frames": self.processed, "dropped_frames": dropped,
                "drop_ratio": drop_ratio, "active_tracks": self.active_tracks, "total_tracks": self.total_tracks,
                "inference_ms": round(self.inference_ms, 1), "tracking_ms": round(self.tracking_ms, 2),
                "latency_ms": round(self.latency_ms, 1), "latency_max_ms": round(self.latency_max_ms, 1),
                "reconnect_attempts": self.reconnect_attempts, "total_reconnects": self.total_reconnects,
                "processing_errors": self.errors, "last_error": self.last_error,
                "events": self.events_total, "alerts": self.alerts_created, "alerts_suppressed": self.alerts_suppressed,
                "recent_events": list(self.recent)[:10], "zone_occupancy": dict(self.zone_occupancy),
                "frame_size": list(self.frame_size) if self.frame_size else None, "frame_seq": self._frame_seq,
            }


class InferenceGate:
    """The one shared model: a lock plus a gauge of the call in progress.

    `rotate()` swaps in a fresh lock. It is the last resort when a call is wedged inside native code and holds the lock
    forever: that call cannot be killed, but every camera must not stay blocked behind it. (The wedged call may still be running on
    the model; the readiness endpoint reports each rotation so an operator can restart the server.)"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._started: float | None = None
        self._token = 0
        self.completed = 0
        self.rotations = 0

    def acquire(self, timeout: float) -> threading.Lock | None:
        lock = self._lock
        return lock if lock.acquire(timeout=timeout) else None

    def begin(self) -> int:
        self._token += 1
        self._started = time.monotonic()
        return self._token

    def end(self, token: int) -> None:
        if token == self._token:                      # a call that outlived a rotation must not reset the new gauge
            self._started = None
        self.completed += 1

    def rotate(self) -> None:
        self._lock = threading.Lock()
        self._started = None
        self._token += 1
        self.rotations += 1

    @property
    def running_for_s(self) -> float | None:
        started = self._started
        return None if started is None else time.monotonic() - started


class SerializedDetector:
    """Detection calls of all cameras go through one gate: one model, one inference at a time (shared capacity).

    A camera waits at most `timeout_s` for its turn: if the model is wedged, the waiting cameras get a DetectorError, which
    their existing processing-error handling counts and recovers from, instead of every camera blocking forever."""

    def __init__(self, inner: Any, gate: InferenceGate, timeout_s: float = 30.0):
        self._inner, self._gate, self._timeout = inner, gate, timeout_s

    def _guarded(self, fn, *args):
        lock = self._gate.acquire(self._timeout)
        if lock is None:
            raise DetectorError(f"The shared detector did not become available within {self._timeout:g} s (another camera's inference is stuck or the model is overloaded).")
        token = self._gate.begin()
        try:
            return fn(*args)
        finally:
            self._gate.end(token)
            lock.release()

    def detect(self, image: np.ndarray):
        return self._guarded(self._inner.detect, image)

    def warmup(self) -> None:
        if hasattr(self._inner, "warmup"):
            self._guarded(self._inner.warmup)


class _LiveFrameSource:
    """A frame source for the standard pipelines: yields the newest captured frame, at most `max_fps` times a second."""

    def __init__(self, buffer: LatestFrameBuffer, stop: threading.Event, max_fps: float, t0: float, next_index: Callable[[], int],
                 beat: Callable[[], None] = lambda: None):
        self._buffer, self._stop, self._interval, self._t0, self._next_index = buffer, stop, 1.0 / max_fps, t0, next_index
        self._beat = beat      # liveness heartbeat for the watchdog: called every loop turn, also while idle
        self.captured_at = 0.0
        self.info = VideoInfo(0, 0, max_fps, 0, None)

    def open(self) -> VideoInfo:
        return self.info

    def close(self) -> None:
        pass

    @property
    def expected_frames(self) -> None:
        return None

    def frames(self):
        due = 0.0
        while not self._stop.is_set():
            wait = due - time.monotonic()
            if wait > 0 and self._stop.wait(wait):
                return
            self._beat()
            item = self._buffer.get(timeout=0.5)
            if item is None:
                continue
            image, captured_at = item
            self.captured_at = captured_at
            due = time.monotonic() + self._interval
            yield Frame(self._next_index(), captured_at - self._t0, image)


class CameraWorker:
    def __init__(self, *, camera: Camera, analysis_id: int, spec: SourceSpec, detector: Any, tracker_factory: Callable[[], Tracker],
                 zones: list[Zone], lines: list[Line], settings: Settings, session_factory: Callable[[], Session],
                 gate: InferenceGate, max_fps: float,
                 source_factory: Callable[[SourceSpec, float], CameraSource] = lambda spec, t: CameraSource(spec, open_timeout_s=t)):
        self.camera_id, self.name, self.analysis_id = camera.id, camera.name, analysis_id
        self._secrets = (camera.auth_user, camera.auth_password)
        self._spec, self._settings, self._session_factory = spec, settings, session_factory
        self._detector = SerializedDetector(detector, gate, settings.live_inference_timeout_s)
        self._tracker_factory, self._zones, self._lines = tracker_factory, zones, lines
        self._source_factory = source_factory
        self.stop_event = threading.Event()
        self.buffer = LatestFrameBuffer()
        self.runtime = CameraRuntime(camera.id, camera.name, settings.live_stale_after_s, max_fps)
        self._max_fps = max_fps
        self._seq = 0
        self._t0 = time.monotonic()
        self._capture = threading.Thread(target=self._capture_main, name=f"cam{camera.id}-capture", daemon=True)
        self._process = threading.Thread(target=self._process_main, name=f"cam{camera.id}-process", daemon=True)
        self._seen_keys: set[str] = set()
        self._finished = threading.Event()
        self._abandoned = False

    # ------------------------------------------------------------------ lifecycle
    def start(self) -> None:
        self._capture.start()
        self._process.start()

    def request_stop(self) -> None:
        self.stop_event.set()

    def join(self, timeout: float) -> bool:
        deadline = time.monotonic() + timeout
        for t in (self._capture, self._process):
            t.join(max(0.0, deadline - time.monotonic()))
        return not (self._capture.is_alive() or self._process.is_alive())

    @property
    def alive(self) -> bool:
        return not self._abandoned and (self._capture.is_alive() or self._process.is_alive())

    def abandon(self) -> None:
        """Give up on threads that will not stop (blocked inside a native call). They are daemons, so they cannot keep the process
        alive; the worker is no longer counted as running and is told to do no more work if it ever wakes up."""
        self._abandoned = True
        self.stop_event.set()
        self.runtime.set_status("error", "The camera worker stopped responding and was abandoned.")
        self._finish()

    def snapshot(self) -> dict[str, Any]:
        return self.runtime.snapshot(self.buffer.dropped)

    def health(self) -> dict[str, Any]:
        """What the watchdog needs: are both threads alive, and is each making progress (monotonic heartbeats)?"""
        now, rt, st = time.monotonic(), self.runtime, self._settings
        capture_alive, process_alive = self._capture.is_alive(), self._process.is_alive()
        frames_arriving = rt.last_frame_mono is not None and now - rt.last_frame_mono <= st.live_stale_after_s
        process_idle_s = now - rt.process_beat_mono
        return {
            "capture_alive": capture_alive, "process_alive": process_alive, "stop_requested": self.stop_event.is_set(),
            "capture_beat_age_s": round(now - rt.capture_beat_mono, 2), "process_beat_age_s": round(process_idle_s, 2),
            # decoding is stuck: the capture thread has not come back from the source for longer than any legitimate wait
            "capture_stalled": capture_alive and now - rt.capture_beat_mono > st.capture_stall_after_s,
            # inference/processing is stuck: frames keep arriving but nothing has been processed for a long time
            "process_stalled": process_alive and frames_arriving and process_idle_s > st.live_stall_after_s,
        }

    def _scrub(self, text: str) -> str:
        user, password = self._secrets
        if password and len(password) >= 2:
            text = text.replace(password, "***")
        if user and len(user) >= 2:                      # whole word only: "cam" must not corrupt "camera"
            text = re.sub(rf"(?<![\w]){re.escape(user)}(?![\w])", "***", text)
        return text

    # ------------------------------------------------------------------ capture thread
    def _capture_main(self) -> None:
        rt, st = self.runtime, self._settings
        attempts = 0
        try:
            while not self.stop_event.is_set():
                rt.beat_capture()
                rt.set_status("connecting")
                source = None
                try:
                    source = self._source_factory(self._spec, st.live_open_timeout_s)
                    info = source.open()
                    self._remember_frame_size(info.width, info.height)
                    last_ok, fails, first = time.monotonic(), 0, True
                    while not self.stop_event.is_set():
                        image = source.read()
                        rt.beat_capture()
                        now = time.monotonic()
                        if image is None:
                            fails += 1
                            if fails >= 3 or now - last_ok > st.live_stale_after_s:
                                raise CameraSourceError("The stream stopped delivering frames.")
                            time.sleep(0.05)
                            continue
                        fails, last_ok = 0, now
                        if first:
                            first, attempts = False, 0
                            rt.reconnect_attempts = 0
                            rt.set_status("online")
                            self._persist_camera_status("online", None)
                        rt.note_capture(image)
                        self.buffer.put(image, now)
                except CameraSourceError as exc:
                    message = self._scrub(str(exc))
                except Exception as exc:                  # a capture bug must not leave the camera in limbo
                    message = f"Capture failed unexpectedly ({type(exc).__name__})."
                    log_event(logger, logging.ERROR, "camera_capture_crashed", exc_info=True, camera_id=self.camera_id)
                finally:
                    if source is not None:
                        source.close()                    # always release the OpenCV handle
                if self.stop_event.is_set():
                    break
                attempts += 1
                rt.reconnect_attempts = attempts
                rt.total_reconnects += 1
                self.buffer.clear()
                if attempts > st.live_max_reconnect_attempts:
                    rt.set_status("error", f"Gave up after {attempts - 1} reconnect attempts. Last error: {message}")
                    self._persist_camera_status("error", rt.last_error)
                    log_event(logger, logging.ERROR, "camera_gave_up", camera_id=self.camera_id, attempts=attempts - 1)
                    self.stop_event.set()
                    break
                rt.set_status("offline", message)
                self._persist_camera_status("offline", message)
                log_event(logger, logging.WARNING, "camera_lost", camera_id=self.camera_id, attempt=attempts, error=message)
                self.stop_event.wait(min(st.live_reconnect_max_s, st.live_reconnect_initial_s * 2 ** min(attempts - 1, 10)))
        finally:
            if rt.status == "error":
                self.stop_event.set()

    def _remember_frame_size(self, w: int, h: int) -> None:
        try:
            with self._session_factory() as db:
                cam = db.get(Camera, self.camera_id)
                if cam is not None and (cam.width, cam.height) != (w, h):
                    cam.width, cam.height = w, h
                    db.commit()
        except Exception:
            logger.warning("Could not record the frame size of camera %s", self.camera_id, exc_info=True)

    def _persist_camera_status(self, status: str, error: str | None) -> None:
        try:
            with self._session_factory() as db:
                cam = db.get(Camera, self.camera_id)
                if cam is not None:
                    cam.status = status
                    cam.last_error = (error or None) and self._scrub(error)[:300]
                    if self.runtime.last_seen_at:
                        cam.last_seen_at = self.runtime.last_seen_at
                    db.commit()
        except Exception:
            logger.warning("Could not store the status of camera %s", self.camera_id, exc_info=True)

    # ------------------------------------------------------------------ process thread
    def _process_main(self) -> None:
        consecutive = 0
        try:
            try:
                self._detector.warmup()          # one-off start-up cost, kept out of the measured processing rate
            except Exception as exc:
                self.runtime.add_error(self._scrub(f"Detector warm-up failed: {exc}")[:300])
            with self._session_factory() as db:
                while not self.stop_event.is_set():
                    try:
                        self._run_pipeline(db)
                        consecutive = 0
                    except (DetectorError, TrackerError, ZoneError, LineError) as exc:
                        consecutive = self._processing_failed(db, exc, consecutive, type(exc).__name__)
                    except Exception as exc:
                        log_event(logger, logging.ERROR, "camera_processing_crashed", exc_info=True, camera_id=self.camera_id)
                        consecutive = self._processing_failed(db, exc, consecutive, type(exc).__name__)
        finally:
            self._finish()

    def _processing_failed(self, db: Session, exc: Exception, consecutive: int, kind: str) -> int:
        consecutive += 1
        message = self._scrub(f"Processing error ({kind}): {exc}")[:300]
        self.runtime.add_error(message)
        log_event(logger, logging.ERROR, "camera_processing_error", camera_id=self.camera_id, error=message, consecutive=consecutive)
        db.rollback()
        if consecutive >= MAX_CONSECUTIVE_PROCESSING_ERRORS:
            self.runtime.set_status("error", f"Stopped after {consecutive} consecutive processing errors. {message}")
            self._persist_camera_status("error", self.runtime.last_error)
            self.stop_event.set()
        else:
            self.stop_event.wait(min(10.0, 2.0 ** consecutive))
        return consecutive

    def _run_pipeline(self, db: Session) -> None:
        st, rt = self._settings, self.runtime
        tracker = self._tracker_factory()
        zone_mon = ZoneMonitor(self._zones, st.zone_config) if self._zones else None
        line_mon = LineMonitor(self._lines, st.line_config) if self._lines else None
        source = _LiveFrameSource(self.buffer, self.stop_event, self._max_fps, self._t0, self._next_index, rt.beat_process)
        detection = DetectionPipeline(source, self._detector, should_stop=self.stop_event.is_set)
        pipeline = TrackingPipeline(detection, tracker)
        analysis = db.get(Analysis, self.analysis_id)
        counts: dict[str, int] = dict(analysis.counts or {})
        stored_zone: list[dict] = list(analysis.zone_events or [])
        stored_line: list[dict] = list(analysis.line_events or [])
        tracking_ms = 0.0
        last_flush = time.monotonic()
        floor = st.alert_min_severity
        with pipeline:
            for result in pipeline.run():
                dets = result.detections
                for d in dets:
                    counts[d.class_name] = counts.get(d.class_name, 0) + 1
                analysis.total_detections += len(dets)
                analysis.frames_with_detections += 1 if dets else 0
                analysis.max_in_frame = max(analysis.max_in_frame, len(dets))
                tracking_ms += result.tracking_ms
                zone_events: list[dict] = []
                line_events: list[dict] = []
                highlighted: frozenset = frozenset()
                crossed: dict[int, str] = {}
                occupancy: dict[str, int] = {}
                if zone_mon is not None:
                    zu = zone_mon.update(result.tracks, result.ended_track_ids, frame_index=result.frame.index,
                                         timestamp_s=result.frame.timestamp_s)
                    highlighted, zone_events = zu.highlighted_track_ids, [e.to_dict() for e in zu.events]
                    names = {z.id: z.name for z in self._zones}
                    occupancy = {names.get(k, str(k)): v for k, v in zu.occupancy.items()}   # keyed by zone name for display
                    room = st.max_stored_zone_events - len(stored_zone)
                    if room > 0:
                        stored_zone.extend(zone_events[:room])
                if line_mon is not None:
                    lu = line_mon.update(result.tracks, result.ended_track_ids, frame_index=result.frame.index,
                                         timestamp_s=result.frame.timestamp_s)
                    crossed, line_events = lu.crossed_track_ids, [e.to_dict() for e in lu.events]
                    room = st.max_stored_line_events - len(stored_line)
                    if room > 0:
                        stored_line.extend(line_events[:room])
                raw = result.frame.image
                annotated = raw.copy()                     # the captured frame stays untouched (zone drawing uses it)
                if zone_mon is not None:
                    draw_zones(annotated, self._zones, zu.occupancy)
                if line_mon is not None:
                    draw_lines(annotated, self._lines, lu.counts, lu.recent)
                annotated = draw_tracks(annotated, result.tracks, highlighted=highlighted, crossed=crossed,
                                        header=f"{self.name}   tracks: {result.active_tracks}")
                latency_ms = (time.monotonic() - source.captured_at) * 1000.0
                rt.note_processed(tracks=result.active_tracks, total=result.total_tracks, inference_ms=result.inference_ms,
                                  tracking_ms=result.tracking_ms, latency_ms=latency_ms, raw=raw, annotated=annotated, occupancy=occupancy)
                if zone_events or line_events:
                    self._raise_alerts(db, analysis, zone_events, line_events, annotated, result.tracks, floor)
                now = time.monotonic()
                if now - last_flush >= st.live_flush_interval_s:
                    self._flush(db, analysis, counts, pipeline, tracking_ms, zone_mon, line_mon, stored_zone, stored_line)
                    last_flush = now
            self._flush(db, analysis, counts, pipeline, tracking_ms, zone_mon, line_mon, stored_zone, stored_line)

    def _next_index(self) -> int:
        self._seq += 1
        return self._seq

    # ------------------------------------------------------------------ events -> alerts (the Milestone 8 path)
    def _raise_alerts(self, db: Session, analysis: Analysis, zone_events: list[dict], line_events: list[dict],
                      annotated: np.ndarray, tracks: list, floor: str) -> None:
        st, rt = self._settings, self.runtime
        evs = events_from_analysis(SimpleNamespace(id=analysis.id, zone_events=zone_events, line_events=line_events))
        fresh = [e for e in evs if e.key not in self._seen_keys]
        if not fresh:
            return
        for e in fresh:
            rt.add_event({"kind": e.kind, "source": e.source_name, "class_name": e.class_name, "track_id": e.track_id,
                          "at": _now().isoformat(), "timestamp_s": round(e.timestamp_s, 2)})
        room = max(0, st.live_max_session_alerts - len(self._seen_keys))
        batch = fresh[:room]
        rt.alerts_suppressed += len(fresh) - len(batch)
        if not batch:
            return
        before = set(self._seen_keys)
        try:
            created = alert_service.create_alerts(db, analysis.id, batch, Severity(floor), self._seen_keys)
            tracks_by_id = {t.track_id: t.to_dict() for t in tracks}
            for alert in created:
                try:
                    evidence_service.save_live_snapshot(alert, annotated, tracks_by_id.get(alert.track_id), st)
                except Exception:                           # evidence is best-effort; the alert itself is kept
                    logger.warning("Could not save the snapshot of live alert %s", alert.id, exc_info=True)
            db.commit()
            rt.alerts_created += len(created)
        except Exception:
            db.rollback()
            self._seen_keys.clear()
            self._seen_keys.update(before)               # not stored, so a later identical event may still be alerted
            log_event(logger, logging.ERROR, "live_alert_failed", exc_info=True, camera_id=self.camera_id)

    # ------------------------------------------------------------------ session row
    def _flush(self, db: Session, analysis: Analysis, counts: dict, pipeline: TrackingPipeline, tracking_ms: float,
               zone_mon: ZoneMonitor | None, line_mon: LineMonitor | None, stored_zone: list, stored_line: list) -> None:
        try:
            elapsed = time.monotonic() - self._t0
            AnalysisManager._flush(db, analysis, counts, pipeline, elapsed, commit=False)
            AnalysisManager._flush_tracking(analysis, pipeline, tracking_ms)
            analysis.skipped_frames = self.buffer.dropped          # frames replaced before they could be processed
            if zone_mon is not None:
                AnalysisManager._flush_zones(analysis, zone_mon, stored_zone)
            if line_mon is not None:
                AnalysisManager._flush_lines(analysis, line_mon, stored_line)
            db.commit()
        except Exception:
            db.rollback()
            log_event(logger, logging.ERROR, "live_flush_failed", exc_info=True, camera_id=self.camera_id)

    def _finish(self) -> None:
        """Close the session row and the camera state. Runs once, when the processing thread ends."""
        if self._finished.is_set():
            return
        self._finished.set()
        self.stop_event.set()
        rt = self.runtime
        try:
            with self._session_factory() as db:
                analysis = db.get(Analysis, self.analysis_id)
                if analysis is not None:
                    analysis.status, analysis.finished_at = "stopped", _now()
                    if rt.status == "error":
                        analysis.error = (rt.last_error or "")[:480]
                    analysis.skipped_frames = self.buffer.dropped
                cam = db.get(Camera, self.camera_id)
                if cam is not None:
                    if rt.status != "error":
                        cam.status = "offline" if cam.enabled else "disabled"
                    if rt.last_seen_at:
                        cam.last_seen_at = rt.last_seen_at
                    cam.last_error = self._scrub(rt.last_error)[:300] if (rt.status == "error" and rt.last_error) else cam.last_error
                db.commit()
        except Exception:
            logger.warning("Could not close the live session of camera %s", self.camera_id, exc_info=True)
        if rt.status != "error":
            rt.set_status("offline")
        log_event(logger, logging.INFO, "camera_stopped", camera_id=self.camera_id, processed=rt.processed,
                  dropped=self.buffer.dropped, reconnects=rt.total_reconnects)
