import threading
import time

from app.models.analysis import Analysis
from app.services.errors import ServiceError
from tests.fakes import ScriptedDetector


def upload(client, path):
    return client.post("/api/videos", files={"file": (path.name, path.read_bytes(), "video/mp4")}).json()


def wait_for_status(client, analysis_id, status, timeout=5.0):
    deadline = time.monotonic() + timeout
    body = None
    while time.monotonic() < deadline:
        body = client.get(f"/api/analyses/{analysis_id}").json()
        if body["status"] == status:
            return body
        time.sleep(0.01)
    return body


# ---------------------------------------------------------------- start / lifecycle
def test_start_list_and_get_analysis(analysis_client, video_file):
    client, manager = analysis_client
    video = upload(client, video_file)

    r = client.post(f"/api/videos/{video['id']}/analyses")
    assert r.status_code == 201
    body = r.json()
    assert body["video_id"] == video["id"]
    assert body["status"] in ("queued", "running")
    assert body["model_name"] == "fake-model.pt"

    manager.wait(body["id"], timeout=5)
    final = wait_for_status(client, body["id"], "completed")
    assert final["processed_frames"] == 20
    assert final["progress"] == 100.0
    assert final["fps"] is not None and final["fps"] > 0
    assert final["counts"] == {"person": 20}
    assert final["has_output"] and final["has_results"]

    listed = client.get(f"/api/videos/{video['id']}/analyses").json()
    assert [a["id"] for a in listed] == [body["id"]]


def test_start_with_custom_parameters(analysis_client, video_file):
    client, manager = analysis_client
    video = upload(client, video_file)
    r = client.post(f"/api/videos/{video['id']}/analyses", json={"confidence": 0.6, "iou": 0.4, "imgsz": 320, "frame_skip": 2})
    assert r.status_code == 201
    body = r.json()
    assert (body["confidence"], body["iou"], body["imgsz"], body["frame_skip"]) == (0.6, 0.4, 320, 2)
    manager.wait(body["id"], timeout=5)


def test_start_on_unknown_video_404s(analysis_client):
    client, _ = analysis_client
    assert client.post("/api/videos/999/analyses").status_code == 404


def test_invalid_parameters_are_rejected_with_422(analysis_client, video_file):
    client, _ = analysis_client
    video = upload(client, video_file)
    r = client.post(f"/api/videos/{video['id']}/analyses", json={"confidence": 1.5})
    assert r.status_code == 422
    r2 = client.post(f"/api/videos/{video['id']}/analyses", json={"frame_skip": 0})
    assert r2.status_code == 422


def test_get_unknown_analysis_404s(analysis_client):
    client, _ = analysis_client
    assert client.get("/api/analyses/999").status_code == 404


def test_cannot_start_a_second_concurrent_analysis(analysis_client, video_file):
    client, manager = analysis_client
    video = upload(client, video_file)
    gate = threading.Event()
    reached = threading.Event()
    manager._backend.detector = ScriptedDetector(gate=gate, gate_after=0, reached_gate=reached)

    first = client.post(f"/api/videos/{video['id']}/analyses").json()
    assert reached.wait(timeout=5)
    r = client.post(f"/api/videos/{video['id']}/analyses")
    assert r.status_code == 409

    gate.set()
    manager.wait(first["id"], timeout=5)


# ---------------------------------------------------------------- stop
def test_stop_endpoint(analysis_client, video_file):
    client, manager = analysis_client
    video = upload(client, video_file)
    gate = threading.Event()
    reached = threading.Event()
    manager._backend.detector = ScriptedDetector(gate=gate, gate_after=3, reached_gate=reached)

    started = client.post(f"/api/videos/{video['id']}/analyses").json()
    assert reached.wait(timeout=5)
    r = client.post(f"/api/analyses/{started['id']}/stop")
    assert r.status_code == 200
    assert r.json()["status"] in ("stopping", "stopped")

    gate.set()
    manager.wait(started["id"], timeout=5)
    final = wait_for_status(client, started["id"], "stopped")
    assert final["status"] == "stopped"
    assert 0 < final["processed_frames"] < 20


def test_stop_unknown_analysis_404s(analysis_client):
    client, _ = analysis_client
    assert client.post("/api/analyses/999/stop").status_code == 404


def test_stop_already_finished_analysis_409s(analysis_client, video_file):
    client, manager = analysis_client
    video = upload(client, video_file)
    started = client.post(f"/api/videos/{video['id']}/analyses").json()
    manager.wait(started["id"], timeout=5)
    assert client.post(f"/api/analyses/{started['id']}/stop").status_code == 409


# ---------------------------------------------------------------- failure surfaced through the API
def test_failed_analysis_is_reported_through_the_api(analysis_client, video_file):
    client, manager = analysis_client
    video = upload(client, video_file)
    manager._backend.detector = ScriptedDetector(fail_on_call=3)
    started = client.post(f"/api/videos/{video['id']}/analyses").json()
    manager.wait(started["id"], timeout=5)
    final = wait_for_status(client, started["id"], "failed")
    assert final["status"] == "failed"
    assert "scripted model failure" in final["error"]
    assert not final["has_output"]


def test_model_not_installed_gives_503(analysis_client, video_file):
    client, manager = analysis_client
    video = upload(client, video_file)
    manager._backend.preflight_error = ServiceError("Detection model not found.", 503)
    r = client.post(f"/api/videos/{video['id']}/analyses")
    assert r.status_code == 503
    assert "model not found" in r.json()["detail"].lower()


# ---------------------------------------------------------------- output / results playback
def test_output_video_is_downloadable_and_playable(analysis_client, video_file):
    client, manager = analysis_client
    video = upload(client, video_file)
    started = client.post(f"/api/videos/{video['id']}/analyses").json()
    manager.wait(started["id"], timeout=5)
    final = wait_for_status(client, started["id"], "completed")

    r = client.get(f"/api/analyses/{final['id']}/output")
    assert r.status_code == 200
    assert r.headers["content-type"] == "video/mp4"
    assert len(r.content) > 0

    ranged = client.get(f"/api/analyses/{final['id']}/output", headers={"Range": "bytes=0-99"})
    assert ranged.status_code == 206
    assert len(ranged.content) == 100


def test_results_file_has_one_json_line_per_processed_frame(analysis_client, video_file):
    client, manager = analysis_client
    video = upload(client, video_file)
    started = client.post(f"/api/videos/{video['id']}/analyses").json()
    manager.wait(started["id"], timeout=5)
    final = wait_for_status(client, started["id"], "completed")

    r = client.get(f"/api/analyses/{final['id']}/results")
    assert r.status_code == 200
    assert r.headers["content-type"] == "application/x-ndjson"
    lines = r.text.strip().splitlines()
    assert len(lines) == 20


def test_output_not_available_for_unfinished_or_failed_analysis(analysis_client, video_file):
    client, manager = analysis_client
    video = upload(client, video_file)
    manager._backend.detector = ScriptedDetector(fail_on_call=1)
    started = client.post(f"/api/videos/{video['id']}/analyses").json()
    manager.wait(started["id"], timeout=5)
    assert client.get(f"/api/analyses/{started['id']}/output").status_code == 404
    assert client.get(f"/api/analyses/{started['id']}/results").status_code == 404


def test_restart_marks_stale_running_rows_failed(db_session, analysis_client):
    """Simulates: analysis is 'running' in the DB from a previous process that
    crashed; the next startup must not leave it stuck forever."""
    client, manager = analysis_client
    stale = Analysis(video_id=1, status="running", model_name="x", device="cpu",
                     confidence=0.3, iou=0.5, imgsz=640, frame_skip=1)
    db_session.add(stale)
    db_session.commit()
    n = manager.mark_stale_as_failed()
    assert n == 1
    db_session.expire_all()
    assert db_session.get(Analysis, stale.id).status == "failed"
