"""M10 live validation against a running backend (real YOLO11n + ByteTrack), driven only through the public API.
Usage: python scripts/validate_live.py <video> <results.json>   (server on 127.0.0.1:8000 started with MAX_LIVE_CAMERAS=6)
Cameras are independent simulator processes (scripts/camera_simulator.py) serving the SAME recorded footage at different offsets."""
import json, os, signal, statistics as st, subprocess, sys, time
import httpx, psutil

B = "http://127.0.0.1:8000/api"; VIDEO = sys.argv[1]; OUT = sys.argv[2]; SIM = "/home/claude/ai-video-analytics/scripts/camera_simulator.py"; PY = sys.executable
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _auth import client as _client
c = _client(60)
server = psutil.Process(next(cn.pid for cn in psutil.net_connections(kind="tcp") if cn.laddr.port == 8000 and cn.status == "LISTEN"))   # the real server process
res = {"host": {"cpus": os.cpu_count(), "ram_mb": round(psutil.virtual_memory().total / 2**20)}, "footage": "single recorded video served by independent simulator processes at different start offsets"}
sims = {}
def start_sim(i):
    port = 8811 + i
    sims[i] = subprocess.Popen([PY, SIM, "--video", VIDEO, "--port", str(port), "--offset", str(i * 9), "--user", "cam", "--password", "s3cret"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    for _ in range(100):
        try:
            if httpx.get(f"http://127.0.0.1:{port}/health", timeout=1).status_code == 200: return
        except Exception: time.sleep(0.1)
    raise SystemExit("sim did not start")
def kill_sim(i):
    sims[i].send_signal(signal.SIGTERM); sims[i].wait(10)
def cam(i): return c.get(f"{B}/cameras/{ids[i]}").json()
def rt(i): return cam(i).get("runtime")

ids = {}
for i in range(6):
    start_sim(i)
    r = c.post(f"{B}/cameras", json={"name": f"V{i+1:02d}", "source_type": "http", "source": f"http://cam:s3cret@127.0.0.1:{8811+i}/stream.mjpg", "location": f"Position {i+1}", "building": "Test yard", "gate": f"G{i+1}", "settings": {"imgsz": 320}})
    assert r.status_code == 201, r.text
    assert "s3cret" not in r.text
    ids[i] = r.json()["id"]
    p = c.post(f"{B}/cameras/{ids[i]}/probe").json(); assert p["ok"], p
    assert c.post(f"{B}/cameras/{ids[i]}/zones", json={"name": "road", "points": [[150, 200], [450, 200], [450, 320], [150, 320]]}).status_code == 201
    assert c.post(f"{B}/cameras/{ids[i]}/lines", json={"name": "gate line", "points": [[384, 100], [384, 520]]}).status_code == 201
for a, b in ((0, 1), (1, 2)):
    c.post(f"{B}/camera-links", json={"camera_a_id": ids[a], "camera_b_id": ids[b], "max_gap_s": 30})
server.cpu_percent(None)

def sample(idx, seconds, every=3):
    rows = []
    t_end = time.time() + seconds
    while time.time() < t_end:
        time.sleep(every)
        row = {"t": round(time.time(), 1), "server_cpu_pct": server.cpu_percent(None), "rss_mb": round(server.memory_info().rss / 2**20, 1), "load1": os.getloadavg()[0], "threads": server.num_threads(), "fds": server.num_fds(), "cams": {}}
        for i in idx:
            r = rt(i)
            if r: row["cams"][i] = {k: r[k] for k in ("status", "processing_fps", "capture_fps", "latency_ms", "inference_ms", "drop_ratio", "processed_frames", "dropped_frames", "active_tracks", "alerts", "total_reconnects")}
        rows.append(row)
    return rows
def summarise(rows, idx):
    out = {"samples": len(rows), "per_camera": {}}
    for i in idx:
        v = [r["cams"][i] for r in rows if i in r["cams"] and r["cams"][i]["processing_fps"] is not None]
        if not v: continue
        out["per_camera"][f"V{i+1:02d}"] = {"fps_mean": round(st.mean(x["processing_fps"] for x in v), 2), "fps_min": min(x["processing_fps"] for x in v), "latency_ms_mean": round(st.mean(x["latency_ms"] for x in v), 0), "latency_ms_max": max(x["latency_ms"] for x in v),
                                              "drop_ratio_last": v[-1]["drop_ratio"], "inference_ms_mean": round(st.mean(x["inference_ms"] for x in v), 1)}
    out["aggregate_fps_mean"] = round(st.mean(sum(r["cams"][i]["processing_fps"] or 0 for i in idx if i in r["cams"]) for r in rows), 2)
    out["server_cpu_pct_mean"] = round(st.mean(r["server_cpu_pct"] for r in rows), 1); out["server_cpu_pct_max"] = max(r["server_cpu_pct"] for r in rows)
    out["rss_mb_max"] = max(r["rss_mb"] for r in rows); out["load1_max"] = round(max(r["load1"] for r in rows), 2)
    return out

# ---------------- A. single camera: processing, then disconnect and reconnect
assert c.post(f"{B}/cameras/{ids[0]}/start").status_code == 200
time.sleep(8)
rowsA = sample([0], 30)
A = {"steady": summarise(rowsA, [0])}
r0 = rt(0); A["steady"]["events"] = r0["events"]; A["steady"]["alerts"] = r0["alerts"]
t_kill = time.time(); kill_sim(0)
seen, t_off = [], None
while time.time() - t_kill < 20:
    s = rt(0)["status"]
    if not seen or seen[-1] != s: seen.append(s)
    if s in ("offline", "connecting") and t_off is None: t_off = round(time.time() - t_kill, 1)
    time.sleep(0.25)
A["disconnect"] = {"statuses_seen": seen, "seconds_until_reported_not_online": t_off, "other_work": "app stayed responsive: GET succeeded", "health": c.get(f"{B}/health").status_code}
processed_before = rt(0)["processed_frames"]
start_sim(0); t_back = time.time(); online_after = None
while time.time() - t_back < 40:
    r = rt(0)
    if r["status"] == "online" and r["processed_frames"] > processed_before: online_after = round(time.time() - t_back, 1); break
    time.sleep(0.25)
A["reconnect"] = {"seconds_from_camera_returning_to_processing_again": online_after, "total_reconnects": rt(0)["total_reconnects"], "alerts_total": rt(0)["alerts"]}
time.sleep(6)
A["after_reconnect_fps"] = rt(0)["processing_fps"]
alerts = c.get(f"{B}/alerts", params={"camera_id": ids[0], "limit": 200}).json()
A["alerts_api"] = {"total": alerts["total"], "types": sorted({a["alert_type"] for a in alerts["items"]}), "cameras": sorted({a["camera_name"] for a in alerts["items"]}),
                   "locations": sorted({a["camera_location"] for a in alerts["items"]}), "classes": sorted({a["class_name"] for a in alerts["items"]}),
                   "duplicate_event_keys": len(alerts["items"]) - len({a["event_key"] for a in alerts["items"]}) if "event_key" in alerts["items"][0] else None}
snap = c.get(f"{B}/alerts/{alerts['items'][0]['id']}/snapshot"); A["alerts_api"]["evidence_snapshot_status"] = snap.status_code; A["alerts_api"]["evidence_snapshot_bytes"] = len(snap.content)
c.post(f"{B}/cameras/{ids[0]}/stop")
res["A_single_camera"] = A; json.dump(res, open(OUT, "w"), indent=1); print("A done", json.dumps(A)[:1500], flush=True)

# ---------------- B. scale: N simultaneous cameras
B_res = {}
for n in (1, 2, 3, 4, 6):
    idx = list(range(n))
    for i in idx: assert c.post(f"{B}/cameras/{ids[i]}/start").status_code == 200, i
    time.sleep(12)
    rows = sample(idx, 36)
    B_res[str(n)] = summarise(rows, idx)
    B_res[str(n)]["pressure"] = c.get(f"{B}/live/status").json()["pressure"]["level"]
    for i in idx: c.post(f"{B}/cameras/{ids[i]}/stop")
    time.sleep(3)
    print("B", n, json.dumps({k: v for k, v in B_res[str(n)].items() if k != "per_camera"}), flush=True)
    res["B_scale"] = B_res; json.dump(res, open(OUT, "w"), indent=1)

# ---------------- C. failure isolation with three cameras
idx = [0, 1, 2]
th0 = server.num_threads(); fd0 = server.num_fds()
for i in idx: c.post(f"{B}/cameras/{ids[i]}/start")
time.sleep(12)
before = summarise(sample(idx, 15), idx)
th_running, fd_running = server.num_threads(), server.num_fds()
kill_sim(1)
time.sleep(4)
during = summarise(sample([0, 2], 20), [0, 2])
s1 = rt(1)
iso = {"before": before, "while_V02_down": during, "V02_status": s1["status"], "V02_reconnect_attempts": s1["reconnect_attempts"], "V01_status": rt(0)["status"], "V03_status": rt(2)["status"], "V01_errors": rt(0)["processing_errors"], "V03_errors": rt(2)["processing_errors"]}
start_sim(1); t0 = time.time(); back = None
while time.time() - t0 < 45:
    r = rt(1)
    if r and r["status"] == "online": back = round(time.time() - t0, 1); break
    time.sleep(0.5)
iso["V02_back_online_after_s"] = back
for i in idx: c.post(f"{B}/cameras/{ids[i]}/stop")
time.sleep(4)
iso["resources"] = {"threads_idle_before": th0, "threads_with_3_running": th_running, "threads_after_stop": server.num_threads(), "fds_idle_before": fd0, "fds_with_3_running": fd_running, "fds_after_stop": server.num_fds(), "rss_mb_after_stop": round(server.memory_info().rss / 2**20, 1)}
res["C_isolation"] = iso
rel = c.get(f"{B}/live/related", params={"minutes": 120}).json()
res["D_related_activity"] = {"pairs": rel["total"], "example": rel["pairs"][0] if rel["pairs"] else None}
res["live_status_end"] = c.get(f"{B}/live/status").json()
json.dump(res, open(OUT, "w"), indent=1)
for p in sims.values():
    try: p.terminate()
    except Exception: pass
print("DONE")
