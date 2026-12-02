import subprocess

import numpy as np
import pytest

from cv.annotate import draw_detections
from cv.detector import Detection
from cv.video_source import FileVideoSource, probe_video
from cv.video_writer import H264VideoWriter, OutputError, find_ffmpeg


def frame(w=64, h=48, value=0):
    return np.full((h, w, 3), value, dtype=np.uint8)


def ffprobe(path, entries):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", f"stream={entries}", "-of", "csv=p=0", str(path)],
        capture_output=True, text=True, check=True,
    )
    return out.stdout.strip()


# ---------------------------------------------------------------- writer
def test_writes_browser_playable_h264(tmp_path):
    out = tmp_path / "out.mp4"
    with H264VideoWriter(out, fps=10, size=(64, 48)) as w:
        for i in range(12):
            w.write(frame(value=i * 10))
    assert w.frames_written == 12
    assert ffprobe(out, "codec_name,pix_fmt") == "h264,yuv420p"
    info = probe_video(out)
    assert (info.width, info.height, info.frame_count) == (64, 48, 12)
    assert info.fps == pytest.approx(10.0)
    with FileVideoSource(out) as src:                       # and every frame decodes
        assert len(list(src.frames())) == 12


def test_odd_dimensions_are_cropped_to_even(tmp_path):
    out = tmp_path / "odd.mp4"
    with H264VideoWriter(out, fps=5, size=(63, 47)) as w:
        for _ in range(4):
            w.write(frame(63, 47))
    info = probe_video(out)
    assert (info.width, info.height) == (62, 46)


def test_fractional_fps_is_supported(tmp_path):
    out = tmp_path / "f.mp4"
    with H264VideoWriter(out, fps=3.333, size=(64, 48)) as w:
        for _ in range(6):
            w.write(frame())
    assert probe_video(out).fps == pytest.approx(3.333, abs=0.01)


def test_moov_atom_is_first_for_seeking(tmp_path):
    out = tmp_path / "fs.mp4"
    with H264VideoWriter(out, fps=10, size=(64, 48)) as w:
        for _ in range(5):
            w.write(frame())
    head = out.read_bytes()[:4096]
    assert head.find(b"moov") != -1 and head.find(b"moov") < (head.find(b"mdat") if b"mdat" in head else 10**9)


def test_wrong_frame_shape_is_rejected(tmp_path):
    with H264VideoWriter(tmp_path / "o.mp4", fps=10, size=(64, 48)) as w:
        w.write(frame())
        with pytest.raises(OutputError, match="shape"):
            w.write(frame(32, 32))
        with pytest.raises(OutputError):
            w.write(frame().astype(np.float32))


def test_closing_with_no_frames_leaves_no_file(tmp_path):
    out = tmp_path / "empty.mp4"
    w = H264VideoWriter(out, fps=10, size=(64, 48))
    with pytest.raises(OutputError, match="No frames"):
        w.close()
    assert not out.exists()


def test_abort_removes_partial_output_and_is_repeatable(tmp_path):
    out = tmp_path / "partial.mp4"
    w = H264VideoWriter(out, fps=10, size=(64, 48))
    w.write(frame())
    w.abort()
    w.abort()
    assert not out.exists()
    with pytest.raises(OutputError):
        w.write(frame())


def test_exception_inside_with_block_discards_the_file(tmp_path):
    out = tmp_path / "boom.mp4"
    with pytest.raises(RuntimeError):
        with H264VideoWriter(out, fps=10, size=(64, 48)) as w:
            w.write(frame())
            raise RuntimeError("boom")
    assert not out.exists()


def test_encoder_failure_is_reported_not_swallowed(tmp_path):
    bad = tmp_path / "missing_dir" / "o.mp4"   # ffmpeg cannot create this file
    w = H264VideoWriter(bad, fps=10, size=(64, 48))
    with pytest.raises(OutputError):
        for _ in range(200):
            w.write(frame())
        w.close()


@pytest.mark.parametrize("fps,size", [(0, (64, 48)), (-1, (64, 48)), (5000, (64, 48)), (10, (0, 48)), (10, (64, 1))])
def test_invalid_parameters_are_rejected(tmp_path, fps, size):
    with pytest.raises(OutputError):
        H264VideoWriter(tmp_path / "x.mp4", fps=fps, size=size)


def test_missing_ffmpeg_binary_is_reported(tmp_path):
    with pytest.raises(OutputError, match="Could not start ffmpeg"):
        H264VideoWriter(tmp_path / "x.mp4", fps=10, size=(64, 48), ffmpeg_path="/nonexistent/ffmpeg")


def test_find_ffmpeg_returns_an_executable():
    assert subprocess.run([find_ffmpeg(), "-version"], capture_output=True).returncode == 0


# ---------------------------------------------------------------- annotation
def test_draw_changes_pixels_at_the_box_and_nowhere_far_away():
    img = np.zeros((200, 300, 3), dtype=np.uint8)
    det = Detection(0, "person", 0.9, (100.0, 80.0, 180.0, 170.0))
    out = draw_detections(img, [det])
    assert out is img                                    # drawn in place
    assert out[80:171, 100:181].any()                    # box + label present
    assert not out[:30, 200:].any()                      # untouched region
    # the left edge of the box is coloured exactly like the person class colour
    assert tuple(out[130, 100]) == (80, 200, 80)


def test_draw_handles_box_at_the_top_edge_without_error():
    img = np.zeros((120, 160, 3), dtype=np.uint8)
    draw_detections(img, [Detection(2, "car", 0.5, (10.0, 0.0, 90.0, 50.0))])
    assert img.any()


def test_draw_header_text():
    img = np.zeros((100, 300, 3), dtype=np.uint8)
    draw_detections(img, [], header="frame 3  detections: 0")
    assert img[:25, :150].any()


def test_draw_with_nothing_is_a_noop():
    img = np.zeros((50, 50, 3), dtype=np.uint8)
    draw_detections(img, [])
    assert not img.any()


def test_unknown_class_gets_a_stable_colour():
    a = np.zeros((100, 100, 3), dtype=np.uint8)
    b = np.zeros((100, 100, 3), dtype=np.uint8)
    d = Detection(16, "dog", 0.8, (20.0, 20.0, 80.0, 80.0))
    draw_detections(a, [d])
    draw_detections(b, [d])
    assert (a == b).all() and a.any()
