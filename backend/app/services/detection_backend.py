"""Bridge between application settings and the CV layer's detector.

The YOLO model is loaded once, on first use, and reused by every analysis
(loading takes seconds and hundreds of MB; inference calls are cheap by
comparison). Tests substitute a fake backend with the same two methods.
"""
from __future__ import annotations

import importlib.util
import logging
import threading
from typing import Any, Protocol

from app.core.config import Settings
from app.services.errors import ServiceError
from cv.detector import Detector, DetectorConfig, YoloDetector, load_yolo_model

logger = logging.getLogger(__name__)


class DetectionBackend(Protocol):
    model_name: str

    def preflight(self) -> None: ...

    def create_detector(self, config: DetectorConfig) -> Detector: ...


class YoloBackend:
    def __init__(self, settings: Settings):
        self._settings = settings
        self._model: Any = None
        self._lock = threading.Lock()

    @property
    def model_name(self) -> str:
        return self._settings.model_file.name

    def model_available(self) -> bool:
        return self._settings.model_file.is_file()

    def preflight(self) -> None:
        """Fail fast, with a clear message, before a job is created."""
        if not self.model_available():
            raise ServiceError(
                f"Detection model not found at '{self._settings.model_path}'. "
                "Run 'python scripts/download_model.py' or set MODEL_PATH.",
                503,
            )
        if importlib.util.find_spec("ultralytics") is None:
            raise ServiceError("The 'ultralytics' package is not installed on the server.", 503)

    def create_detector(self, config: DetectorConfig) -> Detector:
        with self._lock:
            if self._model is None:
                logger.info("Loading YOLO model %s", self._settings.model_file)
                self._model = load_yolo_model(self._settings.model_file)
            model = self._model
        return YoloDetector(config, model)
