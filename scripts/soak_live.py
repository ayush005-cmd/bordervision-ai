"""M11 soak / stress / recovery run against a RUNNING backend (127.0.0.1:8000), driven through the public API only.

    python scripts/soak_live.py <video> <results.json> [--minutes 10] [--cameras 3] [--viewers 2]

What it does: starts N independent simulated cameras (scripts/camera_simulator.py), registers and starts them, then for the
whole run: polls /frame like browser tabs do (--viewers x all cameras at ~4 Hz), periodically kills and restores camera
sources, stops/starts a camera through the API, sends malformed requests, and samples the server process (RSS, threads, file
descriptors, CPU), per-camera FPS/latency/drops and the SQLite file sizes. At the end it checks database integrity and
alert consistency and reports trends (first third vs last third). Nothing is simulated except the camera sources.
"""
import argparse, json, os, random, signal, sqlite3, statistics as st, subprocess, sys, threading, time
import httpx, psutil

ap = argparse.ArgumentParser()
ap.add_argument("video"); ap.add_argument("out")
ap.add_argument("--minutes", type=float, default=10); ap.add_argument("--cameras", type=int, default=3); ap.add_argument("--viewers", type=int, default=2)
ap.add_argument("--db", default=None, help="path of the server's SQLite file for integrity checks")
ap.add_argument("--chaos-every", type=float, default=75.0)
args = ap.parse_args()
B = "http://127.0.0.1:8000/api"; SIM = os.path.join(os.path.dirname(os.path.abspath(__file__)), "camera_simulator.py")
from _auth import client as _client
c = _client(60)
server = psutil.Process(next(cn.pid for cn in psutil.net_connections(kind="tcp") if cn.laddr.port == 8000 and cn.status == "LISTEN"))
sims, ids, stop = {}, {}, threading.Event()
stats = {"viewer_requests": 0, "viewer_5xx": 0, "viewer_errors": 0, "bad_requests": 0, "bad_request_5xx": 0, "chaos_events": [], "api_5xx": []}
lock = threading.Lock()

def start_sim(i):
    port = 8811 + i
    sims[i] = subprocess.Popen([sys.executable, SIM, "--video", args.video, "--port", str(port), "--offset", str(i * 9), "--user", "cam", "--password", "s3cret"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(100):
        try:
            if httpx.get(f"http://127.0.0.1:{port}/health", timeout=1).status_code == 200: return
        except Exception: time.sleep(0.1)
    raise SystemExit("sim did not start")
def kill_sim(i):
    sims[i].send_signal(signal.SIGTERM)
    try: sims[i].wait(10)
    except Exception: sims[i].kill()

for i in range(args.cameras):
    start_sim(i)
    name = f"S{i+1:02d}"
    r = c.post(f"{B}/cameras", json={"name": name, "source_type": "http", "source": f"http://cam:s3cret@127.0.0.1:{8811+i}/stream.mjpg", "location": f"Soak {i+1}", "settings": {"imgsz": 320}})
    if r.status_code == 409:
        ids[i] = next(x["id"] for x in c.get(f"{B}/cameras").json() if x["name"] == name)
    else:
        assert r.status_code == 201, r.text; ids[i] = r.json()["id"]
        assert c.post(f"{B}/cameras/{ids[i]}/probe").json()["ok"]
        c.post(f"{B}/cameras/{ids[i]}/zones", json={"name": "road", "points": [[150, 200], [450, 200], [450, 320], [150, 320]]})
        c.post(f"{B}/cameras/{ids[i]}/lines", json={"name": "gate", "points": [[384, 100], [384, 520]]})
for i in ids: c.post(f"{B}/cameras/{ids[i]}/start")

def viewer(k):
    cl = _client(10)
    while not stop.is_set():
        for cid in ids.values():
            try:
                r = cl.get(f"{B}/cameras/{cid}/frame"); 
                with lock:
                    stats["viewer_requests"] += 1
                    if r.status_code >= 500: stats["viewer_5xx"] += 1
            except Exception:
                with lock: stats["viewer_errors"] += 1
        stop.wait(0.25)
BAD = [("GET", "/cameras/99999999999999999999"), ("GET", "/cameras/-1/frame"), ("GET", "/alerts?limit=999999999"), ("GET", "/alerts?camera_id=abc"), ("POST", "/cameras", {"name": "x" * 5000}),
       ("POST", "/cameras", "not json"), ("GET", "/analytics?bucket_s=0"), ("GET", "/videos/abc"), ("GET", "/alerts/1e9"), ("PUT", "/cameras/1", {"settings": {"imgsz": "9" * 50}}),
       ("POST", "/camera-links", {"camera_a_id": 1, "camera_b_id": 1}), ("GET", "/live/related?minutes=-5"), ("DELETE", "/cameras/424242")]
def abuser():
    while not stop.is_set():
        m, p, *body = random.choice(BAD)
        try:
            kw = {}
            if body: kw = {"json": body[0]} if not isinstance(body[0], str) else {"content": body[0], "headers": {"Content-Type": "application/json"}}
            r = c.request(m, B + p, **kw)
            with lock:
                stats["bad_requests"] += 1
                if r.status_code >= 500: stats["bad_request_5xx"] += 1; stats["api_5xx"].append([m, p, r.status_code])
        except Exception as e:
            with lock: stats["api_5xx"].append([m, p, repr(e)[:80]])
        stop.wait(2.0)
def chaos():
    n = 0
    while not stop.wait(args.chaos_every):
        n += 1; i = random.randrange(args.cameras); t0 = time.time()
        if n % 3 == 0:
            c.post(f"{B}/cameras/{ids[i]}/stop"); time.sleep(3); r = c.post(f"{B}/cameras/{ids[i]}/start")
            stats["chaos_events"].append({"t": round(t0), "camera": i, "kind": "api stop/start", "status": r.status_code})
        else:
            down = random.uniform(8, 25); kill_sim(i); time.sleep(down); start_sim(i)
            stats["chaos_events"].append({"t": round(t0), "camera": i, "kind": "source killed", "down_s": round(down, 1)})
threads = [threading.Thread(target=viewer, args=(k,), daemon=True) for k in range(args.viewers)] + [threading.Thread(target=abuser, daemon=True), threading.Thread(target=chaos, daemon=True)]
for t in threads: t.start()

def data_bytes(root):
    return sum(os.path.getsize(os.path.join(d, f)) for d, _, fs in os.walk(root) for f in fs) if root and os.path.isdir(root) else None
samples, t_end, t0 = [], time.time() + args.minutes * 60, time.time()
server.cpu_percent(None); time.sleep(5)
while time.time() < t_end:
    time.sleep(10)
    try:
        ls = c.get(f"{B}/live/status").json(); cams = {i: c.get(f"{B}/cameras/{ids[i]}").json() for i in ids}
        row = {"t": round(time.time() - t0), "rss_mb": round(server.memory_info().rss / 2**20, 1), "threads": server.num_threads(), "fds": server.num_fds(), "cpu": server.cpu_percent(None),
               "cams": {i: {"status": cams[i]["status"], **{k: (cams[i].get("runtime") or {}).get(k) for k in ("processing_fps", "latency_ms", "drop_ratio", "processed_frames", "alerts", "total_reconnects")}} for i in cams},
               "dir_bytes": data_bytes(args.db and os.path.dirname(args.db)), "pressure": ls["pressure"]["level"]}
        samples.append(row)
        if args.db and os.path.exists(args.db): row["db_bytes"] = os.path.getsize(args.db); row["wal_bytes"] = os.path.getsize(args.db + "-wal") if os.path.exists(args.db + "-wal") else 0
    except Exception as e:
        stats["api_5xx"].append(["sampler", repr(e)[:100]])
stop.set(); time.sleep(1)
for i in ids: c.post(f"{B}/cameras/{ids[i]}/stop")
time.sleep(3)

def slope(xs, ys):
    n = len(xs); mx, my = sum(xs) / n, sum(ys) / n; d = sum((x - mx) ** 2 for x in xs)
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / d if d else 0.0
third = max(1, len(samples) // 3); warm = samples[third // 2:]            # skip the model warm-up
res = {"minutes": args.minutes, "cameras": args.cameras, "viewers": args.viewers, "samples": len(samples), "stats": stats}
for k in ("rss_mb", "threads", "fds"):
    ys = [s[k] for s in warm]; xs = [s["t"] / 60 for s in warm]
    res[k] = {"min": min(ys), "max": max(ys), "first_third_mean": round(st.mean(s[k] for s in samples[:third]), 1), "last_third_mean": round(st.mean(s[k] for s in samples[-third:]), 1), "slope_per_min": round(slope(xs, ys), 3)}
fps = [v["processing_fps"] for s in samples for v in s["cams"].values() if v["status"] == "online" and v["processing_fps"]]
res["fps_when_online"] = {"mean": round(st.mean(fps), 2), "min": min(fps)} if fps else None
res["cpu_mean"] = round(st.mean(s["cpu"] for s in samples), 1)
res["status_samples"] = {k: sum(1 for s in samples for v in s["cams"].values() if v["status"] == k) for k in ("online", "offline", "connecting", "error")}
res["final_status"] = {i: samples[-1]["cams"][i]["status"] for i in samples[-1]["cams"]}
if args.db and os.path.exists(args.db):
    con = sqlite3.connect(args.db)
    res["db"] = {"integrity_check": con.execute("PRAGMA integrity_check").fetchone()[0], "foreign_key_violations": len(con.execute("PRAGMA foreign_key_check").fetchall()),
                 "alerts": con.execute("SELECT COUNT(*) FROM alerts").fetchone()[0], "duplicate_event_keys": con.execute("SELECT COUNT(*) FROM (SELECT analysis_id, event_key FROM alerts GROUP BY 1,2 HAVING COUNT(*)>1)").fetchone()[0],
                 "live_sessions": con.execute("SELECT COUNT(*) FROM analyses WHERE camera_id IS NOT NULL").fetchone()[0],
                 "sessions_still_running": con.execute("SELECT COUNT(*) FROM analyses WHERE camera_id IS NOT NULL AND status IN ('running','queued','stopping')").fetchone()[0],
                 "db_bytes_end": os.path.getsize(args.db), "dir_bytes_start": samples[0].get("dir_bytes"), "dir_bytes_end": samples[-1].get("dir_bytes")}
    con.close()
res["samples_detail"] = samples
json.dump(res, open(args.out, "w"), indent=1)
for p in sims.values():
    try: p.terminate()
    except Exception: pass
print(json.dumps({k: v for k, v in res.items() if k != "samples_detail"}, indent=1, default=str))
