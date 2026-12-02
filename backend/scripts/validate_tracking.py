#!/usr/bin/env python3
"""Run the REAL pipeline (YOLO + ByteTrack) on a video and report measured results.

There is no ground-truth annotation for the sample video, so this reports
*proxy* metrics (track lifetimes, fragmentation indicators, impossible jumps)
and writes an annotated video plus a few frames for visual inspection. It does
not claim an accuracy figure such as MOTA.

Usage (from backend/):
  .venv/bin/python scripts/validate_tracking.py VIDEO [--imgsz 320] [--max-frames 0] [--out DIR] [--json]
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cv2

from app.core.config import get_settings
from cv.annotate import draw_tracks
from cv.detector import DetectorConfig, YoloDetector, load_yolo_model
from cv.pipeline import DetectionPipeline, TrackingPipeline
from cv.tracker import ByteTrackTracker
from cv.video_source import FileVideoSource
from cv.annotate import draw_zones
from cv.zone_monitor import Zone, ZoneMonitor, validate_polygon
from cv.video_writer import H264VideoWriter


def iou(a, b):
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union else 0.0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("video", type=Path)
    ap.add_argument("--imgsz", type=int, default=320)
    ap.add_argument("--max-frames", type=int, default=0, help="0 = whole video")
    ap.add_argument("--frame-skip", type=int, default=1)
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--zone", action="append", default=[], metavar="NAME:x,y;x,y;...",
                    help="restricted zone polygon in frame pixels (repeatable); enables zone monitoring")
    args = ap.parse_args()

    settings = get_settings()
    cfg = DetectorConfig(confidence=settings.confidence_threshold, iou=settings.iou_threshold,
                         imgsz=args.imgsz, device=settings.device, allowed_classes=settings.allowed_class_list)
    detector = YoloDetector(cfg, load_yolo_model(settings.model_file))
    detector.warmup()
    tracker = ByteTrackTracker(settings.tracker_config)

    zones = []
    for i, spec in enumerate(args.zone, start=1):
        name, _, pts = spec.partition(":")
        polygon = [tuple(float(v) for v in p.split(",")) for p in pts.split(";")]
        zones.append(Zone(i, name, tuple(polygon)))
    monitor = None  # created after the video size is known
    zone_events: list = []
    out_dir = args.out
    writer = None
    pipeline = TrackingPipeline(
        DetectionPipeline(FileVideoSource(args.video, frame_skip=args.frame_skip), detector), tracker)

    prev_box: dict[int, tuple] = {}
    jumps = 0
    per_frame_active: list[int] = []
    det_counts: list[int] = []
    track_ms: list[float] = []
    samples: dict[int, object] = {}
    ended_total = 0
    n = 0
    with pipeline:
        info = pipeline.info
        if out_dir:
            out_dir.mkdir(parents=True, exist_ok=True)
            writer = H264VideoWriter(out_dir / "tracked.mp4", fps=info.fps / args.frame_skip,
                                     size=(info.width, info.height))
        for z in zones:
            validate_polygon([list(p) for p in z.polygon], info.width, info.height)
        monitor = ZoneMonitor(zones, settings.zone_config) if zones else None
        started = time.perf_counter()
        for r in pipeline.run():
            n += 1
            per_frame_active.append(r.active_tracks)
            det_counts.append(len(r.detections))
            track_ms.append(r.tracking_ms)
            ended_total += len(r.ended_track_ids)
            for t in r.tracks:
                pb = prev_box.get(t.track_id)
                if pb is not None and iou(pb, t.bbox) < 0.05:
                    jumps += 1          # same ID, almost no overlap with previous box: suspicious
                prev_box[t.track_id] = t.bbox
            highlighted = frozenset()
            if monitor:
                zu = monitor.update(r.tracks, r.ended_track_ids, frame_index=r.frame.index, timestamp_s=r.frame.timestamp_s)
                zone_events.extend(e.to_dict() for e in zu.events)
                highlighted = zu.highlighted_track_ids
                draw_zones(r.frame.image, zones, zu.occupancy)
            img = draw_tracks(r.frame.image, r.tracks, highlighted=highlighted,
                              header=f"frame {r.frame.index} active {r.active_tracks} tracks {r.total_tracks}")
            if writer:
                writer.write(img)
            if out_dir and n in (1, 50, 100, 200, 400, 600):
                cv2.imwrite(str(out_dir / f"frame_{r.frame.index:05d}.jpg"), img)
            if args.max_frames and n >= args.max_frames:
                break
        elapsed = time.perf_counter() - started
        if writer:
            writer.close()
        stats = pipeline.stats

    reg = tracker.registry
    lifetimes = [rec.last_seen_frame - rec.first_seen_frame + 1 for rec in reg._records.values()]
    long_tracks = [x for x in lifetimes if x >= 15]
    result = {
        "video": str(args.video), "imgsz": args.imgsz, "frames": n,
        "end_to_end_fps": round(n / elapsed, 2), "elapsed_s": round(elapsed, 2),
        "avg_inference_ms": round(1000 * stats.inference_seconds / max(1, n), 2),
        "avg_tracking_ms": round(statistics.fmean(track_ms), 3) if track_ms else None,
        "max_tracking_ms": round(max(track_ms), 3) if track_ms else None,
        "total_detections": sum(det_counts),
        "unique_tracks": reg.total_tracks, "max_simultaneous": reg.max_active,
        "tracks_by_class": reg.class_counts(), "ended_tracks": ended_total,
        "state_counts": {s: reg.count_state(s) for s in ("active", "lost", "ended")},
        "tracks_ge_15_frames": len(long_tracks),
        "median_lifetime_frames": statistics.median(lifetimes) if lifetimes else None,
        "longest_lifetime_frames": max(lifetimes) if lifetimes else None,
        "short_tracks_lt_5_frames": sum(1 for x in lifetimes if x < 5),
        "id_gaps_never_reported": (max([rec.track_id for rec in reg._records.values()] or [0]) - reg.total_tracks),
        "suspicious_id_jumps": jumps,
        "mean_detections_per_frame": round(statistics.fmean(det_counts), 2) if det_counts else 0,
        "mean_active_tracks_per_frame": round(statistics.fmean(per_frame_active), 2) if per_frame_active else 0,
        "malformed_dropped": tracker.stats.malformed_detections,
        "duplicates_suppressed": tracker.stats.suppressed_duplicates,
    }
    if monitor:
        result["zones"] = monitor.snapshot()
        result["zone_events"] = zone_events
        result["still_inside_at_end"] = monitor.open_stays()
    print(json.dumps(result, indent=None if args.json else 2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
