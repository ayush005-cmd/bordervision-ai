"""Read-only endpoints added for the dashboard / events / analytics / settings views (Milestone 7)."""
from __future__ import annotations

from tests.test_analysis_api import upload


def test_system_settings_reports_active_config_without_secrets(analysis_client):
    client, _ = analysis_client
    body = client.get("/api/system/settings").json()
    assert set(body) == {"app", "analysis", "tracking", "zones", "lines", "alerts", "system"}
    assert body["tracking"]["tracker"] == "ByteTrack" and body["tracking"]["track_buffer"] > 0
    assert body["zones"]["enter_frames"] >= 1 and body["lines"]["margin_px"] >= 0
    assert body["analysis"]["allowed_classes"] and body["analysis"]["inference_size"] >= 32
    text = str(body).lower()
    assert "sqlite:" not in text and "/" not in body["analysis"]["model"]        # no DB URL, no filesystem path
    assert body["system"]["database"] == "sqlite"
    assert body["alerts"]["min_severity"] == "normal" and {r["id"] for r in body["alerts"]["rules"]} >= {"restricted_zone_entry"}


def test_list_all_analyses_is_newest_first_across_videos(analysis_client, video_file):
    client, _ = analysis_client
    assert client.get("/api/analyses").json() == []
    a, b = upload(client, video_file), upload(client, video_file)
    ids = []
    for vid in (a, b):
        r = client.post(f"/api/videos/{vid['id']}/analyses", json={})
        assert r.status_code == 201
        ids.append(r.json()["id"])
        import time
        for _ in range(100):
            if client.get(f"/api/analyses/{ids[-1]}").json()["status"] not in ("queued", "running", "stopping"):
                break
            time.sleep(0.05)
    rows = client.get("/api/analyses").json()
    assert [r["id"] for r in rows] == sorted(ids, reverse=True)
    assert {r["video_id"] for r in rows} == {a["id"], b["id"]}
    assert len(client.get("/api/analyses?limit=1").json()) == 1
    assert client.get("/api/analyses?limit=0").status_code == 422
