"""Analysis job lifecycle, using FakeBackend/ScriptedDetector in place of the
real model (that seam is documented in tests/fakes.py). Everything else -
the pipeline, the ffmpeg writer, the database row, progress math - is real.
"""
import json
import threading
import time

import pytest

from app.models.analysis import Analysis
from app.models.video import Video
from app.services.analysis_manager import AnalysisManager
from app.services.errors import ServiceError
from cv.detector import Detection, DetectorConfig, DetectorError
from tests.fakes import ScriptedDetector


def _add_video_row(db_session, upload_dir, src, name="v.mp4", frame_count=20):
    stored = upload_dir / name
    stored.write_bytes(src.read_bytes())
    v = Video(original_name=name, stored_name=name, size_bytes=stored.stat().st_size,
               width=64, height=48, fps=10.0, frame_count=frame_count, duration_s=frame_count / 10.0)
    db_session.add(v)
    db_session.commit()
    return v


@pytest.fixture()
def video_row(db_session, video_file, upload_dir):
    return _add_video_row(db_session, upload_dir, video_file)


@pytest.fixture()
def long_video_row(db_session, long_video_file, upload_dir):
    return _add_video_row(db_session, upload_dir, long_video_file, name="long.mp4", frame_count=80)


@pytest.fixture()
def manager(session_factory, settings_env, fake_backend):
    m = AnalysisManager(session_factory=session_factory, backend=fake_backend, settings=settings_env)
    yield m
    m.shutdown(timeout=5)


def wait_until(predicate, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return predicate()


def refresh(db_session, analysis_id) -> Analysis:
    db_session.expire_all()
    return db_session.get(Analysis, analysis_id)


# ---------------------------------------------------------------- happy path
def test_full_run_completes_and_measures_everything(db_session, manager, video_row, analysis_dir):
    det = ScriptedDetector(per_frame=[Detection(0, "person", 0.9, (1.0, 1.0, 10.0, 10.0))])
    manager._backend.detector = det  # this test's own fake, not the fixture default

    analysis = manager.start(db_session, video_row, DetectorConfig(imgsz=96), frame_skip=1)
    assert analysis.status == "queued"
    manager.wait(analysis.id, timeout=5)

    row = refresh(db_session, analysis.id)
    assert row.status == "completed"
    assert row.processed_frames == 20 == det.calls
    assert row.total_frames == 20
    assert row.progress == 100.0
    assert row.counts == {"person": 20}
    assert row.total_detections == 20
    assert row.frames_with_detections == 20
    assert row.max_in_frame == 1
    assert row.fps is not None and row.fps > 0          # measured, not guessed
    assert row.avg_inference_ms is not None and row.avg_inference_ms >= 0
    assert row.elapsed_s > 0
    assert row.started_at is not None and row.finished_at is not None
    assert row.model_name == "fake-model.pt" and row.device == "cpu"
    assert det.warmed  # warmup must not be counted in processing FPS

    out = analysis_dir / row.output_name
    results = analysis_dir / row.results_name
    assert out.is_file() and results.is_file()
    lines = [json.loads(l) for l in results.read_text().splitlines()]
    assert len(lines) == 20
    assert lines[0]["detections"][0]["class_name"] == "person"


def test_progress_increases_monotonically_while_running(db_session, manager, video_row, monkeypatch):
    # Make the periodic progress flush effectively immediate, so the in-flight
    # job's progress is reliably visible to a concurrent reader (not a timing guess).
    monkeypatch.setattr("app.services.analysis_manager.PROGRESS_INTERVAL_S", 0.0)
    gate = threading.Event()
    reached = threading.Event()
    det = ScriptedDetector(gate=gate, gate_after=3, reached_gate=reached)
    manager._backend.detector = det

    analysis = manager.start(db_session, video_row, DetectorConfig(), frame_skip=1)
    assert reached.wait(timeout=5)
    row = refresh(db_session, analysis.id)
    assert row.status == "running"
    assert row.processed_frames == 3                 # exactly the 3 calls that completed before the block
    assert row.progress is not None and 0 < row.progress < 100

    gate.set()
    manager.wait(analysis.id, timeout=5)
    final = refresh(db_session, analysis.id)
    assert final.status == "completed" and final.progress == 100.0


# ---------------------------------------------------------------- stop/cancel
def test_stop_ends_the_job_and_keeps_partial_results(db_session, manager, video_row):
    gate = threading.Event()
    reached = threading.Event()
    det = ScriptedDetector(gate=gate, gate_after=3, reached_gate=reached, delay=0.01)
    manager._backend.detector = det

    analysis = manager.start(db_session, video_row, DetectorConfig(), frame_skip=1)
    assert reached.wait(timeout=5)
    manager.stop(db_session, analysis.id)
    assert refresh(db_session, analysis.id).status in ("stopping", "stopped")
    gate.set()
    manager.wait(analysis.id, timeout=5)

    row = refresh(db_session, analysis.id)
    assert row.status == "stopped"
    assert 0 < row.processed_frames < 20            # really did stop early
    assert row.has_output and row.has_results        # partial output still produced


def test_stopping_a_finished_job_is_rejected(db_session, manager, video_row):
    analysis = manager.start(db_session, video_row, DetectorConfig(), frame_skip=1)
    manager.wait(analysis.id, timeout=5)
    db_session.expire_all()  # the worker committed via its own session; see this row fresh
    with pytest.raises(ServiceError) as exc:
        manager.stop(db_session, analysis.id)
    assert exc.value.status_code == 409


def test_stopping_unknown_analysis_404s(db_session, manager):
    with pytest.raises(ServiceError) as exc:
        manager.stop(db_session, 999)
    assert exc.value.status_code == 404


# ---------------------------------------------------------------- failure handling
def test_detector_failure_marks_job_failed_with_message(db_session, manager, video_row):
    manager._backend.detector = ScriptedDetector(fail_on_call=5)
    analysis = manager.start(db_session, video_row, DetectorConfig(), frame_skip=1)
    manager.wait(analysis.id, timeout=5)
    row = refresh(db_session, analysis.id)
    assert row.status == "failed"
    assert "scripted model failure" in row.error
    assert not row.has_output and not row.has_results
    assert row.processed_frames == 4                 # progress up to the failure is kept


def test_missing_video_file_fails_cleanly(db_session, manager, video_row, upload_dir):
    for p in upload_dir.iterdir():
        p.unlink()
    analysis = manager.start(db_session, video_row, DetectorConfig(), frame_skip=1)
    manager.wait(analysis.id, timeout=5)
    row = refresh(db_session, analysis.id)
    assert row.status == "failed"
    assert "missing" in row.error.lower()


def test_preflight_error_prevents_the_job_from_being_created(db_session, manager, video_row):
    manager._backend.preflight_error = ServiceError("model not installed", 503)
    with pytest.raises(ServiceError) as exc:
        manager.start(db_session, video_row, DetectorConfig(), frame_skip=1)
    assert exc.value.status_code == 503
    assert db_session.query(Analysis).count() == 0


def test_invalid_frame_skip_is_rejected(db_session, manager, video_row):
    with pytest.raises(ServiceError):
        manager.start(db_session, video_row, DetectorConfig(), frame_skip=0)


def test_a_long_run_of_invalid_frames_aborts_the_job(db_session, manager, long_video_row):
    # The video (80 frames) is longer than DetectionPipeline's default abort
    # threshold (50 consecutive invalid frames), so the abort path is actually
    # exercised rather than the run simply ending with zero good frames.
    manager._backend.detector = ScriptedDetector(invalid_on_calls=range(1, 100))
    analysis = manager.start(db_session, long_video_row, DetectorConfig(), frame_skip=1)
    manager.wait(analysis.id, timeout=5)
    row = refresh(db_session, analysis.id)
    assert row.status == "failed"
    assert "unreadable frames" in row.error


def test_every_frame_invalid_on_a_short_video_is_a_clean_failure(db_session, manager, video_row):
    # 20 invalid frames is below the abort threshold, so the pipeline runs to
    # completion with zero usable frames instead of aborting mid-way.
    manager._backend.detector = ScriptedDetector(invalid_on_calls=range(1, 21))
    analysis = manager.start(db_session, video_row, DetectorConfig(), frame_skip=1)
    manager.wait(analysis.id, timeout=5)
    row = refresh(db_session, analysis.id)
    assert row.status == "failed"
    assert "No frames" in row.error
    assert row.skipped_frames == 20


def test_large_frame_skip_still_processes_at_least_the_first_frame(db_session, manager, video_row):
    """frame_skip larger than the video's length still yields frame 0, so this
    is a (short) successful run, not a zero-frames failure."""
    analysis = manager.start(db_session, video_row, DetectorConfig(), frame_skip=1000)
    manager.wait(analysis.id, timeout=5)
    row = refresh(db_session, analysis.id)
    assert row.status == "completed"
    assert row.processed_frames == 1
    assert row.total_frames == 1


# ---------------------------------------------------------------- concurrency limit
def test_only_one_analysis_may_run_at_a_time(db_session, manager, video_row):
    gate = threading.Event()
    reached = threading.Event()
    manager._backend.detector = ScriptedDetector(gate=gate, gate_after=0, reached_gate=reached)

    first = manager.start(db_session, video_row, DetectorConfig(), frame_skip=1)
    assert reached.wait(timeout=5)
    with pytest.raises(ServiceError) as exc:
        manager.start(db_session, video_row, DetectorConfig(), frame_skip=1)
    assert exc.value.status_code == 409

    gate.set()
    manager.wait(first.id, timeout=5)
    # Now that the first job is done, a new one is accepted.
    second = manager.start(db_session, video_row, DetectorConfig(), frame_skip=1)
    manager.wait(second.id, timeout=5)
    assert refresh(db_session, second.id).status == "completed"


# ---------------------------------------------------------------- crash recovery
def test_mark_stale_as_failed_fixes_rows_left_active_by_a_restart(db_session, manager, video_row):
    stale = Analysis(video_id=video_row.id, status="running", model_name="x", device="cpu",
                     confidence=0.3, iou=0.5, imgsz=640, frame_skip=1)
    db_session.add(stale)
    db_session.commit()
    n = manager.mark_stale_as_failed()
    assert n == 1
    row = refresh(db_session, stale.id)
    assert row.status == "failed" and "restarted" in row.error


def test_unexpected_exception_is_still_recorded_as_failed(db_session, manager, video_row, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("totally unexpected")

    monkeypatch.setattr(manager, "_run_job", boom)
    analysis = manager.start(db_session, video_row, DetectorConfig(), frame_skip=1)
    manager.wait(analysis.id, timeout=5)
    row = refresh(db_session, analysis.id)
    assert row.status == "failed"
    assert "Unexpected error" in row.error
