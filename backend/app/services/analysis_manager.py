"""Background analysis jobs.

One worker thread per job. Only ONE job may be active at a time: on a 2-CPU
machine two concurrent YOLO runs would each be about half as fast and double
the memory use, so a second start request is refused with a clear message.

Tracking (Milestone 4) is optional per job: with a TrackerConfig the same
DetectionPipeline is wrapped in a TrackingPipeline; without one the job behaves
exactly as in Milestone 3.

Zone monitoring (Milestone 5) rides on tracking: when the video has enabled zones and
tracking is on, a ZoneMonitor consumes each frame's tracks. The zones are snapshotted into
the analysis row when it starts.

Virtual line crossing (Milestone 6) works the same way: enabled lines of the video are snapshotted
when the analysis starts and a LineMonitor consumes each frame's tracks. Zones and lines are
independent; either, both or neither may be present (both need tracking).

Lifecycle:   queued -> running -> completed | failed | stopped
                          \\-> stopping -> stopped      (stop requested)

The worker owns its own database session; the API only reads rows. Progress is
persisted at most every PROGRESS_INTERVAL_S seconds to keep writes cheap.
Whether a job is "active" is decided by its database row, which is the single
source of truth (the thread map is only used to signal and join threads).
"""
from __future__ import annotations

import json
import logging
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.logging import log_event
from app.models.analysis import ACTIVE_STATUSES, Analysis
from app.models.video import Video
from app.services.line_service import enabled_cv_lines
from app.services.zone_service import enabled_cv_zones
from app.services import alert_service
from app.services.detection_backend import DetectionBackend
from app.services.errors import ServiceError
from app.services.video_service import video_file_path
from cv.annotate import draw_detections, draw_lines, draw_tracks, draw_zones
from cv.detector import DetectorConfig, DetectorError
from cv.pipeline import DetectionPipeline, TrackingPipeline
from cv.tracker import ByteTrackTracker, Tracker, TrackerConfig, TrackerError
from cv.line_monitor import Line, LineError, LineMonitor
from cv.zone_monitor import Zone, ZoneError, ZoneMonitor
from cv.video_source import FileVideoSource, VideoError
from cv.video_writer import H264VideoWriter, OutputError

logger = logging.getLogger(__name__)

PROGRESS_INTERVAL_S = 0.5
MAX_ERROR_LEN = 480
UNEXPECTED = "Unexpected error during analysis. See the server log."


def _now() -> datetime:
    return datetime.now(timezone.utc)


class _Job:
    def __init__(self, thread: threading.Thread, stop_event: threading.Event):
        self.thread = thread
        self.stop_event = stop_event


class AnalysisManager:
    def __init__(self, session_factory: Callable[[], Session], backend: DetectionBackend, settings: Settings,
                 tracker_factory: Callable[[TrackerConfig], Tracker] = ByteTrackTracker):
        self._session_factory = session_factory
        self._backend = backend
        self._settings = settings
        self._tracker_factory = tracker_factory  # test seam; production uses ByteTrack
        self._jobs: dict[int, _Job] = {}
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ API-facing
    def start(self, db: Session, video: Video, config: DetectorConfig, frame_skip: int,
              tracker_config: TrackerConfig | None = None) -> Analysis:
        if frame_skip < 1:
            raise ServiceError("frame_skip must be at least 1.", 422)
        self._backend.preflight()
        tracker: Tracker | None = None
        if tracker_config is not None:
            try:
                tracker = self._tracker_factory(tracker_config)   # fail fast if ByteTrack is unusable
            except TrackerError as exc:
                log_event(logger, logging.ERROR, "tracker_unavailable", error=str(exc))
                raise ServiceError(f"Tracking is unavailable: {exc}", 503) from exc
        with self._lock:
            self._reap_finished()
            if db.scalar(select(Analysis.id).where(Analysis.status.in_(ACTIVE_STATUSES), Analysis.camera_id.is_(None)).limit(1)) is not None:
                raise ServiceError(
                    "Another analysis is already running. Wait for it to finish or stop it first.", 409
                )
            analysis = Analysis(
                video_id=video.id, status="queued", model_name=self._backend.model_name,
                device=config.device, confidence=config.confidence, iou=config.iou,
                imgsz=config.imgsz, frame_skip=frame_skip,
                tracking_enabled=tracker is not None,
                tracker_name=getattr(tracker, "name", "bytetrack") if tracker is not None else None,
                tracker_settings=tracker_config.as_dict() if tracker_config is not None else {},
            )
            zones: list[Zone] = enabled_cv_zones(db, video.id) if tracker is not None else []
            if zones:
                analysis.zone_monitoring = True
                analysis.zone_settings = self._settings.zone_config.as_dict()
                analysis.zones_used = [
                    {"id": z.id, "name": z.name, "points": [list(p) for p in z.polygon]} for z in zones
                ]
            lines: list[Line] = enabled_cv_lines(db, video.id) if tracker is not None else []
            if lines:
                analysis.line_monitoring = True
                analysis.line_settings = self._settings.line_config.as_dict()
                analysis.lines_used = [
                    {"id": ln.id, "name": ln.name, "points": [list(ln.p1), list(ln.p2)]} for ln in lines
                ]
            db.add(analysis)
            db.commit()

            stop_event = threading.Event()
            thread = threading.Thread(
                target=self._run, args=(analysis.id, config, stop_event, tracker, zones, lines),
                name=f"analysis-{analysis.id}", daemon=True,
            )
            self._jobs[analysis.id] = _Job(thread, stop_event)
            thread.start()
        log_event(logger, logging.INFO, "analysis_started", analysis_id=analysis.id, video_id=video.id,
                  tracking=tracker is not None, zones=len(zones), lines=len(lines), frame_skip=frame_skip, imgsz=config.imgsz)
        return analysis

    def stop(self, db: Session, analysis_id: int) -> Analysis:
        analysis = db.get(Analysis, analysis_id)
        if analysis is None:
            raise ServiceError("Analysis not found.", 404)
        with self._lock:
            job = self._jobs.get(analysis_id)
            if job is None or not analysis.is_active:
                raise ServiceError("This analysis is not running.", 409)
            job.stop_event.set()
        if analysis.status != "stopping":
            analysis.status = "stopping"
            db.commit()
        return analysis

    def wait(self, analysis_id: int, timeout: float | None = None) -> bool:
        """Block until the job's thread ends (tests, shutdown). True if it ended."""
        with self._lock:
            job = self._jobs.get(analysis_id)
        if job is None:
            return True
        job.thread.join(timeout)
        return not job.thread.is_alive()

    def active_count(self) -> int:
        with self._lock:
            self._reap_finished()
            return len(self._jobs)

    def shutdown(self, timeout: float = 15.0) -> None:
        with self._lock:
            jobs = list(self._jobs.values())
        for job in jobs:
            job.stop_event.set()
        deadline = time.monotonic() + timeout
        for job in jobs:
            job.thread.join(max(0.0, deadline - time.monotonic()))

    def mark_stale_as_failed(self) -> int:
        """After a restart no worker exists for rows still marked active."""
        with self._session_factory() as db:
            rows = list(db.scalars(select(Analysis).where(Analysis.status.in_(ACTIVE_STATUSES), Analysis.camera_id.is_(None))))
            for row in rows:
                row.status = "failed"
                row.error = "The server restarted while this analysis was running."
                row.finished_at = _now()
            db.commit()
            return len(rows)

    # ------------------------------------------------------------------ worker
    def _reap_finished(self) -> None:
        for aid in [a for a, j in self._jobs.items() if not j.thread.is_alive()]:
            del self._jobs[aid]

    def _run(self, analysis_id: int, config: DetectorConfig, stop_event: threading.Event,
             tracker: Tracker | None = None, zones: list[Zone] | None = None,
             lines: list[Line] | None = None) -> None:
        try:
            with self._session_factory() as db:
                self._run_job(db, analysis_id, config, stop_event, tracker, zones or [], lines or [])
        except Exception:  # last resort: a job must never stay 'running' forever
            log_event(logger, logging.ERROR, "analysis_crashed", exc_info=True, analysis_id=analysis_id)
            self._force_fail(analysis_id, UNEXPECTED)

    def _force_fail(self, analysis_id: int, message: str) -> None:
        try:
            with self._session_factory() as db:
                row = db.get(Analysis, analysis_id)
                if row is not None and row.is_active:
                    row.status, row.error, row.finished_at = "failed", message[:MAX_ERROR_LEN], _now()
                    db.commit()
        except Exception:
            logger.exception("Could not record failure of analysis %s", analysis_id)

    def _run_job(self, db: Session, analysis_id: int, config: DetectorConfig, stop_event: threading.Event,
                 tracker: Tracker | None = None, zones: list[Zone] | None = None,
                 lines: list[Line] | None = None) -> None:
        analysis = db.get(Analysis, analysis_id)
        out_dir = self._settings.analysis_path
        token = uuid.uuid4().hex
        video_part = out_dir / f"{token}.part.mp4"
        results_part = out_dir / f"{token}.part.jsonl"
        writer: H264VideoWriter | None = None
        results_fh = None
        counts: dict[str, int] = {}
        tracking_ms = 0.0
        monitor = ZoneMonitor(zones, self._settings.zone_config) if tracker is not None and zones else None
        stored_events: list[dict] = []
        line_monitor = LineMonitor(lines, self._settings.line_config) if tracker is not None and lines else None
        stored_line_events: list[dict] = []

        analysis.status = "running"
        analysis.started_at = _now()
        db.commit()

        try:
            out_dir.mkdir(parents=True, exist_ok=True)
            video = db.get(Video, analysis.video_id)
            if video is None:
                raise ServiceError("The video no longer exists.", 404)
            path = video_file_path(video, self._settings)

            detector = self._backend.create_detector(config)
            if hasattr(detector, "warmup"):
                detector.warmup()  # one-off start-up cost must not be counted as processing speed

            pipeline = DetectionPipeline(
                FileVideoSource(path, frame_skip=analysis.frame_skip), detector, should_stop=stop_event.is_set
            )
            if tracker is not None:
                pipeline = TrackingPipeline(pipeline, tracker)   # same detection pipeline, wrapped
            with pipeline:
                info = pipeline.info
                analysis.total_frames = pipeline.expected_frames
                db.commit()
                writer = H264VideoWriter(video_part, fps=info.fps / analysis.frame_skip, size=(info.width, info.height))
                results_fh = results_part.open("w", encoding="utf-8")

                started = last_flush = time.perf_counter()
                for result in pipeline.run():
                    dets = result.detections
                    for d in dets:
                        counts[d.class_name] = counts.get(d.class_name, 0) + 1
                    analysis.total_detections += len(dets)
                    analysis.frames_with_detections += 1 if dets else 0
                    analysis.max_in_frame = max(analysis.max_in_frame, len(dets))
                    analysis.processed_frames = pipeline.stats.processed_frames

                    record = {
                        "frame": result.frame.index,
                        "t": round(result.frame.timestamp_s, 3),
                        "detections": [d.to_dict() for d in dets],
                    }
                    if tracker is None:
                        image = draw_detections(
                            result.frame.image, dets, header=f"frame {result.frame.index}   detections: {len(dets)}"
                        )
                    else:
                        record["tracks"] = [t.to_dict() for t in result.tracks]
                        record["ended_track_ids"] = list(result.ended_track_ids)
                        highlighted: frozenset = frozenset()
                        if monitor is not None:
                            zu = monitor.update(result.tracks, result.ended_track_ids,
                                                frame_index=result.frame.index, timestamp_s=result.frame.timestamp_s)
                            highlighted = zu.highlighted_track_ids
                            for tr in record["tracks"]:
                                tr["zone_ids"] = [zid for zid, ids in zu.inside_track_ids.items() if tr["track_id"] in ids]
                            event_dicts = [e.to_dict() for e in zu.events]
                            record["zone_occupancy"] = {str(k): v for k, v in zu.occupancy.items()}
                            record["zone_events"] = event_dicts
                            analysis.zone_event_count = monitor.total_events
                            room = self._settings.max_stored_zone_events - len(stored_events)
                            if room > 0:
                                stored_events.extend(event_dicts[:room])
                        crossed: dict[int, str] = {}
                        if line_monitor is not None:
                            lu = line_monitor.update(result.tracks, result.ended_track_ids,
                                                     frame_index=result.frame.index, timestamp_s=result.frame.timestamp_s)
                            crossed = lu.crossed_track_ids
                            line_event_dicts = [e.to_dict() for e in lu.events]
                            record["line_events"] = line_event_dicts
                            record["line_counts"] = {str(k): v for k, v in lu.counts.items()}
                            analysis.line_event_count = line_monitor.total_events
                            room = self._settings.max_stored_line_events - len(stored_line_events)
                            if room > 0:
                                stored_line_events.extend(line_event_dicts[:room])
                        analysis.active_tracks = result.active_tracks
                        analysis.total_tracks = result.total_tracks
                        analysis.max_active_tracks = pipeline.registry.max_active
                        tracking_ms += result.tracking_ms
                        if monitor is not None:
                            draw_zones(result.frame.image, zones, zu.occupancy)
                        if line_monitor is not None:
                            draw_lines(result.frame.image, lines, lu.counts, lu.recent)
                        image = draw_tracks(
                            result.frame.image, result.tracks, highlighted=highlighted, crossed=crossed,
                            header=f"frame {result.frame.index}   active: {result.active_tracks}   tracks: {result.total_tracks}",
                        )
                    results_fh.write(json.dumps(record) + "\n")
                    writer.write(image)

                    now = time.perf_counter()
                    if now - last_flush >= PROGRESS_INTERVAL_S:
                        if tracker is not None:
                            self._flush_tracking(analysis, pipeline, tracking_ms)
                        if monitor is not None:
                            self._flush_zones(analysis, monitor, stored_events)
                        if line_monitor is not None:
                            self._flush_lines(analysis, line_monitor, stored_line_events)
                        self._flush(db, analysis, counts, pipeline, now - started)
                        last_flush = now

                self._flush(db, analysis, counts, pipeline, time.perf_counter() - started, commit=False)
                if tracker is not None:
                    self._flush_tracking(analysis, pipeline, tracking_ms)
                if monitor is not None:
                    self._flush_zones(analysis, monitor, stored_events)
                if line_monitor is not None:
                    self._flush_lines(analysis, line_monitor, stored_line_events)
                stopped = pipeline.stats.stopped
                processed = pipeline.stats.processed_frames

            results_fh.close()
            results_fh = None

            if processed == 0 and not stopped:
                raise OutputError("No frames could be analysed in this video.")

            if processed > 0:
                writer.close()
                writer = None
                video_final, results_final = f"{token}.mp4", f"{token}.jsonl"
                video_part.rename(out_dir / video_final)          # publish atomically
                results_part.rename(out_dir / results_final)
                analysis.output_name, analysis.results_name = video_final, results_final
                if not stopped:
                    # The container's frame count can be approximate; the true total is known now.
                    analysis.total_frames = analysis.processed_frames + analysis.skipped_frames

            # Milestone 8: turn the stored events into alerts once, at the end (no per-frame cost). Idempotent, and
            # isolated in a savepoint so an alerting problem can never fail or lose the analysis itself.
            try:
                with db.begin_nested():
                    alert_service.generate_for_analysis(db, analysis, self._settings.alert_min_severity)
            except Exception:
                log_event(logger, logging.ERROR, "alert_generation_failed", exc_info=True, analysis_id=analysis_id)

            analysis.status = "stopped" if stopped else "completed"
            analysis.finished_at = _now()
            db.commit()
            log_event(logger, logging.INFO, f"analysis_{analysis.status}", analysis_id=analysis_id,
                      processed_frames=analysis.processed_frames, fps=analysis.fps,
                      tracking=tracker is not None, total_tracks=analysis.total_tracks,
                      zone_events=analysis.zone_event_count, line_events=analysis.line_event_count)
        except LineError as exc:
            log_event(logger, logging.ERROR, "line_monitor_failed", exc_info=True, analysis_id=analysis_id, error=str(exc))
            self._fail(db, analysis, f"Line monitoring failed: {exc}")
        except ZoneError as exc:
            log_event(logger, logging.ERROR, "zone_monitor_failed", exc_info=True, analysis_id=analysis_id, error=str(exc))
            self._fail(db, analysis, f"Zone monitoring failed: {exc}")
        except TrackerError as exc:
            log_event(logger, logging.ERROR, "tracker_failed", exc_info=True, analysis_id=analysis_id,
                      frame_index=exc.frame_index, error=str(exc))
            self._fail(db, analysis, f"Tracking failed: {exc}")
        except (DetectorError, VideoError, OutputError) as exc:
            log_event(logger, logging.ERROR, "analysis_failed", analysis_id=analysis_id,
                      error_type=type(exc).__name__, error=str(exc))
            self._fail(db, analysis, str(exc))
        except ServiceError as exc:
            log_event(logger, logging.ERROR, "analysis_failed", analysis_id=analysis_id, error=exc.message)
            self._fail(db, analysis, exc.message)
        except Exception:
            log_event(logger, logging.ERROR, "analysis_failed_unexpectedly", exc_info=True, analysis_id=analysis_id)
            self._fail(db, analysis, UNEXPECTED)
        finally:
            if results_fh is not None:
                results_fh.close()
            if writer is not None:
                writer.abort()
            video_part.unlink(missing_ok=True)       # incomplete leftovers never survive
            results_part.unlink(missing_ok=True)

    @staticmethod
    def _flush(db: Session, analysis: Analysis, counts: dict, pipeline: DetectionPipeline | TrackingPipeline,
               elapsed: float, commit: bool = True) -> None:
        stats = pipeline.stats
        analysis.processed_frames = stats.processed_frames
        analysis.skipped_frames = pipeline.skipped_frames
        analysis.elapsed_s = round(elapsed, 3)
        if elapsed > 0 and stats.processed_frames:
            analysis.fps = round(stats.processed_frames / elapsed, 3)
            analysis.avg_inference_ms = round(1000.0 * stats.inference_seconds / stats.processed_frames, 2)
        analysis.counts = dict(counts)  # a new dict object, so SQLAlchemy sees the change
        if commit:
            db.commit()

    @staticmethod
    def _flush_tracking(analysis: Analysis, pipeline: TrackingPipeline, tracking_ms: float) -> None:
        registry = pipeline.registry
        analysis.total_tracks = registry.total_tracks
        analysis.active_tracks = registry.active_tracks
        analysis.max_active_tracks = registry.max_active
        analysis.track_counts = registry.class_counts()   # new dict, so SQLAlchemy sees the change
        if pipeline.stats.processed_frames:
            analysis.avg_tracking_ms = round(tracking_ms / pipeline.stats.processed_frames, 3)

    @staticmethod
    def _flush_zones(analysis: Analysis, monitor: ZoneMonitor, stored_events: list[dict]) -> None:
        analysis.zone_stats = monitor.snapshot()           # new objects, so SQLAlchemy sees the change
        analysis.zone_events = list(stored_events)
        analysis.zone_event_count = monitor.total_events

    @staticmethod
    def _flush_lines(analysis: Analysis, monitor: LineMonitor, stored_events: list[dict]) -> None:
        analysis.line_stats = monitor.snapshot()           # new objects, so SQLAlchemy sees the change
        analysis.line_events = list(stored_events)
        analysis.line_event_count = monitor.total_events

    @staticmethod
    def _fail(db: Session, analysis: Analysis, message: str) -> None:
        """Record the failure but keep the progress measured so far."""
        analysis.status = "failed"
        analysis.error = message[:MAX_ERROR_LEN]
        analysis.output_name = analysis.results_name = None
        analysis.finished_at = _now()
        try:
            db.commit()
        except Exception:
            db.rollback()
            raise
