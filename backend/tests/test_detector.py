import numpy as np
import pytest

from cv.detector import (
    ConfigError, Detection, DetectorConfig, DetectorError, InvalidFrameError,
    ModelNotFoundError, YoloDetector, load_yolo_model, resolve_device, validate_frame,
)
from tests.fakes import COCO_SUBSET, FakeModel, RawResultModel, make_yolo_detector

FRAME = np.zeros((100, 200, 3), dtype=np.uint8)  # height 100, width 200


# ---------------------------------------------------------------- initialisation
def test_initialises_with_default_classes():
    det, _ = make_yolo_detector()
    assert set(det.allowed_classes.values()) == {"person", "car", "motorcycle", "bus", "truck"}
    assert det.device == "cpu"


def test_allowed_classes_are_configurable():
    det, _ = make_yolo_detector(allowed_classes=("Person", "DOG"))
    assert det.allowed_classes == {0: "person", 16: "dog"}  # names are case-insensitive


def test_unsupported_class_is_rejected_at_startup():
    with pytest.raises(DetectorError, match="does not support.*helicopter"):
        make_yolo_detector(allowed_classes=("person", "helicopter"))


def test_model_without_names_is_rejected():
    with pytest.raises(DetectorError, match="class names"):
        YoloDetector(DetectorConfig(), FakeModel(names={}))


def test_model_names_may_be_a_list():
    det = YoloDetector(DetectorConfig(allowed_classes=("person",)), FakeModel(names=["person", "car"]))
    assert det.allowed_classes == {0: "person"}


@pytest.mark.parametrize("kwargs", [
    {"confidence": 0}, {"confidence": 1.5}, {"iou": 0}, {"iou": 2},
    {"imgsz": 8}, {"imgsz": 640.5}, {"device": "tpu"}, {"allowed_classes": ()}, {"allowed_classes": ("  ",)},
])
def test_invalid_config_is_rejected(kwargs):
    with pytest.raises(ConfigError):
        DetectorConfig(**kwargs)


def test_missing_model_file_has_clear_error(tmp_path):
    with pytest.raises(ModelNotFoundError, match="download_model.py"):
        load_yolo_model(tmp_path / "nope.pt")


def test_corrupt_model_file_has_clear_error(tmp_path):
    bad = tmp_path / "bad.pt"
    bad.write_bytes(b"not a model")
    pytest.importorskip("ultralytics")
    with pytest.raises(DetectorError, match="Could not load model"):
        load_yolo_model(bad)


# ---------------------------------------------------------------- inference settings
def test_config_values_are_passed_to_the_model():
    det, model = make_yolo_detector(confidence=0.4, iou=0.6, imgsz=320, device="cpu")
    det.detect(FRAME)
    call = model.calls[0]
    assert (call["conf"], call["iou"], call["imgsz"], call["device"]) == (0.4, 0.6, 320, "cpu")
    assert call["classes"] == [0, 2, 3, 5, 7]  # COCO ids of the allowed classes only
    assert call["verbose"] is False


# ---------------------------------------------------------------- class filtering
def test_only_allowed_classes_are_returned():
    rows = [
        (10, 10, 50, 80, 0.9, 0),    # person  -> kept
        (60, 10, 90, 50, 0.9, 16),   # dog     -> dropped
        (100, 10, 150, 60, 0.9, 2),  # car     -> kept
        (5, 5, 20, 20, 0.9, 1),      # bicycle -> dropped (not in allowed set)
    ]
    det, _ = make_yolo_detector(rows)
    out = det.detect(FRAME)
    assert [d.class_name for d in out] == ["person", "car"] or {d.class_name for d in out} == {"person", "car"}
    assert all(d.class_id in (0, 2) for d in out)


def test_class_names_and_ids_are_consistent():
    det, _ = make_yolo_detector([(10, 10, 50, 80, 0.9, 7)])
    (d,) = det.detect(FRAME)
    assert (d.class_id, d.class_name) == (7, "truck")


# ---------------------------------------------------------------- confidence filtering
def test_low_confidence_detections_are_dropped_even_if_model_returns_them():
    rows = [(10, 10, 50, 80, 0.20, 0), (60, 10, 90, 60, 0.35, 0), (100, 10, 150, 60, 0.80, 0)]
    det, _ = make_yolo_detector(rows, confidence=0.35)
    assert [round(d.confidence, 2) for d in det.detect(FRAME)] == [0.80, 0.35]  # boundary value kept


def test_results_sorted_by_confidence_descending():
    rows = [(1, 1, 20, 20, 0.5, 0), (30, 1, 60, 40, 0.9, 0), (70, 1, 90, 40, 0.7, 0)]
    det, _ = make_yolo_detector(rows)
    confs = [d.confidence for d in det.detect(FRAME)]
    assert confs == sorted(confs, reverse=True)


# ---------------------------------------------------------------- box handling
def test_boxes_are_clipped_to_the_frame():
    det, _ = make_yolo_detector([(-20, -5, 500, 300, 0.9, 0)])
    (d,) = det.detect(FRAME)
    assert d.bbox == (0.0, 0.0, 199.0, 99.0)  # width 200 -> max x 199, height 100 -> max y 99


@pytest.mark.parametrize("row", [
    (50, 50, 50, 80, 0.9, 0),            # zero width
    (50, 50, 80, 50, 0.9, 0),            # zero height
    (80, 50, 50, 80, 0.9, 0),            # inverted
    (float("nan"), 5, 20, 20, 0.9, 0),   # NaN coordinate
    (300, 300, 400, 400, 0.9, 0),        # entirely outside -> degenerate after clipping
    (10, 10, 50, 50, float("nan"), 0),   # NaN confidence
])
def test_degenerate_boxes_are_dropped(row):
    det, _ = make_yolo_detector([row])
    assert det.detect(FRAME) == []


def test_no_detections_returns_empty_list():
    det, _ = make_yolo_detector([])
    assert det.detect(FRAME) == []


def test_detection_to_dict_is_json_friendly():
    d = Detection(0, "person", 0.87654, (1.234, 2.0, 30.55, 40.0))
    assert d.to_dict() == {"class_id": 0, "class_name": "person", "confidence": 0.8765, "bbox": [1.2, 2.0, 30.6, 40.0]}


# ---------------------------------------------------------------- invalid frames
@pytest.mark.parametrize("bad", [
    None,
    "frame",
    [[1, 2, 3]],
    np.zeros((10, 10), dtype=np.uint8),             # grayscale
    np.zeros((10, 10, 4), dtype=np.uint8),          # BGRA
    np.zeros((10, 10, 3), dtype=np.float32),        # wrong dtype
    np.zeros((0, 10, 3), dtype=np.uint8),           # empty
    np.zeros((1, 1, 3), dtype=np.uint8),            # too small
])
def test_invalid_frames_raise_and_never_reach_the_model(bad):
    det, model = make_yolo_detector()
    with pytest.raises(InvalidFrameError):
        det.detect(bad)
    assert model.calls == []


def test_validate_frame_accepts_good_frame():
    validate_frame(FRAME)


# ---------------------------------------------------------------- model failures
def test_model_exception_becomes_detector_error():
    det = YoloDetector(DetectorConfig(), FakeModel(raises=RuntimeError("out of memory")))
    with pytest.raises(DetectorError, match="Detection failed: out of memory"):
        det.detect(FRAME)


@pytest.mark.parametrize("result", [
    [type("R", (), {"boxes": type("B", (), {"xyxy": [[1, 2, 3]], "conf": [0.5], "cls": [0]})()})()],   # bad shape
    [type("R", (), {"boxes": type("B", (), {"xyxy": [[1, 2, 3, 4]], "conf": [0.5, 0.6], "cls": [0]})()})()],  # lengths differ
])
def test_malformed_model_output_is_reported(result):
    det = YoloDetector(DetectorConfig(), RawResultModel(result))
    with pytest.raises(DetectorError, match="Malformed model output"):
        det.detect(FRAME)


@pytest.mark.parametrize("result", [None, [], [type("R", (), {"boxes": None})()]])
def test_missing_boxes_mean_no_detections(result):
    det = YoloDetector(DetectorConfig(), RawResultModel(result))
    assert det.detect(FRAME) == []


def test_warmup_runs_one_inference():
    det, model = make_yolo_detector(imgsz=96)
    det.warmup()
    assert len(model.calls) == 1


# ---------------------------------------------------------------- device selection
def test_cpu_device_needs_no_torch():
    assert resolve_device("cpu") == "cpu"


def test_cuda_request_without_gpu_fails_clearly():
    torch = pytest.importorskip("torch")
    if torch.cuda.is_available():
        pytest.skip("a CUDA GPU is present on this machine")
    with pytest.raises(DetectorError, match="no CUDA GPU"):
        resolve_device("cuda")
    with pytest.raises(DetectorError):
        make_yolo_detector(device="cuda:0")


def test_auto_device_resolves_to_something_valid():
    pytest.importorskip("torch")
    assert resolve_device("auto") in {"cpu", "mps"} or resolve_device("auto").startswith("cuda")
