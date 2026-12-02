"""Production configuration and environment checks (Milestone 11).

`check_runtime` inspects the settings and the host once at start-up and again for the readiness endpoint. Problems that make
correct operation impossible are *errors* (the application refuses to start); things an operator should know about but that do
not stop it working are *warnings* (logged and shown by /api/health/ready).
"""
from __future__ import annotations

import os
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

from app.core.config import Settings


@dataclass
class RuntimeReport:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    free_disk_mb: float | None = None

    @property
    def ok(self) -> bool:
        return not self.errors


def _writable(directory: Path) -> str | None:
    try:
        directory.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=directory, prefix=".write-test-", delete=True):
            pass
        return None
    except OSError as exc:
        return f"{type(exc).__name__}: {exc.strerror or exc}"


def free_disk_mb(path: Path) -> float | None:
    probe = path
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    try:
        return round(shutil.disk_usage(probe).free / 1048576, 1)
    except OSError:
        return None


def check_runtime(settings: Settings, *, check_disk: bool = True) -> RuntimeReport:
    rep = RuntimeReport()
    for label, folder in (("upload", settings.upload_path), ("event", settings.event_path), ("analysis", settings.analysis_path)):
        problem = _writable(folder)
        if problem:
            rep.errors.append(f"The {label} directory '{folder}' is not writable ({problem}).")
    url = settings.sqlalchemy_url
    if url.startswith("sqlite:///") and ":memory:" not in url:
        db_dir = Path(url.replace("sqlite:///", "", 1)).parent
        problem = _writable(db_dir)
        if problem:
            rep.errors.append(f"The database directory '{db_dir}' is not writable ({problem}).")
    if not settings.model_file.exists():
        rep.warnings.append(f"The detection model file '{settings.model_file.name}' is missing: analyses and live cameras cannot start (run scripts/download_model.py).")
    if not settings.allowed_class_list:
        rep.errors.append("ALLOWED_CLASSES is empty: nothing could be detected.")
    for origin in settings.cors_origin_list:
        parsed = urlparse(origin)
        if origin != "*" and (parsed.scheme not in ("http", "https") or not parsed.netloc or parsed.path not in ("", "/")):
            rep.errors.append(f"CORS origin '{origin}' is not a valid scheme://host[:port] origin.")
    if "*" in settings.cors_origin_list:
        rep.warnings.append("CORS_ORIGINS contains '*': any website may call this API from a browser.")
    if settings.live_reconnect_initial_s > settings.live_reconnect_max_s:
        rep.errors.append("LIVE_RECONNECT_INITIAL_S must not exceed LIVE_RECONNECT_MAX_S.")
    if settings.live_stale_after_s < 2 / settings.live_max_fps:
        rep.warnings.append("LIVE_STALE_AFTER_S is shorter than two frame intervals: cameras may flicker Offline.")
    if settings.live_stall_after_s <= settings.live_stale_after_s:
        rep.errors.append("LIVE_STALL_AFTER_S must be longer than LIVE_STALE_AFTER_S, or healthy cameras would be restarted.")
    if settings.live_stall_after_s <= settings.live_inference_timeout_s:
        rep.errors.append("LIVE_STALL_AFTER_S must be longer than LIVE_INFERENCE_TIMEOUT_S: a camera waiting for the model is not stuck.")
    if settings.live_inference_timeout_s < 1.0:
        rep.warnings.append("LIVE_INFERENCE_TIMEOUT_S under 1 s will report slow-but-working inference as failures.")
    if settings.device != "cpu":
        rep.warnings.append(f"DEVICE is '{settings.device}': only CPU inference has been validated in this project.")
    if settings.max_live_cameras > (os.cpu_count() or 1) * 2:
        rep.warnings.append(f"MAX_LIVE_CAMERAS={settings.max_live_cameras} is high for {os.cpu_count()} CPU(s); see the measured limit in the README.")
    if settings.allow_public_registration:
        rep.warnings.append("ALLOW_PUBLIC_REGISTRATION is on: anyone can create a read-only DEMO_VIEWER account. Turn it off for a real deployment.")
    if not settings.secret_key:
        rep.warnings.append("SECRET_KEY is not set: camera credentials are encrypted with a generated key file in data/. Set SECRET_KEY to manage it yourself.")
    if not settings.cookie_secure and any(urlparse(o).scheme == "https" for o in settings.cors_origin_list):
        rep.warnings.append("COOKIE_SECURE is off although an https origin is configured: the session cookie would also travel over plain HTTP.")
    if check_disk:
        rep.free_disk_mb = free_disk_mb(settings.analysis_path)
        if rep.free_disk_mb is not None and rep.free_disk_mb < settings.min_free_disk_mb:
            rep.warnings.append(f"Only {rep.free_disk_mb} MB free on the data volume (minimum {settings.min_free_disk_mb} MB).")
    return rep
