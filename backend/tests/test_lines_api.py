"""Line CRUD + validation through the real API (in-memory DB)."""
from __future__ import annotations

import pytest

from app.core.config import get_settings
from tests.test_analysis_api import upload

LINE = [[10, 24], [54, 24]]        # inside the 64x48 test video


@pytest.fixture()
def video(analysis_client, video_file):
    client, _ = analysis_client
    return client, upload(client, video_file)


def make(client, vid, name="gate", points=None, **extra):
    return client.post(f"/api/videos/{vid['id']}/lines",
                       json={"name": name, "points": LINE if points is None else points, **extra})


def test_create_list_get_line(video):
    client, vid = video
    r = make(client, vid)
    assert r.status_code == 201
    ln = r.json()
    assert ln["name"] == "gate" and ln["points"] == [[10.0, 24.0], [54.0, 24.0]]
    assert ln["enabled"] is True and ln["video_id"] == vid["id"]
    strip = lambda d: {k: v for k, v in d.items() if not k.endswith("_at")}   # SQLite round-trips tz differently
    assert [strip(x) for x in client.get(f"/api/videos/{vid['id']}/lines").json()] == [strip(ln)]
    assert strip(client.get(f"/api/lines/{ln['id']}").json()) == strip(ln)


def test_name_is_trimmed_and_whitespace_collapsed(video):
    client, vid = video
    assert make(client, vid, name="  north   gate ").json()["name"] == "north gate"


@pytest.mark.parametrize("name", ["", "   ", "x" * 101])
def test_bad_names_rejected(video, name):
    client, vid = video
    assert make(client, vid, name=name).status_code == 422


@pytest.mark.parametrize("points,msg", [
    ([], "exactly 2"),
    ([[1, 1]], "exactly 2"),
    ([[1, 1], [20, 20], [30, 30]], "exactly 2"),
    ([[1, 1], [65, 5]], "outside"),                  # x beyond width 64
    ([[1, 1], [5, 49]], "outside"),                  # y beyond height 48
    ([[-1, 1], [5, 5]], "outside"),
    ([[10, 10], [10, 10]], "identical"),
    ([[10, 10], [11, 11]], "degenerate"),
    ([[1, 1], ["a", 5]], "numbers"),
    ([[1, 1], [1, 2, 3]], "pair"),
    ([[1, 1], "x"], "pair"),
])
def test_invalid_lines_rejected_with_clear_message(video, points, msg):
    client, vid = video
    r = make(client, vid, points=points)
    assert r.status_code == 422 and msg in r.json()["detail"]
    assert client.get(f"/api/videos/{vid['id']}/lines").json() == []        # nothing was stored


def test_malformed_body_rejected(video):
    client, vid = video
    assert client.post(f"/api/videos/{vid['id']}/lines", json={"name": "x"}).status_code == 422
    assert client.post(f"/api/videos/{vid['id']}/lines", json={"name": "x", "points": "ab"}).status_code == 422


def test_unknown_video_and_line_404(analysis_client):
    client, _ = analysis_client
    assert client.get("/api/videos/99/lines").status_code == 404
    assert client.post("/api/videos/99/lines", json={"name": "x", "points": LINE}).status_code == 404
    assert client.get("/api/lines/99").status_code == 404
    assert client.put("/api/lines/99", json={"name": "x"}).status_code == 404
    assert client.delete("/api/lines/99").status_code == 404


def test_update_is_partial_and_revalidated(video):
    client, vid = video
    ln = make(client, vid).json()
    r = client.put(f"/api/lines/{ln['id']}", json={"name": "renamed"})
    assert r.status_code == 200 and r.json()["name"] == "renamed" and r.json()["points"] == ln["points"]
    r = client.put(f"/api/lines/{ln['id']}", json={"enabled": False})
    assert r.json()["enabled"] is False and r.json()["name"] == "renamed"
    moved = [[5, 5], [50, 40]]
    assert client.put(f"/api/lines/{ln['id']}", json={"points": moved}).json()["points"] == [[5.0, 5.0], [50.0, 40.0]]
    for bad in ({"points": [[0, 0]]}, {"points": [[0, 0], [99, 5]]}, {"points": [[3, 3], [3, 3]]},
                {"name": " "}, {"enabled": None}):
        assert client.put(f"/api/lines/{ln['id']}", json=bad).status_code == 422
    kept = client.get(f"/api/lines/{ln['id']}").json()
    assert kept["points"] == [[5.0, 5.0], [50.0, 40.0]] and kept["name"] == "renamed"


def test_delete_line(video):
    client, vid = video
    ln = make(client, vid).json()
    assert client.delete(f"/api/lines/{ln['id']}").status_code == 204
    assert client.get(f"/api/videos/{vid['id']}/lines").json() == []
    assert client.delete(f"/api/lines/{ln['id']}").status_code == 404


def test_line_limit_per_video(video):
    client, vid = video
    from app.core.config import Settings
    client.app.dependency_overrides[get_settings] = lambda: Settings(_env_file=None, max_lines_per_video=2)
    assert make(client, vid, "a").status_code == 201 and make(client, vid, "b").status_code == 201
    r = make(client, vid, "c")
    assert r.status_code == 409 and "at most 2" in r.json()["detail"]


def test_lines_are_per_video_and_deleted_with_their_video(video, video_file, db_session):
    client, vid = video
    other = upload(client, video_file)
    make(client, vid)
    assert client.get(f"/api/videos/{other['id']}/lines").json() == []
    assert client.delete(f"/api/videos/{vid['id']}").status_code == 204
    from app.models.line import Line
    db_session.expire_all()
    assert db_session.query(Line).count() == 0


def test_lines_and_zones_do_not_interfere(video):
    client, vid = video
    make(client, vid)
    client.post(f"/api/videos/{vid['id']}/zones", json={"name": "z", "points": [[1, 1], [30, 1], [30, 30]]})
    assert len(client.get(f"/api/videos/{vid['id']}/lines").json()) == 1
    assert len(client.get(f"/api/videos/{vid['id']}/zones").json()) == 1
