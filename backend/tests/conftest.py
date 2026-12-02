"""Shared fixtures. Tests never touch the real database, upload folder or model file."""
import os
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

os.environ.setdefault("SECRET_KEY", "test-only-secret-key-0123456789abcdef")   # never write a key file into the project during tests

# Make `app` and `cv` importable when running `pytest` from backend/
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import app.models  # noqa: E402,F401  (registers all models)
from app.core.config import get_settings  # noqa: E402
from app.database.session import Base, get_db  # noqa: E402
from app.main import create_app  # noqa: E402
from app.services.analysis_manager import AnalysisManager  # noqa: E402
from app.services.camera_manager import CameraManager  # noqa: E402
from app.services.detection_backend import YoloBackend  # noqa: E402
from tests.authutil import sign_in  # noqa: E402
from tests.fakes import FakeBackend  # noqa: E402


def make_video(path: Path, frames: int = 20, fps: float = 10.0, size=(64, 48), fourcc="mp4v") -> Path:
    """Write a small synthetic video (a moving white square) for tests."""
    w, h = size
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*fourcc), fps, (w, h))
    assert writer.isOpened(), f"OpenCV could not open a writer for {path.suffix}"
    for i in range(frames):
        img = np.zeros((h, w, 3), dtype=np.uint8)
        x = (i * 3) % (w - 10)
        img[10:20, x:x + 10] = 255
        writer.write(img)
    writer.release()
    return path


@pytest.fixture()
def video_file(tmp_path):
    return make_video(tmp_path / "sample.mp4")


@pytest.fixture()
def avi_file(tmp_path):
    return make_video(tmp_path / "sample.avi", fourcc="MJPG")


@pytest.fixture()
def long_video_file(tmp_path):
    """A video with more frames than DetectionPipeline's default
    max_consecutive_invalid, so an 'abort after N bad frames' scenario can
    actually be reached instead of just running out of frames first."""
    return make_video(tmp_path / "long.mp4", frames=80)


@pytest.fixture()
def test_engine():
    """One in-memory SQLite database, shared by every connection in the test
    (StaticPool), so the API thread and the analysis worker thread see the
    same data."""
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture()
def session_factory(test_engine):
    return sessionmaker(bind=test_engine, autoflush=False, expire_on_commit=False)


@pytest.fixture()
def db_session(session_factory):
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def upload_dir(tmp_path):
    d = tmp_path / "uploads"
    d.mkdir()
    return d


@pytest.fixture()
def analysis_dir(tmp_path):
    d = tmp_path / "analyses"
    d.mkdir()
    return d


@pytest.fixture()
def settings_env(upload_dir, analysis_dir, tmp_path, monkeypatch):
    """Point every configurable storage path at throwaway folders. DATABASE_URL
    is left at its default; nothing in the test process reads the real DB
    because the app's init_db is patched out and every session comes from
    the in-memory `test_engine` via dependency/manager overrides."""
    monkeypatch.setenv("UPLOAD_DIRECTORY", str(upload_dir))
    monkeypatch.setenv("EVENT_DIRECTORY", str(tmp_path / "events"))
    monkeypatch.setenv("ANALYSIS_DIRECTORY", str(analysis_dir))
    monkeypatch.setenv("MAX_UPLOAD_SIZE_MB", "1")
    get_settings.cache_clear()
    yield get_settings()
    get_settings.cache_clear()


@pytest.fixture()
def fake_backend():
    return FakeBackend()


def _make_test_app(session_factory, db_session, settings_env, backend, monkeypatch):
    """Build an app wired entirely to test doubles: the in-memory engine for
    both the API and the analysis manager's worker threads, and never the
    real database, upload folder or model file."""
    monkeypatch.setattr("app.main.init_db", lambda *a, **k: None)
    app = create_app()
    app.state.analysis_manager = AnalysisManager(session_factory=session_factory, backend=backend, settings=settings_env)
    app.state.camera_manager = CameraManager(session_factory=session_factory, backend=backend, settings=settings_env)

    def _override_db():
        yield db_session

    app.dependency_overrides[get_db] = _override_db
    return app


@pytest.fixture()
def client(db_session, session_factory, settings_env, monkeypatch):
    """App for Milestone 1/2 tests. Uses the real YoloBackend *class*, but no
    M1/M2 test ever starts an analysis, so no model file or torch is needed."""
    app = _make_test_app(session_factory, db_session, settings_env, YoloBackend(settings_env), monkeypatch)
    with TestClient(app) as c:
        sign_in(c, session_factory, settings_env)       # Milestone 12: every route needs a login; these tests act as an ADMIN
        yield c


@pytest.fixture()
def analysis_client(db_session, session_factory, settings_env, fake_backend, monkeypatch):
    """App for analysis-lifecycle tests: a FakeBackend stands in for the real
    model, so jobs run fast and deterministically with no GPU/CPU inference."""
    app = _make_test_app(session_factory, db_session, settings_env, fake_backend, monkeypatch)
    with TestClient(app) as c:
        sign_in(c, session_factory, settings_env)
        yield c, app.state.analysis_manager
    app.state.analysis_manager.shutdown(timeout=5)
