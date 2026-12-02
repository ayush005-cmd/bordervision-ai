"""Browser-playable H.264 output, written by piping raw frames into ffmpeg.

OpenCV's own VideoWriter produces MPEG-4 Part 2 ('mp4v'), which browsers do not
play, so frames are streamed to an ffmpeg process that encodes H.264/yuv420p
with the moov atom up front ('+faststart', needed for seeking).

ffmpeg is taken from PATH, or from the `imageio-ffmpeg` package (a pip-installed
static binary) when no system ffmpeg is available.
"""
from __future__ import annotations

import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np


class OutputError(Exception):
    """Raised when the annotated video cannot be produced."""


def find_ffmpeg() -> str:
    system = shutil.which("ffmpeg")
    if system:
        return system
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:
        raise OutputError(
            "ffmpeg was not found. Install ffmpeg, or run 'pip install imageio-ffmpeg'."
        ) from exc


class H264VideoWriter:
    def __init__(
        self,
        path: str | Path,
        fps: float,
        size: tuple[int, int],  # (width, height)
        *,
        crf: int = 23,
        preset: str = "veryfast",
        ffmpeg_path: str | None = None,
    ):
        width, height = size
        if width < 2 or height < 2:
            raise OutputError(f"Invalid output size {width}x{height}.")
        if not (0 < fps <= 1000):
            raise OutputError(f"Invalid output frame rate {fps}.")
        self.path = Path(path)
        self.size = (width, height)
        self.frames_written = 0
        self._closed = False

        cmd = [
            ffmpeg_path or find_ffmpeg(), "-y", "-loglevel", "error",
            "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", f"{width}x{height}",
            "-framerate", f"{fps:.6f}", "-i", "-",
            "-an",
            # libx264 + yuv420p need even dimensions; crop at most one pixel.
            "-vf", "scale=trunc(iw/2)*2:trunc(ih/2)*2",
            "-c:v", "libx264", "-preset", preset, "-crf", str(crf),
            "-pix_fmt", "yuv420p", "-movflags", "+faststart",
            str(self.path),
        ]
        # stderr goes to a temp file (not a pipe) so a chatty encoder can never block us.
        self._stderr = tempfile.TemporaryFile()
        try:
            self._proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=self._stderr)
        except OSError as exc:
            self._stderr.close()
            raise OutputError(f"Could not start ffmpeg: {exc}") from exc

    # -- helpers -----------------------------------------------------------
    def _error_text(self) -> str:
        try:
            self._stderr.seek(0)
            text = self._stderr.read().decode("utf-8", "replace").strip()
        except Exception:
            text = ""
        return text[-400:] or "no details"

    def _cleanup_process(self) -> None:
        if self._proc.poll() is None:
            self._proc.kill()
        try:
            self._proc.wait(timeout=10)
        except Exception:
            pass

    # -- public API --------------------------------------------------------
    def write(self, frame: np.ndarray) -> None:
        if self._closed:
            raise OutputError("The video writer is closed.")
        w, h = self.size
        if not isinstance(frame, np.ndarray) or frame.dtype != np.uint8 or frame.shape != (h, w, 3):
            raise OutputError(f"Frame must be uint8 with shape ({h}, {w}, 3).")
        try:
            self._proc.stdin.write(np.ascontiguousarray(frame).data)
        except (BrokenPipeError, OSError, ValueError) as exc:
            detail = self._error_text()
            self.abort()
            raise OutputError(f"The video encoder stopped unexpectedly: {detail}") from exc
        self.frames_written += 1

    def close(self) -> int:
        """Finish the file. Returns the number of frames written."""
        if self._closed:
            return self.frames_written
        self._closed = True
        try:
            try:
                self._proc.stdin.close()
            except (BrokenPipeError, OSError):
                pass
            try:
                code = self._proc.wait(timeout=120)
            except subprocess.TimeoutExpired:
                self._cleanup_process()
                raise OutputError("The video encoder did not finish in time.")
            if code != 0:
                raise OutputError(f"The video encoder failed (exit code {code}): {self._error_text()}")
            if self.frames_written == 0:
                raise OutputError("No frames were written, so no video was produced.")
        except OutputError:
            self.path.unlink(missing_ok=True)
            raise
        finally:
            self._stderr.close()
        return self.frames_written

    def abort(self) -> None:
        """Stop immediately and delete any partial file. Safe to call repeatedly."""
        was_closed = self._closed
        self._closed = True
        if not was_closed:
            try:
                self._proc.stdin.close()
            except Exception:
                pass
            self._cleanup_process()
            try:
                self._stderr.close()
            except Exception:
                pass
        self.path.unlink(missing_ok=True)

    def __enter__(self) -> "H264VideoWriter":
        return self

    def __exit__(self, exc_type, *_exc) -> None:
        if exc_type is None:
            self.close()
        else:
            self.abort()
