"""The one test in this suite that uses the REAL YOLO model and REAL frames
(no FakeModel/ScriptedDetector). It is skipped, not faked, when the weights
or `ultralytics` are unavailable - never replaced with invented numbers.

Run explicitly with:  pytest -q -m real_model
"""
from pathlib import Path

import cv2
import pytest

from app.core.config import get_settings
from cv.detector import DetectorConfig, YoloDetector, load_yolo_model

pytestmark = pytest.mark.real_model

REAL_VIDEO = Path(
    "/tmp/claude-0/-home-claude/f001a576-4fe3-582a-a73c-f455fafd798d/scratchpad/samples/vtest.avi"
)  # OpenCV's own pedestrian-street sample (not part of this repo)


def _settings_and_weights():
    settings = get_settings()
    if not settings.model_file.is_file():
        pytest.skip(f"Model weights not found at {settings.model_file}. Run scripts/download_model.py.")
    pytest.importorskip("ultralytics")
    return settings


@pytest.fixture(scope="module")
def real_detector():
    settings = _settings_and_weights()
    model = load_yolo_model(settings.model_file)
    detector = YoloDetector(DetectorConfig(confidence=0.3, imgsz=320, device="cpu"), model)
    detector.warmup()
    return detector


def _frame(index: int = 30):
    if not REAL_VIDEO.is_file():
        pytest.skip(f"Real sample video not found at {REAL_VIDEO}.")
    cap = cv2.VideoCapture(str(REAL_VIDEO))
    try:
        cap.set(cv2.CAP_PROP_POS_FRAMES, index)
        ok, frame = cap.read()
        assert ok, "Could not read a frame from the real sample video."
        return frame
    finally:
        cap.release()


def test_real_model_loads_and_reports_coco_classes(real_detector):
    assert real_detector.allowed_classes == {0: "person", 2: "car", 3: "motorcycle", 5: "bus", 7: "truck"}
    assert real_detector.device == "cpu"


def test_real_inference_detects_people_in_a_real_frame(real_detector):
    frame = _frame(30)
    detections = real_detector.detect(frame)
    print(f"\n[real inference] frame shape={frame.shape}, detections={len(detections)}: "
          + ", ".join(f"{d.class_name}:{d.confidence:.2f}" for d in detections))
    assert any(d.class_name == "person" for d in detections), (
        "Expected at least one real 'person' detection in a known pedestrian-street frame."
    )
    for d in detections:
        assert 0.3 <= d.confidence <= 1.0
        x1, y1, x2, y2 = d.bbox
        assert 0 <= x1 < x2 <= frame.shape[1]
        assert 0 <= y1 < y2 <= frame.shape[0]


def test_real_inference_across_several_frames_measures_actual_fps(real_detector):
    import time

    cap = cv2.VideoCapture(str(REAL_VIDEO)) if REAL_VIDEO.is_file() else pytest.skip("no sample video")
    frames = []
    try:
        for _ in range(10):
            ok, frame = cap.read()
            if not ok:
                break
            frames.append(frame)
    finally:
        cap.release()
    assert len(frames) >= 5

    started = time.perf_counter()
    total_detections = 0
    for frame in frames:
        total_detections += len(real_detector.detect(frame))
    elapsed = time.perf_counter() - started
    fps = len(frames) / elapsed

    print(f"\n[real inference benchmark] {len(frames)} frames, imgsz=320, device=cpu: "
          f"{elapsed:.2f}s total, {fps:.2f} FPS measured, {total_detections} detections summed")
    assert fps > 0  # a real, measured number; this test does not assert a specific speed


# ---------------------------------------------------------------- Milestone 4: real tracking
def test_real_tracking_on_real_video_gives_persistent_ids(real_detector):
    """Real YOLO + real ByteTrack on 120 consecutive frames of the real pedestrian video.
    No ground truth exists, so this asserts structural properties that fake tracking could not satisfy."""
    if not REAL_VIDEO.is_file():
        pytest.skip(f"Real sample video not found at {REAL_VIDEO}.")
    from cv.pipeline import DetectionPipeline, TrackingPipeline
    from cv.tracker import ByteTrackTracker
    from cv.video_source import FileVideoSource

    tracker = ByteTrackTracker()
    pipeline = TrackingPipeline(DetectionPipeline(FileVideoSource(REAL_VIDEO), real_detector), tracker)
    per_frame_ids, last = [], None
    with pipeline:
        for i, r in enumerate(pipeline.run()):
            per_frame_ids.append({t.track_id for t in r.tracks})
            assert len({t.track_id for t in r.tracks}) == len(r.tracks)     # an ID is never used twice in a frame
            last = r
            if i >= 119:
                break
    registry = tracker.registry
    print(f"\n[real tracking] frames=120 unique_tracks={registry.total_tracks} "
          f"max_active={registry.max_active} by_class={registry.class_counts()}")
    assert registry.total_tracks >= 1 and "person" in registry.class_counts()
    # persistence: some ID must be present in many frames (a per-frame renumbering would fail this)
    longest = max(sum(1 for ids in per_frame_ids if tid in ids) for tid in registry._records)
    assert longest >= 40
    # far fewer unique IDs than per-frame detections
    assert registry.total_tracks < sum(len(ids) for ids in per_frame_ids) / 3
    assert last.total_tracks == registry.total_tracks


# ---------------------------------------------------------------- Milestone 5: real zone monitoring
def test_real_zone_monitoring_on_real_video_is_consistent_with_opencv(real_detector):
    """Real YOLO + ByteTrack + ZoneMonitor on 400 frames of vtest.avi with a zone over the road.
    Every event is cross-checked against OpenCV's own point-in-polygon test applied to the recorded
    reference points, so the zone logic is verified independently of its own geometry code."""
    if not REAL_VIDEO.is_file():
        pytest.skip(f"Real sample video not found at {REAL_VIDEO}.")
    import numpy as np
    from cv.pipeline import DetectionPipeline, TrackingPipeline
    from cv.tracker import ByteTrackTracker
    from cv.video_source import FileVideoSource
    from cv.zone_monitor import Zone, ZoneMonitor, ZoneMonitorConfig

    polygon = ((150.0, 200.0), (450.0, 200.0), (450.0, 320.0), (150.0, 320.0))
    cnt = np.array(polygon, dtype=np.float32).reshape(-1, 1, 2)
    inside = lambda p: cv2.pointPolygonTest(cnt, (float(p[0]), float(p[1])), False) >= 0
    cfg = ZoneMonitorConfig(enter_frames=3, exit_frames=3)
    monitor = ZoneMonitor([Zone(1, "road", polygon)], cfg)

    positions: dict[int, dict[int, tuple]] = {}     # track id -> frame -> reference point
    events, occupancy, frame_ids = [], [], []
    pipeline = TrackingPipeline(DetectionPipeline(FileVideoSource(REAL_VIDEO), real_detector), ByteTrackTracker())
    with pipeline:
        for i, r in enumerate(pipeline.run()):
            for t in r.tracks:
                positions.setdefault(t.track_id, {})[r.frame.index] = t.reference_point
            zu = monitor.update(r.tracks, r.ended_track_ids, frame_index=r.frame.index, timestamp_s=r.frame.timestamp_s)
            events += zu.events
            occupancy.append(zu.occupancy[1])
            frame_ids.append((r.frame.index, [t.track_id for t in r.tracks]))
            if i >= 399:
                break
    enters = [e for e in events if e.type == "enter"]
    exits = [e for e in events if e.type == "exit"]
    print(f"\n[real zones] frames=400 enters={len(enters)} exits={len(exits)} max_occupancy={max(occupancy)} "
          f"still_inside={monitor.open_stays()}")
    assert enters and exits and all(e.class_name == "person" for e in events)

    for e in enters:        # the stay really did start inside the polygon and stayed there for the debounce window
        pts = positions[e.track_id]
        window = [f for f in sorted(pts) if e.since_frame_index <= f <= e.frame_index]
        assert len(window) >= cfg.enter_frames and all(inside(pts[f]) for f in window[-cfg.enter_frames:])
    for e in exits:
        pts = positions[e.track_id]
        if e.reason == "debounced":
            tail = [f for f in sorted(pts) if f <= e.frame_index][-cfg.exit_frames:]
            assert len(tail) == cfg.exit_frames and not any(inside(pts[f]) for f in tail)
        else:               # ended while inside: its last observed position was inside
            assert inside(pts[max(pts)]) or e.since_frame_index == max(pts)
    # events alternate enter/exit per track, starting with enter
    per_track: dict[int, list[str]] = {}
    for e in events:
        per_track.setdefault(e.track_id, []).append(e.type)
    for seq in per_track.values():
        assert all(a != b for a, b in zip(seq, seq[1:])) and seq[0] == "enter"
    # Occupancy counts only visible tracks that were inside within the exit-debounce window
    # (the last `exit_frames` observations), never anything else.
    for o, (frame, ids) in zip(occupancy, frame_ids):
        recent_inside = 0
        for tid in ids:
            seen = [f for f in sorted(positions[tid]) if f <= frame][-cfg.exit_frames:]
            recent_inside += any(inside(positions[tid][f]) for f in seen)
        assert o <= recent_inside


# ---------------------------------------------------------------- Milestone 6: real line crossing
def test_real_line_crossing_on_real_video_is_consistent_with_independent_geometry(real_detector):
    """Real YOLO + ByteTrack + LineMonitor on vtest.avi with a vertical line across the scene. Each counted
    crossing is cross-checked against the recorded reference points with a separate side-of-line computation:
    the track must have really been on the opposite side earlier, and the direction must match."""
    if not REAL_VIDEO.is_file():
        pytest.skip(f"Real sample video not found at {REAL_VIDEO}.")
    from cv.line_monitor import A_TO_B, B_TO_A, Line, LineMonitor, LineMonitorConfig
    from cv.pipeline import DetectionPipeline, TrackingPipeline
    from cv.tracker import ByteTrackTracker
    from cv.video_source import FileVideoSource

    p1, p2 = (384.0, 100.0), (384.0, 520.0)
    cfg = LineMonitorConfig()
    monitor = LineMonitor([Line(1, "gate", p1, p2)], cfg)

    def side(p):  # positive = A side (right-hand looking A->B on screen), computed independently
        return (p2[0] - p1[0]) * (p[1] - p1[1]) - (p2[1] - p1[1]) * (p[0] - p1[0])

    positions: dict[int, dict[int, tuple]] = {}
    events = []
    pipeline = TrackingPipeline(DetectionPipeline(FileVideoSource(REAL_VIDEO), real_detector), ByteTrackTracker())
    with pipeline:
        for i, r in enumerate(pipeline.run()):
            for t in r.tracks:
                positions.setdefault(t.track_id, {})[r.frame.index] = t.reference_point
            lu = monitor.update(r.tracks, r.ended_track_ids, frame_index=r.frame.index, timestamp_s=r.frame.timestamp_s)
            events += lu.events
            if i >= 599:
                break
    counts = monitor.counts()[1]
    print(f"\n[real lines] frames=600 crossings={len(events)} counts={counts}")
    assert len(events) == monitor.total_events == counts["a_to_b"] + counts["b_to_a"]
    assert events, "Expected at least one real person to cross a line spanning the scene."
    for e in events:
        assert e.class_name in {"person", "car", "motorcycle", "bus", "truck"}
        pts = positions[e.track_id]
        now = side(pts[e.frame_index])
        earlier = [side(pts[f]) for f in sorted(pts) if f < e.frame_index]
        if e.direction == A_TO_B:
            assert now < 0 and any(s > 0 for s in earlier)
        else:
            assert e.direction == B_TO_A and now > 0 and any(s < 0 for s in earlier)
    # the same track may cross again only in the opposite direction (never twice in a row the same way)
    per_track: dict[int, list[str]] = {}
    for e in events:
        per_track.setdefault(e.track_id, []).append(e.direction)
    for seq in per_track.values():
        assert all(a != b for a, b in zip(seq, seq[1:]))
