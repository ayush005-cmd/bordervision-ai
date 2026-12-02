#!/usr/bin/env python3
"""Simulated network camera for development and tests (Milestone 10).

Serves a recorded video as a live HTTP MJPEG stream, in real time, looping, from its own process or thread - so the
platform sees it exactly as it sees an IP camera: a network address that delivers frames at a fixed rate, can require
credentials, and can disappear (stop the process) and come back (start it again).

    python scripts/camera_simulator.py --video path/to/video.avi --port 8801 [--offset 20] [--fps 10]
                                       [--user name --password secret]

Each running simulator is an independent camera: its own process, port, playback position and (optionally) credentials.
The footage is a recording, so a simulated camera shows what the file shows; it does not create new scenes.
"""
from __future__ import annotations

import argparse
import base64
import signal
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import cv2

BOUNDARY = "frame"


class SimulatedCamera:
    def __init__(self, video: str | Path, port: int, *, fps: float | None = None, offset_s: float = 0.0,
                 user: str | None = None, password: str | None = None, host: str = "127.0.0.1", quality: int = 80):
        self.video, self.port, self.host, self.quality = str(video), port, host, quality
        self.fps, self.offset_s, self.user, self.password = fps, offset_s, user, password
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._alive = threading.Event()
        self.clients_served = 0

    @property
    def url(self) -> str:
        return f"http://{self.host}:{self.port}/stream.mjpg"

    def start(self) -> "SimulatedCamera":
        cam = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_a):          # quiet
                pass

            def _authorised(self) -> bool:
                if not cam.user:
                    return True
                want = "Basic " + base64.b64encode(f"{cam.user}:{cam.password or ''}".encode()).decode()
                return self.headers.get("Authorization") == want

            def do_GET(self):
                if self.path == "/health":
                    self.send_response(200); self.send_header("Content-Length", "2"); self.end_headers(); self.wfile.write(b"ok")
                    return
                if self.path != "/stream.mjpg":
                    self.send_error(404)
                    return
                if not self._authorised():
                    self.send_response(401)
                    self.send_header("WWW-Authenticate", 'Basic realm="camera"')
                    self.send_header("Content-Length", "0"); self.send_header("Connection", "close"); self.end_headers()
                    self.close_connection = True
                    return
                cam.clients_served += 1
                cap = cv2.VideoCapture(cam.video)
                if not cap.isOpened():
                    self.send_error(500)
                    return
                native = cap.get(cv2.CAP_PROP_FPS) or 10.0
                fps = cam.fps or native
                if cam.offset_s:
                    cap.set(cv2.CAP_PROP_POS_FRAMES, int(cam.offset_s * native))
                self.send_response(200)
                self.send_header("Content-Type", f"multipart/x-mixed-replace; boundary={BOUNDARY}")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                interval, due = 1.0 / fps, time.monotonic()
                try:
                    while cam._alive.is_set():
                        ok, frame = cap.read()
                        if not ok:
                            cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                            ok, frame = cap.read()
                            if not ok:
                                break
                        ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, cam.quality])
                        if not ok:
                            continue
                        data = buf.tobytes()
                        self.wfile.write(f"--{BOUNDARY}\r\nContent-Type: image/jpeg\r\nContent-Length: {len(data)}\r\n\r\n".encode())
                        self.wfile.write(data); self.wfile.write(b"\r\n"); self.wfile.flush()
                        due += interval
                        time.sleep(max(0.0, due - time.monotonic()))
                except (BrokenPipeError, ConnectionResetError, OSError):
                    pass
                finally:
                    cap.release()
                    self.close_connection = True

        ThreadingHTTPServer.daemon_threads = True
        ThreadingHTTPServer.allow_reuse_address = True
        self._alive.set()
        self._server = ThreadingHTTPServer((self.host, self.port), Handler)
        self._thread = threading.Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        """Drop every client connection and free the port: to the platform the camera has gone offline."""
        self._alive.clear()
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join(3)
            self._thread = None


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--video", required=True)
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--fps", type=float, default=None, help="default: the video's own frame rate")
    ap.add_argument("--offset", type=float, default=0.0, help="start this many seconds into the video")
    ap.add_argument("--user"); ap.add_argument("--password")
    ap.add_argument("--host", default="127.0.0.1")
    a = ap.parse_args()
    cam = SimulatedCamera(a.video, a.port, fps=a.fps, offset_s=a.offset, user=a.user, password=a.password, host=a.host).start()
    print(f"simulated camera on {cam.url}", flush=True)
    stop = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    stop.wait()
    cam.stop()


if __name__ == "__main__":
    main()
