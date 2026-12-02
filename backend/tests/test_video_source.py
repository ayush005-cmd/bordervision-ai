import pytest

from cv.video_source import FileVideoSource, VideoError, probe_video


def test_probe_valid_video(video_file):
    info = probe_video(video_file)
    assert (info.width, info.height) == (64, 48)
    assert info.fps == pytest.approx(10.0)
    assert info.frame_count == 20
    assert info.duration_s == pytest.approx(2.0)


def test_probe_missing_file(tmp_path):
    with pytest.raises(VideoError):
        probe_video(tmp_path / "nope.mp4")


def test_probe_rejects_non_video(tmp_path):
    fake = tmp_path / "fake.mp4"
    fake.write_text("this is not a video")
    with pytest.raises(VideoError):
        probe_video(fake)


def test_source_yields_all_frames(video_file):
    with FileVideoSource(video_file) as src:
        frames = list(src.frames())
    assert len(frames) == 20
    assert [f.index for f in frames] == list(range(20))
    assert frames[0].image.shape == (48, 64, 3)
    assert frames[10].timestamp_s == pytest.approx(1.0)


def test_source_frame_skip(video_file):
    with FileVideoSource(video_file, frame_skip=2) as src:
        indices = [f.index for f in src.frames()]
    assert indices == list(range(0, 20, 2))


def test_source_must_be_opened(video_file):
    with pytest.raises(VideoError):
        list(FileVideoSource(video_file).frames())


def test_invalid_frame_skip(video_file):
    with pytest.raises(ValueError):
        FileVideoSource(video_file, frame_skip=0)


def test_close_releases_capture(video_file):
    src = FileVideoSource(video_file)
    src.open()
    src.close()
    with pytest.raises(VideoError):
        list(src.frames())
