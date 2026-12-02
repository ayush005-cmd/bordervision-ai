import io

import pytest
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import Settings
from app.models.video import Video
from app.services import video_service
from app.services.errors import ServiceError


def upload(client, path=None, name=None, content=None, ctype="video/mp4"):
    data = content if content is not None else path.read_bytes()
    return client.post("/api/videos", files={"file": (name or path.name, data, ctype)})


def files_in(upload_dir):
    return sorted(p.name for p in upload_dir.iterdir())


# ---------- upload: success ----------
def test_upload_mp4_success(client, video_file, upload_dir, db_session):
    r = upload(client, video_file)
    assert r.status_code == 201
    body = r.json()
    assert body["original_name"] == "sample.mp4"
    assert (body["width"], body["height"]) == (64, 48)
    assert body["frame_count"] == 20
    assert body["duration_s"] == pytest.approx(2.0)
    assert db_session.get(Video, body["id"]) is not None

    stored = files_in(upload_dir)
    assert len(stored) == 1
    assert stored[0] != "sample.mp4"          # stored under a random name
    assert stored[0].endswith(".mp4")
    assert ".part" not in stored[0]


def test_upload_avi_success(client, avi_file):
    r = upload(client, avi_file, ctype="video/x-msvideo")
    assert r.status_code == 201
    assert r.json()["original_name"] == "sample.avi"


# ---------- upload: validation ----------
def test_rejects_unsupported_extension(client, upload_dir):
    r = upload(client, name="notes.txt", content=b"hello", ctype="text/plain")
    assert r.status_code == 415
    assert "Unsupported" in r.json()["detail"]
    assert files_in(upload_dir) == []


def test_rejects_missing_extension(client, upload_dir):
    r = upload(client, name="video", content=b"x" * 100)
    assert r.status_code == 415
    assert files_in(upload_dir) == []


def test_rejects_fake_video_with_valid_extension(client, upload_dir, db_session):
    r = upload(client, name="fake.mp4", content=b"definitely not a video" * 50)
    assert r.status_code == 422
    assert "Invalid video" in r.json()["detail"]
    assert files_in(upload_dir) == []                 # nothing left behind, no .part files
    assert db_session.query(Video).count() == 0


def test_rejects_empty_file(client, upload_dir):
    r = upload(client, name="empty.mp4", content=b"")
    assert r.status_code == 400
    assert files_in(upload_dir) == []


def test_rejects_oversized_via_content_length(client, upload_dir):
    r = upload(client, name="big.mp4", content=b"\0" * (2 * 1024 * 1024))  # limit is 1 MB
    assert r.status_code == 413
    assert "too large" in r.json()["detail"].lower()
    assert files_in(upload_dir) == []


def test_missing_file_field_is_422(client):
    r = client.post("/api/videos", data={"x": "y"})
    assert r.status_code == 422


def test_service_enforces_size_while_streaming(db_session, upload_dir):
    """Covers clients that lie about / omit Content-Length: no middleware involved."""
    settings = Settings(upload_directory=str(upload_dir), max_upload_size_mb=1)
    with pytest.raises(ServiceError) as exc:
        video_service.save_upload(db_session, io.BytesIO(b"\0" * (1024 * 1024 + 1)), "x.mp4", settings)
    assert exc.value.status_code == 413
    assert files_in(upload_dir) == []


# ---------- upload: path safety ----------
@pytest.mark.parametrize("evil", ["../../etc/passwd.mp4", "..\\..\\evil.mp4", "/abs/path/clip.mp4"])
def test_path_traversal_filenames_are_neutralised(client, video_file, upload_dir, tmp_path, evil):
    r = upload(client, video_file, name=evil)
    assert r.status_code == 201
    assert "/" not in r.json()["original_name"] and "\\" not in r.json()["original_name"]
    # file lives directly inside the upload dir; nothing escaped to the parent
    assert len(files_in(upload_dir)) == 1
    assert not (tmp_path / "evil.mp4").exists()
    assert not (tmp_path.parent / "passwd.mp4").exists()


def test_sanitize_display_name():
    assert video_service.sanitize_display_name("a/b/c.mp4") == "c.mp4"
    assert video_service.sanitize_display_name("x\x00y.mp4") == "xy.mp4"
    assert video_service.sanitize_display_name(None) == "video"
    assert len(video_service.sanitize_display_name("a" * 500 + ".mp4")) <= 200


# ---------- DB failure ----------
def test_db_failure_removes_file(db_session, upload_dir, video_file, monkeypatch):
    settings = Settings(upload_directory=str(upload_dir), max_upload_size_mb=5)

    def boom():
        raise SQLAlchemyError("disk full")

    monkeypatch.setattr(db_session, "commit", boom)
    with video_file.open("rb") as fh, pytest.raises(ServiceError) as exc:
        video_service.save_upload(db_session, fh, "sample.mp4", settings)
    assert exc.value.status_code == 500
    assert files_in(upload_dir) == []


# ---------- list / get / limits ----------
def test_limits_endpoint(client):
    body = client.get("/api/videos/limits").json()
    assert ".mp4" in body["allowed_extensions"]
    assert body["max_upload_size_bytes"] == 1024 * 1024


def test_list_and_get(client, video_file):
    assert client.get("/api/videos").json() == []
    first = upload(client, video_file).json()
    second = upload(client, video_file, name="second.mp4").json()
    listed = client.get("/api/videos").json()
    assert [v["id"] for v in listed] == [second["id"], first["id"]]  # newest first
    assert client.get(f"/api/videos/{first['id']}").json()["original_name"] == "sample.mp4"


def test_get_unknown_video_404(client):
    r = client.get("/api/videos/999")
    assert r.status_code == 404
    assert r.json()["detail"] == "Video not found."


def test_non_integer_id_is_422(client):
    assert client.get("/api/videos/abc").status_code == 422


# ---------- playback ----------
def test_stream_returns_file_bytes(client, video_file):
    vid = upload(client, video_file).json()
    r = client.get(f"/api/videos/{vid['id']}/stream")
    assert r.status_code == 200
    assert r.headers["content-type"] == "video/mp4"
    assert r.content == video_file.read_bytes()


def test_stream_supports_range_requests(client, video_file):
    vid = upload(client, video_file).json()
    r = client.get(f"/api/videos/{vid['id']}/stream", headers={"Range": "bytes=0-99"})
    assert r.status_code == 206
    assert len(r.content) == 100
    assert r.content == video_file.read_bytes()[:100]
    assert r.headers["content-range"].startswith("bytes 0-99/")


def test_stream_missing_file_404(client, video_file, upload_dir):
    vid = upload(client, video_file).json()
    for p in upload_dir.iterdir():
        p.unlink()
    r = client.get(f"/api/videos/{vid['id']}/stream")
    assert r.status_code == 404
    assert "missing" in r.json()["detail"].lower()


def test_stream_unknown_video_404(client):
    assert client.get("/api/videos/42/stream").status_code == 404


# ---------- delete ----------
def test_delete_removes_row_and_file(client, video_file, upload_dir, db_session):
    vid = upload(client, video_file).json()
    assert client.delete(f"/api/videos/{vid['id']}").status_code == 204
    assert files_in(upload_dir) == []
    assert db_session.query(Video).count() == 0
    assert client.get(f"/api/videos/{vid['id']}").status_code == 404


def test_delete_unknown_404(client):
    assert client.delete("/api/videos/999").status_code == 404


def test_delete_tolerates_already_missing_file(client, video_file, upload_dir):
    vid = upload(client, video_file).json()
    for p in upload_dir.iterdir():
        p.unlink()
    assert client.delete(f"/api/videos/{vid['id']}").status_code == 204
