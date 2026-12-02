import pytest

from cv.detector import DetectorError
from cv.pipeline import DetectionPipeline
from cv.video_source import FileVideoSource, VideoError
from tests.fakes import ScriptedDetector


def run_all(pipe):
    with pipe:
        return list(pipe.run())


def test_processes_every_frame_and_passes_detections_through(video_file):
    det = ScriptedDetector()
    pipe = DetectionPipeline(FileVideoSource(video_file), det)
    results = run_all(pipe)
    assert len(results) == 20 == det.calls
    assert [r.frame.index for r in results] == list(range(20))
    assert all(len(r.detections) == 1 and r.detections[0].class_name == "person" for r in results)
    assert pipe.stats.processed_frames == 20
    assert pipe.stats.invalid_frames == 0 and not pipe.stats.stopped


def test_frame_skip_and_expected_frames(video_file):
    pipe = DetectionPipeline(FileVideoSource(video_file, frame_skip=3), ScriptedDetector())
    with pipe:
        assert pipe.expected_frames == 7           # ceil(20 / 3)
        results = list(pipe.run())
    assert [r.frame.index for r in results] == [0, 3, 6, 9, 12, 15, 18]


def test_stop_request_ends_the_run_early(video_file):
    seen = {"n": 0}

    def stop():
        return seen["n"] >= 5

    pipe = DetectionPipeline(FileVideoSource(video_file), ScriptedDetector(), should_stop=stop)
    with pipe:
        for _ in pipe.run():
            seen["n"] += 1
    assert seen["n"] == 5 and pipe.stats.stopped and pipe.stats.processed_frames == 5


def test_invalid_frames_are_skipped_and_counted(video_file):
    pipe = DetectionPipeline(FileVideoSource(video_file), ScriptedDetector(invalid_on_calls={2, 3, 10}))
    results = run_all(pipe)
    assert len(results) == 17
    assert pipe.stats.invalid_frames == 3 and pipe.skipped_frames == 3


def test_a_run_of_invalid_frames_aborts(video_file):
    pipe = DetectionPipeline(
        FileVideoSource(video_file), ScriptedDetector(invalid_on_calls=range(1, 100)), max_consecutive_invalid=4
    )
    with pytest.raises(DetectorError, match="4 unreadable frames in a row"):
        run_all(pipe)


def test_detector_failure_propagates_and_source_is_closed(video_file):
    source = FileVideoSource(video_file)
    pipe = DetectionPipeline(source, ScriptedDetector(fail_on_call=4))
    with pytest.raises(DetectorError, match="scripted model failure"):
        run_all(pipe)
    assert source._cap is None  # released even though the run crashed


def test_inference_time_is_measured(video_file):
    pipe = DetectionPipeline(FileVideoSource(video_file, frame_skip=4), ScriptedDetector(delay=0.02))
    results = run_all(pipe)
    assert all(r.inference_ms >= 15 for r in results)           # real time spent, not invented
    assert pipe.stats.inference_seconds >= 0.02 * len(results) * 0.9


def test_run_requires_open_pipeline(video_file):
    pipe = DetectionPipeline(FileVideoSource(video_file), ScriptedDetector())
    with pytest.raises(VideoError):
        list(pipe.run())


def test_open_failure_is_reported(tmp_path):
    fake = tmp_path / "fake.mp4"
    fake.write_text("nope")
    with pytest.raises(VideoError):
        with DetectionPipeline(FileVideoSource(fake), ScriptedDetector()):
            pass


def test_unknown_frame_count_gives_no_expected_total(video_file, monkeypatch):
    source = FileVideoSource(video_file)
    pipe = DetectionPipeline(source, ScriptedDetector())
    with pipe:
        source.info = type(source.info)(source.info.width, source.info.height, source.info.fps, 0, None)
        assert pipe.expected_frames is None
