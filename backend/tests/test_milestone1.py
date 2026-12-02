from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError
import pytest

from app.core.config import Settings
from app.models.camera import Camera
from app.models.event import Event


def test_health_endpoint(client):
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["database"] == "ok"
    assert "version" in body


def test_unknown_route_returns_404(client):
    assert client.get("/api/does-not-exist").status_code == 404


def test_tables_created(db_session):
    names = set(inspect(db_session.get_bind()).get_table_names())
    assert {"cameras", "events"} <= names


def test_camera_event_relationship(db_session):
    cam = Camera(name="Camera 01", location="North gate", source_type="video_file")
    db_session.add(cam)
    db_session.commit()
    db_session.add(Event(camera_id=cam.id, event_type="zone_entry", severity="CRITICAL",
                         object_type="person", track_id=12))
    db_session.commit()
    assert db_session.get(Camera, cam.id).events[0].track_id == 12


def test_camera_name_unique(db_session):
    db_session.add(Camera(name="Camera 01"))
    db_session.commit()
    db_session.add(Camera(name="Camera 01"))
    with pytest.raises(IntegrityError):
        db_session.commit()


def test_settings_validation():
    with pytest.raises(ValueError):
        Settings(confidence_threshold=1.5)
    with pytest.raises(ValueError):
        Settings(max_upload_size_mb=0)


def test_settings_defaults():
    s = Settings()
    assert 0 <= s.confidence_threshold <= 1
    assert s.max_upload_size_bytes == s.max_upload_size_mb * 1024 * 1024
    assert s.sqlalchemy_url.startswith("sqlite:///")
