"""Frame-endpoint load benchmark (M11): many viewers polling /api/cameras/{id}/frame while cameras process.

    python scripts/bench_frames.py <video> <results.json> [--cameras 3] [--viewers 8] [--seconds 25]

Reports requests/s, latency percentiles, 304 count, server CPU and each camera's processing FPS, so the same run can be repeated
before and after a change. Needs a running backend on 127.0.0.1:8000 (cameras are created/started through the API)."""
import argparse, json, os, signal, statistics as st, subprocess, sys, threading, time
import httpx, psutil

ap = argparse.ArgumentParser(); ap.add_argument("video"); ap.add_argument("out")
ap.add_argument("--interval", type=float, default=0.0, help="seconds each viewer waits between polling rounds (0 = tight loop stress)")
ap.add_argument("--cameras", type=int, default=3); ap.add_argument("--viewers", type=int, default=8); ap.add_argument("--seconds", type=float, default=25)
args = ap.parse_args()
B = "http://127.0.0.1:8000/api"; SIM = os.path.join(os.path.dirname(os.path.abspath(__file__)), "camera_simulator.py")
from _auth import client as _client
c = _client(60)
server = psutil.Process(next(cn.pid for cn in psutil.net_connections(kind="tcp") if cn.laddr.port == 8000 and cn.status == "LISTEN"))
sims, ids = [], []
for i in range(args.cameras):
    port = 8821 + i
    sims.append(subprocess.Popen([sys.executable, SIM, "--video", args.video, "--port", str(port), "--offset", str(i * 9)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
    for _ in range(100):
        try:
            if httpx.get(f"http://127.0.0.1:{port}/health", timeout=1).status_code == 200: break
        except Exception: time.sleep(0.1)
    r = c.post(f"{B}/cameras", json={"name": f"B{i+1:02d}", "source_type": "http", "source": f"http://127.0.0.1:{port}/stream.mjpg", "settings": {"imgsz": 320}})
    assert r.status_code == 201, r.text; ids.append(r.json()["id"]); c.post(f"{B}/cameras/{ids[-1]}/start")
time.sleep(15)
lat, codes, lock, stop = [], {}, threading.Lock(), threading.Event()
def viewer():
    cl = _client(15); etags = {}
    while not stop.is_set():
        if args.interval: stop.wait(args.interval)
        for cid in ids:
            h = {"If-None-Match": etags[cid]} if cid in etags else {}
            t = time.perf_counter()
            try: r = cl.get(f"{B}/cameras/{cid}/frame", headers=h)
            except Exception: continue
            ms = (time.perf_counter() - t) * 1000
            if "etag" in r.headers: etags[cid] = r.headers["etag"]
            with lock: lat.append(ms); codes[r.status_code] = codes.get(r.status_code, 0) + 1
def fps(): return [c.get(f"{B}/cameras/{cid}").json()["runtime"]["processing_fps"] for cid in ids]
before = fps(); server.cpu_percent(None); time.sleep(10); cpu_idle = server.cpu_percent(None); server.cpu_percent(None)
ts = [threading.Thread(target=viewer, daemon=True) for _ in range(args.viewers)]; t0 = time.time()
for t in ts: t.start()
time.sleep(args.seconds); stop.set(); el = time.time() - t0
cpu = server.cpu_percent(None); after = fps()
for t in ts: t.join(2)
lat.sort(); pct = lambda p: round(lat[min(len(lat) - 1, int(len(lat) * p))], 1)
res = {"interval_s": args.interval, "cameras": args.cameras, "viewers": args.viewers, "seconds": round(el, 1), "requests": len(lat), "req_per_s": round(len(lat) / el, 1), "status_codes": codes,
       "latency_ms": {"p50": pct(.5), "p95": pct(.95), "p99": pct(.99), "max": round(lat[-1], 1)}, "server_cpu_pct": cpu, "server_cpu_pct_cameras_only": cpu_idle, "camera_fps_before_load": before, "camera_fps_during_load": after}
for cid in ids: c.post(f"{B}/cameras/{cid}/stop"); c.delete(f"{B}/cameras/{cid}")
for p in sims: p.send_signal(signal.SIGTERM)
json.dump(res, open(args.out, "w"), indent=1); print(json.dumps(res, indent=1))
