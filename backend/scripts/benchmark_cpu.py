#!/usr/bin/env python3
"""Measure real YOLO inference speed on this machine's CPU, at a few image
sizes, so the project's performance claims are measured, not guessed.

Usage (from backend/):  .venv/bin/python scripts/benchmark_cpu.py
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import cv2

from app.core.config import get_settings
from cv.detector import DetectorConfig, YoloDetector, load_yolo_model

VIDEO = Path(
    "/tmp/claude-0/-home-claude/f001a576-4fe3-582a-a73c-f455fafd798d/scratchpad/samples/vtest.avi"
)
N_FRAMES = 40
SIZES = (320, 480, 640)


def load_frames(path: Path, n: int) -> list:
    cap = cv2.VideoCapture(str(path))
    frames = []
    try:
        for _ in range(n):
            ok, frame = cap.read()
            if not ok:
                break
            frames.append(frame)
    finally:
        cap.release()
    return frames


def main() -> None:
    settings = get_settings()
    if not settings.model_file.is_file():
        raise SystemExit(f"Model weights not found at {settings.model_file}. Run scripts/download_model.py.")
    if not VIDEO.is_file():
        raise SystemExit(f"Sample video not found at {VIDEO}.")

    import os
    print(f"CPU count (os.cpu_count): {os.cpu_count()}")
    frames = load_frames(VIDEO, N_FRAMES)
    print(f"Loaded {len(frames)} real frames from {VIDEO.name} ({frames[0].shape[1]}x{frames[0].shape[0]})\n")

    model = load_yolo_model(settings.model_file)  # load once, reuse for every size

    print(f"{'imgsz':>6} | {'warmup(s)':>10} | {'total(s)':>9} | {'fps':>7} | {'avg_ms':>8} | detections")
    print("-" * 70)
    for size in SIZES:
        detector = YoloDetector(DetectorConfig(confidence=0.35, imgsz=size, device="cpu"), model)
        t0 = time.perf_counter()
        detector.warmup()
        warmup_s = time.perf_counter() - t0

        total_detections = 0
        t0 = time.perf_counter()
        for frame in frames:
            total_detections += len(detector.detect(frame))
        elapsed = time.perf_counter() - t0

        fps = len(frames) / elapsed
        avg_ms = 1000 * elapsed / len(frames)
        print(f"{size:>6} | {warmup_s:>10.2f} | {elapsed:>9.2f} | {fps:>7.2f} | {avg_ms:>8.1f} | {total_detections}")


if __name__ == "__main__":
    main()
