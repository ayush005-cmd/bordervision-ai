"""Evidence for an alert, built only from stored data (Milestone 8).

`build_evidence` describes what exists for an alert (links, metadata). `snapshot_jpeg` renders one still: the real
frame of the source video at the event's frame index, with the analysis' own zone/line snapshot drawn on it and the
tracked object's bounding box from the analysis' results file. Nothing is invented: if the frame or the results are
unavailable the call fails with a clear error and the caller falls back to the annotated video link."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import cv2

from app.core.config import Settings
from app.models.alert import Alert
from app.models.analysis import Analysis
from app.services import analysis_service, video_service
from app.services.errors import ServiceError
from cv.annotate import draw_lines, draw_zones
from cv.line_monitor import Line
from cv.video_source import VideoError, read_frame
from cv.zone_monitor import Zone

EVIDENCE_COLOR = (0, 215, 255)       # BGR amber, the object of the alert


def _snapshot_dir(settings: Settings) -> Path:
    d = settings.event_path / "snapshots"
    d.mkdir(parents=True, exist_ok=True)
    return d


def snapshot_path(alert: Alert, settings: Settings) -> Path:
    return _snapshot_dir(settings) / f"alert-{alert.id}-{alert.analysis_id}.jpg"


def _frame_record(results_file: Path, frame_index: int) -> dict | None:
    """The per-frame record of the results file (streamed; stops at the frame)."""
    with results_file.open("r", encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if rec.get("frame") == frame_index:
                return rec
            if isinstance(rec.get("frame"), int) and rec["frame"] > frame_index:
                return None
    return None


def build_evidence(alert: Alert, settings: Settings) -> dict[str, Any]:
    analysis: Analysis = alert.analysis
    video = analysis.video
    camera = analysis.camera
    try:
        has_video = bool(analysis_service.analysis_output_path(analysis, settings))
    except ServiceError:
        has_video = False
    return {
        "alert_id": alert.id, "analysis_id": analysis.id, "video_id": analysis.video_id,
        "video_name": video.original_name if video else None,
        "camera": ({"id": camera.id, "name": camera.name, "location": camera.location, "building": camera.building,
                    "gate": camera.gate, "floor": camera.floor} if camera else None),
        "frame_index": alert.frame_index, "timestamp_s": alert.timestamp_s,
        "class_name": alert.class_name, "track_id": alert.track_id,
        "source_type": alert.source_type, "source_id": alert.source_ref_id, "source_name": alert.source_name,
        "direction": alert.direction, "metadata": alert.event_data or {},
        "analysis": {"status": analysis.status, "model": analysis.model_name, "confidence": analysis.confidence,
                     "tracking": analysis.tracking_enabled},
        "snapshot_url": f"/api/alerts/{alert.id}/snapshot",
        "annotated_video_url": f"/api/analyses/{analysis.id}/output" if has_video else None,
        "annotated_video_start_s": max(0.0, round(alert.timestamp_s - 2.0, 2)) if has_video else None,
        "source_video_url": f"/api/videos/{analysis.video_id}/stream" if analysis.video_id else None,
    }


def _cv_shapes(analysis: Analysis, alert: Alert) -> tuple[list[Zone], list[Line]]:
    zones, lines = [], []
    if alert.source_type == "zone":
        for z in analysis.zones_used or []:
            if z.get("id") == alert.source_ref_id:
                zones.append(Zone(z["id"], z["name"], tuple(tuple(p) for p in z["points"])))
    else:
        for ln in analysis.lines_used or []:
            if ln.get("id") == alert.source_ref_id:
                p = ln["points"]
                lines.append(Line(ln["id"], ln["name"], tuple(p[0]), tuple(p[1])))
    return zones, lines


def _stamp(frame, alert: Alert, track: dict | None) -> None:
    """Draw the alert's object box + reference point (when known) and the caption on the frame, in place."""
    h = frame.shape[0]
    th = max(2, round(h / 240))
    if track and track.get("bbox"):
        x1, y1, x2, y2 = (int(round(v)) for v in track["bbox"])
        cv2.rectangle(frame, (x1, y1), (x2, y2), EVIDENCE_COLOR, th, cv2.LINE_AA)
        if track.get("reference_point"):
            cv2.circle(frame, tuple(int(round(v)) for v in track["reference_point"]), th + 3, EVIDENCE_COLOR, -1, cv2.LINE_AA)
    label = f"Alert #{alert.id}  {alert.class_name} #{alert.track_id}  {alert.source_name}  t={alert.timestamp_s:.1f}s  frame {alert.frame_index}"
    scale = max(0.45, h / 1080 * 0.8)
    (tw, tht), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, scale, 2)
    cv2.rectangle(frame, (0, 0), (tw + 16, tht + 14), (0, 0, 0), -1)
    cv2.putText(frame, label, (8, tht + 6), cv2.FONT_HERSHEY_SIMPLEX, scale, (255, 255, 255), 2, cv2.LINE_AA)


def save_live_snapshot(alert: Alert, frame, track: dict | None, settings: Settings) -> Path:
    """Evidence for a live camera alert: the real frame the event was detected on (with the zone/line/track overlay that
    was drawn on it), stamped with the alert caption. Written once, when the alert is raised; a live alert has no
    source video to re-render from later, so this file is the evidence."""
    frame = frame.copy()
    _stamp(frame, alert, track)
    ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
    if not ok:
        raise ServiceError("Could not encode the snapshot.", 500)
    path = snapshot_path(alert, settings)
    tmp = path.with_suffix(".part")
    tmp.write_bytes(buf.tobytes())
    os.replace(tmp, path)
    _after_live_save(settings)
    return path


_saves = 0


def _after_live_save(settings: Settings) -> None:
    """The evidence folder is size-bounded: check every 25 live saves (a directory scan per save would be wasteful)."""
    global _saves
    _saves += 1
    if _saves % 25 == 0:
        from app.services.maintenance import prune_snapshots
        try:
            prune_snapshots(settings)
        except Exception:                      # housekeeping must never lose the alert that triggered it
            pass


def snapshot_jpeg(alert: Alert, settings: Settings) -> Path:
    """Render (or reuse) the evidence snapshot of an alert and return its file path."""
    path = snapshot_path(alert, settings)
    if path.is_file():
        return path
    analysis = alert.analysis
    video = analysis.video
    if video is None:       # a live camera alert: its snapshot was written when the alert was raised, never re-rendered
        raise ServiceError("The evidence snapshot of this live alert is not available.", 404)
    try:
        frame = read_frame(video_service.video_file_path(video, settings), alert.frame_index)
    except VideoError as exc:
        raise ServiceError(f"The source frame could not be read: {exc}", 404) from exc
    zones, lines = _cv_shapes(analysis, alert)
    try:
        draw_zones(frame, zones, {z.id: 1 for z in zones})
        draw_lines(frame, lines, None, {ln.id: None for ln in lines})
    except Exception:                         # drawing the context is best-effort; the real frame is the evidence
        pass

    rec = None
    try:
        rec = _frame_record(analysis_service.analysis_results_path(analysis, settings), alert.frame_index)
    except ServiceError:
        pass
    track = next((t for t in (rec or {}).get("tracks", []) if t.get("track_id") == alert.track_id), None)
    _stamp(frame, alert, track)

    ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 88])
    if not ok:
        raise ServiceError("Could not encode the snapshot.", 500)
    tmp = path.with_suffix(".part")
    tmp.write_bytes(buf.tobytes())
    os.replace(tmp, path)                     # atomic publish
    return path
