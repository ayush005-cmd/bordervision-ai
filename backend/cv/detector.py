"""Object detection (pure computer vision; no web or database imports).

The detector turns one BGR video frame into a list of plain `Detection`
objects. `YoloDetector` wraps an Ultralytics YOLO model, but it only relies on
the small interface the model exposes (`names` and `predict(...)`), so tests can
pass a stand-in model object. That stand-in is a test seam for the *model*; all
of this module's own logic (class filtering, thresholds, frame validation,
box clipping) still runs for real.

Security note: YOLO weights are PyTorch pickle files, so `load_yolo_model`
must only ever be given a path chosen by the server operator (MODEL_PATH),
never one supplied by an API client.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import numpy as np

DEFAULT_ALLOWED_CLASSES: tuple[str, ...] = ("person", "car", "motorcycle", "bus", "truck")
_DEVICE_RE = re.compile(r"^(auto|cpu|mps|cuda(:\d+)?)$")


# --------------------------------------------------------------------------- errors
class DetectorError(Exception):
    """Base class for detector failures that have a user-readable message."""


class ConfigError(DetectorError):
    """Invalid detector configuration."""


class ModelNotFoundError(DetectorError):
    """The model weights file does not exist."""


class InvalidFrameError(DetectorError):
    """The frame is not a usable BGR image. Recoverable: callers may skip it."""


# --------------------------------------------------------------------------- data
@dataclass(frozen=True)
class Detection:
    class_id: int
    class_name: str
    confidence: float
    bbox: tuple[float, float, float, float]  # (x1, y1, x2, y2) in pixels

    def to_dict(self) -> dict[str, Any]:
        x1, y1, x2, y2 = self.bbox
        return {
            "class_id": self.class_id,
            "class_name": self.class_name,
            "confidence": round(self.confidence, 4),
            "bbox": [round(x1, 1), round(y1, 1), round(x2, 1), round(y2, 1)],
        }


@dataclass(frozen=True)
class DetectorConfig:
    """Every inference setting lives here; nothing is hard-coded elsewhere."""

    confidence: float = 0.10
    iou: float = 0.5
    imgsz: int = 640
    device: str = "cpu"  # auto | cpu | mps | cuda | cuda:N
    allowed_classes: tuple[str, ...] = DEFAULT_ALLOWED_CLASSES

    def __post_init__(self) -> None:
        if not (isinstance(self.confidence, (int, float)) and 0.0 < self.confidence <= 1.0):
            raise ConfigError("confidence must be in (0, 1].")
        if not (isinstance(self.iou, (int, float)) and 0.0 < self.iou <= 1.0):
            raise ConfigError("iou must be in (0, 1].")
        if not (isinstance(self.imgsz, int) and 32 <= self.imgsz <= 4096):
            raise ConfigError("imgsz must be an integer between 32 and 4096.")
        if not _DEVICE_RE.match(str(self.device).lower()):
            raise ConfigError("device must be one of: auto, cpu, mps, cuda, cuda:N.")
        names = tuple(dict.fromkeys(str(n).strip().lower() for n in self.allowed_classes if str(n).strip()))
        if not names:
            raise ConfigError("allowed_classes must contain at least one class name.")
        object.__setattr__(self, "allowed_classes", names)
        object.__setattr__(self, "device", str(self.device).lower())


class Detector(Protocol):
    def detect(self, frame: np.ndarray) -> list[Detection]: ...


# --------------------------------------------------------------------------- helpers
def resolve_device(requested: str) -> str:
    """Turn 'auto'/'cuda'/... into a concrete device or raise a clear error."""
    requested = requested.lower()
    if requested == "cpu":
        return "cpu"  # no torch import needed
    try:
        import torch
    except ImportError as exc:
        raise DetectorError("PyTorch is not installed.") from exc

    cuda_ok = torch.cuda.is_available()
    mps_ok = bool(getattr(torch.backends, "mps", None) and torch.backends.mps.is_available())

    if requested == "auto":
        return "cuda:0" if cuda_ok else ("mps" if mps_ok else "cpu")
    if requested == "mps":
        if not mps_ok:
            raise DetectorError("device 'mps' was requested but is not available. Use DEVICE=cpu or DEVICE=auto.")
        return "mps"
    # cuda or cuda:N
    if not cuda_ok:
        raise DetectorError("device 'cuda' was requested but no CUDA GPU is available. Use DEVICE=cpu or DEVICE=auto.")
    index = int(requested.split(":")[1]) if ":" in requested else 0
    if index >= torch.cuda.device_count():
        raise DetectorError(f"CUDA device {index} does not exist ({torch.cuda.device_count()} available).")
    return f"cuda:{index}"


def validate_frame(frame: Any) -> None:
    """Raise InvalidFrameError unless `frame` is a non-empty uint8 BGR image."""
    if not isinstance(frame, np.ndarray):
        raise InvalidFrameError("Frame must be a NumPy array.")
    if frame.dtype != np.uint8:
        raise InvalidFrameError(f"Frame must be uint8, got {frame.dtype}.")
    if frame.ndim != 3 or frame.shape[2] != 3:
        raise InvalidFrameError("Frame must be a BGR image of shape (height, width, 3).")
    if frame.shape[0] < 2 or frame.shape[1] < 2:
        raise InvalidFrameError("Frame is empty or too small.")


def _to_numpy(value: Any) -> np.ndarray:
    """Accept torch tensors (Ultralytics) or plain arrays/lists (test doubles)."""
    if hasattr(value, "detach"):
        value = value.detach()
    if hasattr(value, "cpu"):
        value = value.cpu()
    if hasattr(value, "numpy"):
        value = value.numpy()
    return np.asarray(value)


def _read_class_names(model: Any) -> dict[int, str]:
    names = getattr(model, "names", None)
    if isinstance(names, dict):
        mapping = {int(k): str(v) for k, v in names.items()}
    elif isinstance(names, (list, tuple)):
        mapping = {i: str(v) for i, v in enumerate(names)}
    else:
        mapping = {}
    if not mapping:
        raise DetectorError("The model does not expose class names, so it cannot be used.")
    return mapping


def load_yolo_model(model_path: str | Path) -> Any:
    """Load Ultralytics YOLO weights from disk. Never downloads anything."""
    path = Path(model_path)
    if not path.is_file():
        raise ModelNotFoundError(
            f"Model file not found: {path}. Run 'python scripts/download_model.py' or set MODEL_PATH."
        )
    try:
        import os

        # Ultralytics may pip-install packages at runtime; a server must not.
        os.environ.setdefault("YOLO_AUTOINSTALL", "False")
        from ultralytics import YOLO
    except ImportError as exc:
        raise DetectorError("The 'ultralytics' package is not installed.") from exc
    try:
        return YOLO(str(path))
    except Exception as exc:  # corrupt / incompatible weights
        raise DetectorError(f"Could not load model '{path.name}': {exc}") from exc


# --------------------------------------------------------------------------- detector
class YoloDetector:
    """Detect people and vehicles in single frames with a YOLO model."""

    def __init__(self, config: DetectorConfig, model: Any):
        self.config = config
        self._model = model
        self._device = resolve_device(config.device)

        names = _read_class_names(model)
        by_name = {v.lower(): k for k, v in names.items()}
        missing = [c for c in config.allowed_classes if c not in by_name]
        if missing:
            raise DetectorError(
                f"The model does not support class(es): {', '.join(missing)}. "
                f"Available: {', '.join(sorted(by_name))}."
            )
        # id -> name, restricted to the allowed classes
        self._allowed: dict[int, str] = {by_name[c]: c for c in config.allowed_classes}

    @property
    def device(self) -> str:
        return self._device

    @property
    def allowed_classes(self) -> dict[int, str]:
        return dict(self._allowed)

    def warmup(self) -> None:
        """Run one blank-frame inference so first-use overhead is not measured as speed."""
        size = self.config.imgsz
        self.detect(np.zeros((size, size, 3), dtype=np.uint8))

    def detect(self, frame: np.ndarray) -> list[Detection]:
        validate_frame(frame)
        cfg = self.config
        try:
            results = self._model.predict(
                frame,
                conf=cfg.confidence,
                iou=cfg.iou,
                imgsz=cfg.imgsz,
                device=self._device,
                classes=sorted(self._allowed),
                verbose=False,
            )
        except DetectorError:
            raise
        except Exception as exc:
            raise DetectorError(f"Detection failed: {exc}") from exc
        return self._parse(results, frame.shape)

    # -- internals ---------------------------------------------------------
    def _parse(self, results: Any, frame_shape: tuple[int, ...]) -> list[Detection]:
        if results is None or len(results) == 0:
            return []
        boxes = getattr(results[0], "boxes", None)
        if boxes is None:
            return []
        try:
            xyxy = _to_numpy(boxes.xyxy).reshape(-1, 4)
            conf = _to_numpy(boxes.conf).reshape(-1)
            cls = _to_numpy(boxes.cls).reshape(-1)
        except Exception as exc:
            raise DetectorError(f"Malformed model output: {exc}") from exc
        if not (len(xyxy) == len(conf) == len(cls)):
            raise DetectorError("Malformed model output: box, score and class counts differ.")

        height, width = frame_shape[:2]
        found: list[Detection] = []
        for (x1, y1, x2, y2), score, class_id in zip(xyxy, conf, cls):
            class_id = int(class_id)
            score = float(score)
            # Enforce our own invariants regardless of what the model returned.
            if class_id not in self._allowed:
                continue
            if not math.isfinite(score) or score < self.config.confidence:
                continue
            if not all(math.isfinite(float(v)) for v in (x1, y1, x2, y2)):
                continue
            x1 = min(max(float(x1), 0.0), width - 1.0)
            x2 = min(max(float(x2), 0.0), width - 1.0)
            y1 = min(max(float(y1), 0.0), height - 1.0)
            y2 = min(max(float(y2), 0.0), height - 1.0)
            if x2 <= x1 or y2 <= y1:
                continue  # degenerate box after clipping
            found.append(Detection(class_id, self._allowed[class_id], score, (x1, y1, x2, y2)))
        found.sort(key=lambda d: d.confidence, reverse=True)
        return found
