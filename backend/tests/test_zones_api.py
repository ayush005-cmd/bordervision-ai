"""Zone CRUD + validation through the real API (in-memory DB)."""
from __future__ import annotations

import cv2
import numpy as np
import pytest

from app.core.config import get_settings
from tests.test_analysis_api import upload

SQ = [[10, 10], [40, 10], [40, 40], [10, 40]]     # inside the 64x48 test video


@pytest.fixture()
def video(analysis_client, video_file):
    client, _ = analysis_client
    return client, upload(client, video_file)


def make(client, vid, name="gate", points=None, **extra):
    return client.post(f"/api/videos/{vid['id']}/zones", json={"name": name, "points": SQ if points is None else points, **extra})


def test_create_list_get_zone(video):
    client, vid = video
    r = make(client, vid)
    assert r.status_code == 201
    z = r.json()
    assert z["name"] == "gate" and z["points"] == [[10.0, 10.0], [40.0, 10.0], [40.0, 40.0], [10.0, 40.0]]
    assert z["enabled"] is True and z["video_id"] == vid["id"]
    strip = lambda d: {k: v for k, v in d.items() if not k.endswith("_at")}   # SQLite round-trips tz differently
    assert [strip(x) for x in client.get(f"/api/videos/{vid['id']}/zones").json()] == [strip(z)]
    assert strip(client.get(f"/api/zones/{z['id']}").json()) == strip(z)


def test_name_is_trimmed_and_whitespace_collapsed(video):
    client, vid = video
    assert make(client, vid, name="  north   fence ").json()["name"] == "north fence"


@pytest.mark.parametrize("name", ["", "   ", "x" * 101])
def test_bad_names_rejected(video, name):
    client, vid = video
    assert make(client, vid, name=name).status_code == 422


@pytest.mark.parametrize("points,msg", [
    ([[0, 0], [10, 10]], "at least 3"),
    ([], "at least 3"),
    ([[0, 0], [10, 10], [65, 5]], "outside"),               # x beyond width 64
    ([[0, 0], [10, 10], [5, 49]], "outside"),               # y beyond height 48
    ([[0, 0], [10, 10], [-1, 5]], "outside"),
    ([[0, 0], [10, 10], [20, 20]], "degenerate"),
    ([[1, 1], [1, 1], [20, 20]], "repeat"),
    ([[0, 0], [40, 40], [40, 0], [0, 40]], "crosses itself"),
    ([[0, 0], [10, 10], ["a", 5]], "numbers"),
    ([[0, 0], [10, 10], [1, 2, 3]], "pair"),
])
def test_invalid_polygons_rejected_with_clear_message(video, points, msg):
    client, vid = video
    r = make(client, vid, points=points)
    assert r.status_code == 422 and msg in r.json()["detail"]
    assert client.get(f"/api/videos/{vid['id']}/zones").json() == []     # nothing was stored


def test_malformed_body_rejected(video):
    client, vid = video
    assert client.post(f"/api/videos/{vid['id']}/zones", json={"name": "x"}).status_code == 422
    assert client.post(f"/api/videos/{vid['id']}/zones", json={"name": "x", "points": "abc"}).status_code == 422


def test_unknown_video_and_zone_404(analysis_client):
    client, _ = analysis_client
    assert client.get("/api/videos/99/zones").status_code == 404
    assert client.post("/api/videos/99/zones", json={"name": "x", "points": SQ}).status_code == 404
    assert client.get("/api/zones/99").status_code == 404
    assert client.put("/api/zones/99", json={"name": "x"}).status_code == 404
    assert client.delete("/api/zones/99").status_code == 404


def test_update_is_partial_and_revalidated(video):
    client, vid = video
    z = make(client, vid).json()
    r = client.put(f"/api/zones/{z['id']}", json={"name": "renamed"})
    assert r.status_code == 200 and r.json()["name"] == "renamed" and r.json()["points"] == z["points"]
    r = client.put(f"/api/zones/{z['id']}", json={"enabled": False})
    assert r.json()["enabled"] is False and r.json()["name"] == "renamed"
    tri = [[5, 5], [50, 5], [30, 40]]
    assert client.put(f"/api/zones/{z['id']}", json={"points": tri}).json()["points"][2] == [30.0, 40.0]
    # invalid edits are refused and leave the zone untouched
    for bad in ({"points": [[0, 0], [1, 1]]}, {"points": [[0, 0], [10, 10], [99, 5]]}, {"name": " "},
                {"enabled": None}):
        assert client.put(f"/api/zones/{z['id']}", json=bad).status_code == 422
    kept = client.get(f"/api/zones/{z['id']}").json()
    assert kept["points"] == [[float(a), float(b)] for a, b in tri] and kept["name"] == "renamed"


def test_delete_zone(video):
    client, vid = video
    z = make(client, vid).json()
    assert client.delete(f"/api/zones/{z['id']}").status_code == 204
    assert client.get(f"/api/videos/{vid['id']}/zones").json() == []
    assert client.delete(f"/api/zones/{z['id']}").status_code == 404


def test_zone_limit_per_video(video):
    client, vid = video
    from app.core.config import Settings
    small = Settings(_env_file=None, max_zones_per_video=2)
    client.app.dependency_overrides[get_settings] = lambda: small
    assert make(client, vid, "a").status_code == 201 and make(client, vid, "b").status_code == 201
    r = make(client, vid, "c")
    assert r.status_code == 409 and "at most 2" in r.json()["detail"]


def test_zones_are_per_video_and_deleted_with_their_video(video, video_file, db_session):
    client, vid = video
    other = upload(client, video_file)
    make(client, vid)
    assert client.get(f"/api/videos/{other['id']}/zones").json() == []
    assert client.delete(f"/api/videos/{vid['id']}").status_code == 204
    from app.models.zone import Zone
    db_session.expire_all()
    assert db_session.query(Zone).count() == 0


def test_frame_endpoint_returns_decodable_jpeg_of_video_size(video):
    client, vid = video
    r = client.get(f"/api/videos/{vid['id']}/frame")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    img = cv2.imdecode(np.frombuffer(r.content, np.uint8), cv2.IMREAD_COLOR)
    assert img.shape[:2] == (vid["height"], vid["width"])
    assert client.get(f"/api/videos/{vid['id']}/frame?index=5").status_code == 200
    assert client.get(f"/api/videos/{vid['id']}/frame?index=9999").status_code == 200   # clamps to the last frame
    assert client.get(f"/api/videos/{vid['id']}/frame?index=-1").status_code == 422
    assert client.get("/api/videos/99/frame").status_code == 404
