"""Tracker tests run the REAL Ultralytics ByteTrack on scripted detections (no model weights)."""
from __future__ import annotations

import numpy as np
import pytest

from cv.annotate import draw_tracks
from cv.detector import Detection
from cv.pipeline import DetectionPipeline, TrackingPipeline
from cv.tracker import (
    ByteTrackTracker, FrameOrderError, TrackerConfig, TrackerConfigError, TrackerError,
    sanitize_detections, suppress_cross_class_duplicates,
)
from cv.video_source import FileVideoSource


def person(x, y=100, conf=0.9, w=30, h=80):
    return Detection(0, "person", conf, (float(x), float(y), float(x + w), float(y + h)))


def car(x, y=200, conf=0.9, w=80, h=40):
    return Detection(2, "car", conf, (float(x), float(y), float(x + w), float(y + h)))


def run(tracker, frames, start=0):
    return [tracker.update(dets, frame_index=start + i, timestamp_s=(start + i) / 10) for i, dets in enumerate(frames)]


@pytest.fixture()
def tracker():
    return ByteTrackTracker(TrackerConfig(track_buffer=5))


class SequenceDetector:
    def __init__(self, frames):
        self.frames, self.calls = frames, 0

    def warmup(self):
        pass

    def detect(self, image):
        out = self.frames[min(self.calls, len(self.frames) - 1)]
        self.calls += 1
        return list(out)


# ---- initialization / config -----------------------------------------------------------
def test_initialization_defaults_and_empty_state():
    t = ByteTrackTracker()
    assert t.config.track_buffer == 30 and t.registry.total_tracks == 0
    assert t.update([], frame_index=0, timestamp_s=0.0).tracks == []


@pytest.mark.parametrize("kw", [
    {"track_high_thresh": 0}, {"track_high_thresh": 1.5}, {"track_low_thresh": 0.5},
    {"track_buffer": 0}, {"track_buffer": True}, {"match_thresh": float("nan")},
    {"fuse_score": "yes"}, {"history_length": 0}, {"duplicate_iou": -0.1},
])
def test_invalid_config_rejected(kw):
    with pytest.raises(TrackerConfigError):
        TrackerConfig(**kw)


# ---- persistent IDs ---------------------------------------------------------------------
def test_ids_persist_for_moving_object(tracker):
    ups = run(tracker, [[person(10 + 3 * i)] for i in range(10)])
    ids = {t.track_id for u in ups for t in u.tracks}
    assert len(ids) == 1
    assert ups[0].tracks and ups[0].tracks[0].hits == 1   # tracks on the very first frame are reported at once
    last = ups[-1].tracks[0]
    assert last.first_seen_frame == 0 and last.last_seen_frame == 9 and last.class_name == "person"
    assert last.reference_point == (last.bbox[0] / 2 + last.bbox[2] / 2, last.bbox[3])
    assert len(last.trail) >= 2


def test_multiple_simultaneous_objects_keep_distinct_ids(tracker):
    ups = run(tracker, [[person(10 + 2 * i), car(200 - 2 * i), person(400)] for i in range(12)])
    last = ups[-1].tracks
    assert len(last) == 3 and len({t.track_id for t in last}) == 3
    assert tracker.registry.total_tracks == 3 and ups[-1].tracks[0].track_id < ups[-1].tracks[-1].track_id
    by_class = tracker.registry.class_counts()
    assert by_class == {"person": 2, "car": 1}
    # the same physical object has the same id on every frame
    first_ids = {t.class_name + str(int(t.bbox[0] // 300)): t.track_id for t in ups[3].tracks}
    last_ids = {t.class_name + str(int(t.bbox[0] // 300)): t.track_id for t in ups[-1].tracks}
    assert first_ids == last_ids


def test_object_leaving_is_ended_after_buffer_and_id_not_reused(tracker):
    run(tracker, [[person(50)]] * 4)
    ups = run(tracker, [[]] * 10, start=4)
    ended = [i for u in ups for i in u.ended_track_ids]
    assert ended == [1]                       # reported exactly once
    assert tracker.registry.get(1).state == "ended"
    new = run(tracker, [[person(50)]] * 4, start=14)
    new_ids = {t.track_id for u in new for t in u.tracks}
    assert new_ids and 1 not in new_ids


def test_short_occlusion_recovers_same_id(tracker):
    ups = run(tracker, [[person(50)]] * 4 + [[]] * 2 + [[person(50)]] * 3)
    ids = {t.track_id for u in ups for t in u.tracks}
    assert len(ids) == 1
    assert ups[4].tracks == [] and tracker.registry.get(min(ids)).state == "active"


def test_first_seen_is_first_detection_not_first_report(tracker):
    # an object appearing after frame 0 is only confirmed (reported) on its second sighting
    ups = run(tracker, [[]] + [[person(10)]] * 3, start=7)
    assert ups[1].tracks == []
    t = ups[2].tracks[0]
    assert t.first_seen_frame == 8 and t.frame_index == 9 and t.hits == 1


def test_first_seen_maps_through_frame_skip(tracker):
    ups = [tracker.update([] if i == 0 else [person(10)], frame_index=i * 5, timestamp_s=i * 0.5) for i in range(4)]
    t = ups[2].tracks[0]
    assert (t.first_seen_frame, t.frame_index, t.first_seen_s) == (5, 10, 0.5)


def test_stable_class_majority(tracker):
    box = (10.0, 100.0, 90.0, 140.0)
    frames = [[Detection(2, "car", 0.9, box)]] * 4 + [[Detection(7, "truck", 0.9, box)]]
    ups = run(tracker, frames)
    assert ups[-1].tracks[0].class_name == "car" and ups[-1].tracks[0].frame_class_name == "truck"


# ---- invalid / empty / malformed ----------------------------------------------------------
def test_empty_and_none_detections(tracker):
    assert tracker.update(None, frame_index=0, timestamp_s=0).tracks == []
    assert tracker.update([], frame_index=1, timestamp_s=0.1).tracks == []


def test_malformed_detections_dropped_not_fatal(tracker):
    bad = [
        "junk", None, Detection(0, "person", float("nan"), (1, 1, 5, 5)),
        Detection(0, "person", 0.9, (10, 10, 5, 5)), Detection(0, "person", 1.7, (1, 1, 5, 5)),
        Detection(0, "person", 0.9, (1, 1, float("inf"), 5)), Detection(0, "", 0.9, (1, 1, 5, 5)),
    ]
    up = tracker.update(bad + [person(10)], frame_index=0, timestamp_s=0)
    assert up.malformed_detections == len(bad)
    assert tracker.stats.malformed_detections == len(bad)
    ups = run(tracker, [[person(12)]] * 3, start=1)
    assert ups[-1].tracks


def test_sanitize_rejects_non_iterable():
    with pytest.raises(TrackerError):
        sanitize_detections(5)


def test_cross_class_duplicate_suppressed_but_overlapping_rider_kept():
    dup = [car(100, conf=0.36), Detection(7, "truck", 0.59, car(100).bbox)]
    kept, n = suppress_cross_class_duplicates(dup, 0.7)
    assert n == 1 and kept[0].class_name == "truck"
    rider = [Detection(3, "motorcycle", 0.9, (100, 100, 160, 180)), person(115, 90, w=30, h=60)]
    assert suppress_cross_class_duplicates(rider, 0.7)[1] == 0
    same_class = [person(10), person(11)]
    assert suppress_cross_class_duplicates(same_class, 0.7)[1] == 0
    assert suppress_cross_class_duplicates(dup, 0)[1] == 0


# ---- frame ordering ------------------------------------------------------------------------
def test_frame_order_enforced_and_recoverable(tracker):
    run(tracker, [[person(10)]] * 3, start=5)
    for bad in (7, 5, 0):
        with pytest.raises(FrameOrderError):
            tracker.update([person(10)], frame_index=bad, timestamp_s=0)
    assert tracker.update([person(10)], frame_index=8, timestamp_s=0.8).tracks
    with pytest.raises(TrackerError):
        tracker.update([], frame_index=-1, timestamp_s=0)


def test_failure_is_sticky_until_reset(tracker, monkeypatch):
    run(tracker, [[person(10)]] * 2)
    monkeypatch.setattr(tracker._bt, "update", lambda *_: (_ for _ in ()).throw(RuntimeError("boom")))
    with pytest.raises(TrackerError, match="boom") as ei:
        tracker.update([person(10)], frame_index=2, timestamp_s=0.2)
    assert ei.value.frame_index == 2
    with pytest.raises(TrackerError, match="reset"):
        tracker.update([], frame_index=3, timestamp_s=0.3)
    tracker.reset()
    assert tracker.registry.total_tracks == 0
    run(tracker, [[person(10)]] * 2)
    assert tracker.registry.get(1) is not None      # id counter restarted


def test_two_trackers_have_independent_id_counters():
    a, b = ByteTrackTracker(), ByteTrackTracker()
    run(a, [[person(10)]] * 3)
    run(b, [[person(10)]] * 3)
    assert a.registry.get(1) and b.registry.get(1)


# ---- pipeline integration -------------------------------------------------------------------
def test_tracking_pipeline_end_to_end(long_video_file):
    frames = [[person(10 + i), car(100)] for i in range(80)]
    det = SequenceDetector(frames)
    with TrackingPipeline(DetectionPipeline(FileVideoSource(long_video_file), det), ByteTrackTracker()) as tp:
        results = list(tp.run())
    assert len(results) == 80 and tp.stats.processed_frames == 80
    assert [r.frame.index for r in results] == sorted(r.frame.index for r in results)
    last = results[-1]
    assert last.active_tracks == 2 and last.total_tracks == 2 and len(last.detections) == 2
    assert tp.registry.class_counts() == {"person": 1, "car": 1}


def test_tracking_pipeline_uses_frame_skip(long_video_file):
    det = SequenceDetector([[person(10)]])
    with TrackingPipeline(DetectionPipeline(FileVideoSource(long_video_file, frame_skip=4), det), ByteTrackTracker()) as tp:
        results = list(tp.run())
    assert [r.frame.index for r in results][:3] == [0, 4, 8]
    assert results[-1].tracks[0].first_seen_frame == 0  # present from the first processed frame


def test_tracker_error_propagates_through_pipeline(long_video_file):
    class Boom(ByteTrackTracker):
        def update(self, *a, **k):
            raise TrackerError("nope", frame_index=1)
    with TrackingPipeline(DetectionPipeline(FileVideoSource(long_video_file), SequenceDetector([[]])), Boom()) as tp:
        with pytest.raises(TrackerError):
            list(tp.run())


# ---- annotation -----------------------------------------------------------------------------
def test_draw_tracks_draws_label_and_box(tracker):
    ups = run(tracker, [[person(60, 60)]] * 3)
    img = np.zeros((240, 320, 3), np.uint8)
    out = draw_tracks(img, ups[-1].tracks, header="hdr")
    assert out is img and img.any()
    blank = np.zeros((240, 320, 3), np.uint8)
    assert not draw_tracks(blank, []).any()
