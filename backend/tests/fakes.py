"""Test doubles. They stand in for the YOLO *model* only; the code under test
(filtering, validation, pipeline, job manager) always runs for real.
"""
from __future__ import annotations

import threading
import time
from typing import Iterable

import numpy as np

from cv.detector import Detection, DetectorConfig, DetectorError, InvalidFrameError, YoloDetector

COCO_SUBSET = {0: "person", 1: "bicycle", 2: "car", 3: "motorcycle", 5: "bus", 7: "truck", 16: "dog"}


class _Boxes:
    def __init__(self, rows):
        arr = np.array(rows, dtype=float).reshape(-1, 6)
        self.xyxy = arr[:, 0:4]
        self.conf = arr[:, 4]
        self.cls = arr[:, 5]


class _Result:
    def __init__(self, rows):
        self.boxes = _Boxes(rows)


class FakeModel:
    """Mimics the part of an Ultralytics model that YoloDetector uses.

    `rows` are (x1, y1, x2, y2, confidence, class_id). The fake returns them
    unfiltered - a misbehaving model - so tests prove YoloDetector enforces its
    own class/confidence rules. `calls` records the keyword arguments received.
    """

    def __init__(self, rows: Iterable[tuple] = (), names=None, raises: Exception | None = None):
        self.rows = list(rows)
        self.names = COCO_SUBSET if names is None else names
        self.raises = raises
        self.calls: list[dict] = []

    def predict(self, frame, **kwargs):
        self.calls.append(kwargs)
        if self.raises:
            raise self.raises
        return [_Result(self.rows)]


class RawResultModel(FakeModel):
    """Returns whatever object it was given, to test malformed model output."""

    def __init__(self, result, names=None):
        super().__init__(names=names)
        self._result = result

    def predict(self, frame, **kwargs):
        self.calls.append(kwargs)
        return self._result


class ScriptedDetector:
    """A Detector whose behaviour is scripted per call (for pipeline/job tests)."""

    def __init__(
        self,
        per_frame: list[Detection] | None = None,
        *,
        delay: float = 0.0,
        fail_on_call: int | None = None,
        invalid_on_calls: Iterable[int] = (),
        gate: threading.Event | None = None,
        gate_after: int = 0,
        reached_gate: threading.Event | None = None,
    ):
        self.per_frame = per_frame if per_frame is not None else [
            Detection(0, "person", 0.9, (5.0, 5.0, 30.0, 40.0))
        ]
        self.delay = delay
        self.fail_on_call = fail_on_call
        self.invalid_on_calls = set(invalid_on_calls)
        self.gate = gate
        self.gate_after = gate_after
        self.reached_gate = reached_gate
        self.calls = 0
        self.warmed = False

    def warmup(self):
        self.warmed = True

    def detect(self, frame):
        self.calls += 1
        n = self.calls
        if self.gate is not None and n > self.gate_after:
            if self.reached_gate is not None:
                self.reached_gate.set()
            self.gate.wait(timeout=10)
        if self.delay:
            time.sleep(self.delay)
        if n in self.invalid_on_calls:
            raise InvalidFrameError("scripted invalid frame")
        if self.fail_on_call == n:
            raise DetectorError("scripted model failure")
        return list(self.per_frame)


class FakeBackend:
    """DetectionBackend double for API/job tests (no model file, no torch)."""

    model_name = "fake-model.pt"

    def __init__(self, detector: ScriptedDetector | None = None, preflight_error=None):
        self.detector = detector or ScriptedDetector()
        self.preflight_error = preflight_error
        self.configs: list[DetectorConfig] = []

    def preflight(self):
        if self.preflight_error:
            raise self.preflight_error

    def create_detector(self, config: DetectorConfig):
        self.configs.append(config)
        return self.detector


def make_yolo_detector(rows=(), **config_kwargs) -> tuple[YoloDetector, FakeModel]:
    model = FakeModel(rows)
    return YoloDetector(DetectorConfig(**config_kwargs), model), model
