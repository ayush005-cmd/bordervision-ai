#!/usr/bin/env python3
"""Download the pretrained YOLO weights used by this project.

No training happens here or anywhere else in the project: this fetches the
official Ultralytics-published weights for a lightweight COCO-pretrained
model (yolo11n = YOLO11 'nano'), chosen because it is the fastest of the
YOLO11 family and the most practical for CPU-only inference.

Usage:
    python scripts/download_model.py [--model yolo11n.pt] [--dest models/]
"""
from __future__ import annotations

import argparse
import sys
import urllib.request
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
# Try a few release tags in case the asset moved between Ultralytics versions.
RELEASE_TAGS = ("v8.3.0", "v8.4.0", "v8.2.0")
MIN_EXPECTED_BYTES = 1_000_000  # a genuine yolo11n.pt is a few MB; catches HTML error pages


def download(model: str, dest: Path) -> Path:
    dest.mkdir(parents=True, exist_ok=True)
    out_path = dest / model
    if out_path.is_file() and out_path.stat().st_size > MIN_EXPECTED_BYTES:
        print(f"Already present: {out_path} ({out_path.stat().st_size:,} bytes). Delete it to re-download.")
        return out_path

    tmp_path = out_path.with_suffix(out_path.suffix + ".part")
    last_error: Exception | None = None
    for tag in RELEASE_TAGS:
        url = f"https://github.com/ultralytics/assets/releases/download/{tag}/{model}"
        print(f"Trying {url} ...")
        try:
            with urllib.request.urlopen(url, timeout=60) as resp, tmp_path.open("wb") as fh:
                while chunk := resp.read(1024 * 1024):
                    fh.write(chunk)
        except Exception as exc:  # noqa: BLE001 - we try the next tag either way
            last_error = exc
            tmp_path.unlink(missing_ok=True)
            continue
        size = tmp_path.stat().st_size
        if size < MIN_EXPECTED_BYTES:
            last_error = RuntimeError(f"Downloaded file is too small ({size} bytes); likely not the real weights.")
            tmp_path.unlink(missing_ok=True)
            continue
        tmp_path.rename(out_path)
        print(f"Saved {out_path} ({size:,} bytes).")
        return out_path

    raise SystemExit(f"Could not download '{model}' from any known release. Last error: {last_error}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default="yolo11n.pt", help="Weights filename (default: yolo11n.pt)")
    parser.add_argument("--dest", default=str(PROJECT_ROOT / "models"), help="Destination directory")
    args = parser.parse_args()
    download(args.model, Path(args.dest))


if __name__ == "__main__":
    main()
