"""Alerts & incidents (Milestone 8): rules, idempotent generation, lifecycle, incidents, filtering, evidence."""
from __future__ import annotations

import pytest
from sqlalchemy import func, select

from app.models.alert import Alert
from app.models.analysis import Analysis
from app.services import alert_service
from app.services.alert_rules import (LINE_CROSS, ZONE_ENTER, ZONE_EXIT, Severity, SourceEvent, evaluate,
                                       event_key, events_from_analysis, rules_overview)
from tests.test_analysis_api import upload
from tests.test_line_analysis import VLINE, setup_line
from tests.test_tracker import SequenceDetector
from tests.test_zone_analysis import run, setup_zone, walker


def ev(kind, **kw):
    base = dict(analysis_id=1, source="line" if kind == LINE_CROSS else "zone", kind=kind, source_id=3,
                source_name="Gate", track_id=7, class_name="person", frame_index=12, timestamp_s=1.2)
    return SourceEvent(**{**base, **kw})


# ------------------------------------------------------------------ rule engine (pure)
def test_rules_map_event_kinds_to_severity():
    assert evaluate(ev(ZONE_ENTER)).severity is Severity.WARNING
    assert evaluate(ev(ZONE_EXIT)).severity is Severity.NORMAL
    d = evaluate(ev(LINE_CROSS, direction="a_to_b"))
    assert d.severity is Severity.NORMAL and "A→B" in d.description and d.alert_type == "line_crossing"


def test_critical_is_supported_but_never_assigned_by_rules():
    assert Severity.CRITICAL.rank > Severity.WARNING.rank
    assert all(r["severity"] != "critical" for r in rules_overview())


def test_rule_engine_is_deterministic_and_respects_minimum_severity():
    e = ev(ZONE_ENTER)
    assert evaluate(e) == evaluate(e)
    assert evaluate(ev(ZONE_EXIT), Severity.WARNING) is None
    assert evaluate(e, Severity.WARNING).severity is Severity.WARNING
    assert evaluate(e, Severity.CRITICAL) is None


def test_event_key_is_stable_and_distinguishes_events():
    assert ev(ZONE_ENTER).key == ev(ZONE_ENTER).key == event_key(1, ZONE_ENTER, 3, 7, 12)
    keys = {ev(ZONE_ENTER).key, ev(ZONE_EXIT).key, ev(ZONE_ENTER, track_id=8).key, ev(ZONE_ENTER, frame_index=13).key,
            ev(LINE_CROSS, direction="a_to_b").key, ev(LINE_CROSS, direction="b_to_a").key}
    assert len(keys) == 6


def test_malformed_stored_events_are_skipped():
    class A:
        id = 1
        zone_events = [{"type": "enter", "zone_id": 1, "zone_name": "z", "track_id": 1, "class_name": "person",
                        "frame_index": 3, "timestamp_s": 0.3}, {"type": "enter"}, {"type": "exit", "track_id": "x"}]
        line_events = [{"nope": 1}]
    assert len(events_from_analysis(A)) == 1


# ------------------------------------------------------------------ generation through the real manager
@pytest.fixture()
def env(analysis_client, video_file):
    client, manager = analysis_client
    manager._backend.detector = SequenceDetector(walker())
    return client, manager, upload(client, video_file)


def alerts(client, **params):
    r = client.get("/api/alerts", params=params)
    assert r.status_code == 200, r.text
    return r.json()


def test_analysis_creates_alerts_from_its_events_before_it_reports_completed(env):
    client, manager, vid = env
    setup_zone(client, vid)
    setup_line(client, vid)
    final = run(client, manager, vid)
    body = alerts(client, analysis_id=final["id"], sort="video_time")
    assert final["zone_event_count"] == 2 and final["line_event_count"] == 1
    assert body["total"] == 3
    by_type = {a["alert_type"]: a for a in body["items"]}
    assert by_type["restricted_zone_entry"]["severity"] == "warning"
    assert by_type["zone_exit"]["severity"] == "normal" and by_type["line_crossing"]["severity"] == "normal"
    assert all(a["status"] == "new" and a["class_name"] == "person" and a["video_id"] == vid["id"] for a in body["items"])
    assert [a["timestamp_s"] for a in body["items"]] == sorted(a["timestamp_s"] for a in body["items"])


def test_no_events_means_no_alerts(env):
    client, manager, vid = env
    run(client, manager, vid)
    assert alerts(client)["total"] == 0
    s = client.get("/api/alerts/summary").json()
    assert s["total"] == 0 and s["active"] == 0 and s["open_incidents"] == 0


def test_reprocessing_an_analysis_never_duplicates_alerts(env, db_session):
    client, manager, vid = env
    setup_zone(client, vid)
    final = run(client, manager, vid)
    assert alerts(client)["total"] == 2
    for _ in range(3):
        assert client.post(f"/api/analyses/{final['id']}/alerts/sync").json() == {"analysis_id": final["id"], "created": 0}
    assert alerts(client)["total"] == 2
    analysis = db_session.get(Analysis, final["id"])
    assert alert_service.generate_for_analysis(db_session, analysis) == 0


def test_sync_backfills_deleted_alerts_and_keeps_existing_state(env, db_session):
    client, manager, vid = env
    setup_zone(client, vid)
    final = run(client, manager, vid)
    first = alerts(client, sort="video_time")["items"][0]
    client.post(f"/api/alerts/{first['id']}/acknowledge")
    db_session.query(Alert).filter(Alert.id != first["id"]).delete()
    db_session.commit()
    assert client.post(f"/api/analyses/{final['id']}/alerts/sync").json()["created"] == 1
    assert alerts(client)["total"] == 2
    assert client.get(f"/api/alerts/{first['id']}").json()["status"] == "acknowledged"


def test_database_enforces_one_alert_per_event(env, db_session):
    client, manager, vid = env
    setup_zone(client, vid)
    run(client, manager, vid)
    a = db_session.scalars(select(Alert)).first()
    from sqlalchemy.exc import IntegrityError
    dup = Alert(**{c.name: getattr(a, c.name) for c in Alert.__table__.columns if c.name != "id"})
    db_session.add(dup)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_sync_rejects_unfinished_or_unknown_analysis(env, db_session):
    client, manager, vid = env
    assert client.post("/api/analyses/999/alerts/sync").status_code == 404
    run(client, manager, vid)
    a = db_session.scalars(select(Analysis)).first()
    a.status = "running"
    db_session.commit()
    assert client.post(f"/api/analyses/{a.id}/alerts/sync").status_code == 409


def test_minimum_severity_setting_filters_generation(env, db_session, monkeypatch):
    client, manager, vid = env
    setup_zone(client, vid)
    setup_line(client, vid)
    manager._settings = manager._settings.model_copy(update={"alert_min_severity": "warning"})
    run(client, manager, vid)
    assert [a["alert_type"] for a in alerts(client)["items"]] == ["restricted_zone_entry"]


def test_alert_generation_failure_never_fails_the_analysis(env, monkeypatch):
    client, manager, vid = env
    setup_zone(client, vid)
    monkeypatch.setattr(alert_service, "generate_for_analysis", lambda *a, **k: 1 / 0)
    final = run(client, manager, vid)
    assert final["status"] == "completed" and final["zone_event_count"] == 2
    assert alerts(client)["total"] == 0


# ------------------------------------------------------------------ lifecycle
@pytest.fixture()
def one_alert(env):
    client, manager, vid = env
    setup_zone(client, vid)
    run(client, manager, vid)
    return client, alerts(client, sort="video_time")["items"][0]


def test_full_lifecycle_with_persisted_history(one_alert):
    client, a = one_alert
    assert a["status"] == "new" and a["acknowledged_at"] is None
    r = client.post(f"/api/alerts/{a['id']}/acknowledge", json={"note": "looking"})
    assert r.status_code == 200 and r.json()["status"] == "acknowledged" and r.json()["acknowledged_at"]
    r = client.post(f"/api/alerts/{a['id']}/resolve").json()
    assert r["status"] == "resolved" and r["resolved_at"]
    r = client.post(f"/api/alerts/{a['id']}/reopen").json()
    assert r["status"] == "new" and r["resolved_at"] is None and r["acknowledged_at"] is None
    hist = client.get(f"/api/alerts/{a['id']}").json()["history"]
    assert [(h["from_status"], h["to_status"]) for h in hist] == [
        (None, "new"), ("new", "acknowledged"), ("acknowledged", "resolved"), ("resolved", "new")]
    assert hist[1]["note"] == "looking"


def test_resolve_directly_from_new_and_invalid_transitions_are_409(one_alert):
    client, a = one_alert
    i = a["id"]
    assert client.post(f"/api/alerts/{i}/reopen").status_code == 409          # not resolved
    assert client.post(f"/api/alerts/{i}/resolve").status_code == 200
    assert client.post(f"/api/alerts/{i}/acknowledge").status_code == 409     # resolved
    assert client.post(f"/api/alerts/{i}/resolve").status_code == 409
    client.post(f"/api/alerts/{i}/reopen")
    client.post(f"/api/alerts/{i}/acknowledge")
    assert client.post(f"/api/alerts/{i}/acknowledge").status_code == 409


def test_status_persists_and_unknown_alert_is_404(one_alert):
    client, a = one_alert
    client.post(f"/api/alerts/{a['id']}/acknowledge")
    assert alerts(client, status="acknowledged")["total"] == 1 and alerts(client, status="new")["total"] == 1
    assert client.get("/api/alerts/9999").status_code == 404
    assert client.post("/api/alerts/9999/resolve").status_code == 404
    assert client.get("/api/alerts/9999/snapshot").status_code == 404
    assert client.post(f"/api/alerts/{a['id']}/resolve", json={"note": "x" * 301}).status_code == 422


# ------------------------------------------------------------------ filtering / pagination / summary
def test_filters_pagination_sorting_and_validation(env):
    client, manager, vid = env
    zone, line = setup_zone(client, vid), setup_line(client, vid)
    run(client, manager, vid)
    assert alerts(client, severity="warning")["total"] == 1 and alerts(client, severity="normal")["total"] == 2
    assert alerts(client, alert_type="line_crossing")["total"] == 1
    assert alerts(client, zone_id=zone["id"])["total"] == 2 and alerts(client, line_id=line["id"])["total"] == 1
    assert alerts(client, class_name="person")["total"] == 3 and alerts(client, class_name="car")["total"] == 0
    assert alerts(client, analysis_id=9999)["total"] == 0
    assert alerts(client, created_from="2999-01-01T00:00:00Z")["total"] == 0
    assert alerts(client, created_to="2999-01-01T00:00:00Z")["total"] == 3
    page = alerts(client, limit=2, offset=0, sort="severity")
    assert page["total"] == 3 and len(page["items"]) == 2 and page["items"][0]["severity"] == "warning"
    assert len(alerts(client, limit=2, offset=2)["items"]) == 1
    for bad in ({"severity": "urgent"}, {"status": "closed"}, {"sort": "random"}, {"limit": 0}, {"limit": 500}, {"offset": -1}):
        assert client.get("/api/alerts", params=bad).status_code == 422, bad


def test_summary_counts_follow_status_changes(env):
    client, manager, vid = env
    setup_zone(client, vid)
    setup_line(client, vid)
    run(client, manager, vid)
    s = client.get("/api/alerts/summary").json()
    assert (s["total"], s["new"], s["acknowledged"], s["resolved"], s["active"]) == (3, 3, 0, 0, 3)
    assert (s["warning"], s["critical"], s["active_warning"]) == (1, 0, 1)
    assert set(s["alert_types"]) == {"line_crossing", "restricted_zone_entry", "zone_exit"}
    w = alerts(client, severity="warning")["items"][0]
    client.post(f"/api/alerts/{w['id']}/acknowledge")
    client.post(f"/api/alerts/{alerts(client, severity='normal')['items'][0]['id']}/resolve")
    s = client.get("/api/alerts/summary").json()
    assert (s["new"], s["acknowledged"], s["resolved"], s["active"]) == (1, 1, 1, 2)


# ------------------------------------------------------------------ incidents
@pytest.fixture()
def three(env):
    client, manager, vid = env
    setup_zone(client, vid)
    setup_line(client, vid)
    run(client, manager, vid)
    return client, alerts(client, sort="video_time")["items"]


def test_incident_groups_alerts_with_derived_fields(three):
    client, items = three
    r = client.post("/api/incidents", json={"alert_ids": [a["id"] for a in items], "title": "Gate activity", "note": "first"})
    assert r.status_code == 201
    inc = r.json()
    assert inc["title"] == "Gate activity" and inc["status"] == "open" and inc["severity"] == "warning"
    assert inc["alert_count"] == 3 and len(inc["alerts"]) == 3 and inc["video_id"] == items[0]["video_id"]
    assert inc["start_timestamp_s"] == min(a["timestamp_s"] for a in items)
    assert inc["latest_timestamp_s"] == max(a["timestamp_s"] for a in items)
    assert [z["name"] for z in inc["zones"]] == ["gate"] and [ln["name"] for ln in inc["lines"]] == ["gate"]
    assert [n["text"] for n in inc["notes"]] == ["first"]
    detail = client.get(f"/api/alerts/{items[0]['id']}").json()
    assert detail["incident"]["id"] == inc["id"] and alerts(client, incident_id=inc["id"])["total"] == 3
    assert client.get(f"/api/incidents/{inc['id']}").json()["id"] == inc["id"]


def test_incident_default_title_and_listing_filters(three):
    client, items = three
    client.post("/api/incidents", json={"alert_ids": [items[0]["id"]]})
    inc = client.post("/api/incidents", json={"alert_ids": [items[1]["id"], items[2]["id"]]}).json()
    assert inc["title"].startswith("2 alerts")
    body = client.get("/api/incidents").json()
    assert body["total"] == 2 and body["items"][0]["id"] == inc["id"]             # newest first
    assert client.get("/api/incidents", params={"status": "resolved"}).json()["total"] == 0
    assert client.get("/api/incidents", params={"severity": "warning"}).json()["total"] == 1
    assert client.get("/api/incidents", params={"status": "bogus"}).status_code == 422
    assert len(client.get("/api/incidents", params={"limit": 1}).json()["items"]) == 1


def test_incident_validation(three, env):
    client, items = three
    ids = [a["id"] for a in items]
    assert client.post("/api/incidents", json={"alert_ids": []}).status_code == 422
    assert client.post("/api/incidents", json={"alert_ids": [9999]}).status_code == 404
    assert client.post("/api/incidents", json={"alert_ids": ids, "title": "x" * 161}).status_code == 422
    assert client.post("/api/incidents", json={"alert_ids": ids[:1]}).status_code == 201
    assert client.post("/api/incidents", json={"alert_ids": ids[:2]}).status_code == 409          # already grouped
    assert client.post("/api/incidents", json={"alert_ids": ids[1:], "title": "  "}).status_code == 201
    assert client.get("/api/incidents/9999").status_code == 404


def test_incident_cannot_mix_analyses(env, video_file):
    client, manager, vid = env
    setup_zone(client, vid)
    run(client, manager, vid)
    manager._backend.detector = SequenceDetector(walker())
    run(client, manager, vid)
    a = alerts(client)["items"]
    assert len({x["analysis_id"] for x in a}) == 2
    mixed = [next(x["id"] for x in a if x["analysis_id"] == i) for i in {x["analysis_id"] for x in a}]
    assert client.post("/api/incidents", json={"alert_ids": mixed}).status_code == 422


def test_incident_limit_is_configurable(three):
    client, items = three
    from app.core.config import get_settings
    import app.api.incidents as mod  # noqa: F401
    client.app.dependency_overrides[get_settings] = lambda: get_settings().model_copy(update={"max_incident_alerts": 2})
    try:
        assert client.post("/api/incidents", json={"alert_ids": [a["id"] for a in items]}).status_code == 422
    finally:
        client.app.dependency_overrides.pop(get_settings, None)


def test_incident_lifecycle_notes_and_resolve_cascade(three):
    client, items = three
    inc = client.post("/api/incidents", json={"alert_ids": [a["id"] for a in items]}).json()
    i = inc["id"]
    assert client.post(f"/api/incidents/{i}/reopen").status_code == 409
    assert client.post(f"/api/incidents/{i}/acknowledge").json()["status"] == "acknowledged"
    assert client.post(f"/api/incidents/{i}/acknowledge").status_code == 409
    n = client.post(f"/api/incidents/{i}/notes", json={"text": " checked the footage "})
    assert n.status_code == 201 and n.json()["text"] == "checked the footage"
    assert client.post(f"/api/incidents/{i}/notes", json={"text": "   "}).status_code == 422
    assert client.post(f"/api/incidents/{i}/notes", json={"text": "x" * 2001}).status_code == 422
    assert client.post("/api/incidents/9999/notes", json={"text": "a"}).status_code == 404
    client.post(f"/api/alerts/{items[0]['id']}/acknowledge")
    done = client.post(f"/api/incidents/{i}/resolve").json()
    assert done["status"] == "resolved" and done["resolved_at"] and len(done["notes"]) == 1
    assert {a["status"] for a in done["alerts"]} == {"resolved"}
    assert client.get("/api/alerts/summary").json()["open_incidents"] == 0
    assert client.post(f"/api/incidents/{i}/resolve").status_code == 409
    reopened = client.post(f"/api/incidents/{i}/reopen").json()
    assert reopened["status"] == "open" and reopened["resolved_at"] is None
    hist = client.get(f"/api/alerts/{items[0]['id']}").json()["history"]
    assert hist[-1]["note"] == "Resolved with incident"


def test_deleting_an_analysis_removes_its_alerts_and_incidents(three, db_session):
    client, items = three
    client.post("/api/incidents", json={"alert_ids": [a["id"] for a in items]})
    db_session.delete(db_session.get(Analysis, items[0]["analysis_id"]))
    db_session.commit()
    assert db_session.scalar(select(func.count()).select_from(Alert)) == 0
    assert client.get("/api/incidents").json()["total"] == 0


# ------------------------------------------------------------------ evidence
def test_evidence_uses_only_real_data(one_alert):
    client, a = one_alert
    d = client.get(f"/api/alerts/{a['id']}").json()
    e = d["evidence"]
    assert e["analysis_id"] == a["analysis_id"] and e["video_id"] == a["video_id"] and e["video_name"]
    assert (e["frame_index"], e["timestamp_s"], e["track_id"], e["class_name"]) == (
        a["frame_index"], a["timestamp_s"], a["track_id"], "person")
    assert e["source_type"] == "zone" and e["source_name"] == "gate" and e["metadata"] == d["event_data"]
    assert e["snapshot_url"] == f"/api/alerts/{a['id']}/snapshot"
    assert e["annotated_video_url"] == f"/api/analyses/{a['analysis_id']}/output"
    assert e["annotated_video_start_s"] == max(0.0, round(a["timestamp_s"] - 2, 2))
    assert e["source_video_url"] == f"/api/videos/{a['video_id']}/stream"


def test_snapshot_is_a_real_frame_with_the_object_marked_and_is_cached(one_alert, settings_env):
    import cv2
    import numpy as np
    client, a = one_alert
    r = client.get(f"/api/alerts/{a['id']}/snapshot")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    img = cv2.imdecode(np.frombuffer(r.content, np.uint8), cv2.IMREAD_COLOR)
    assert img.shape[:2] == (48, 64)
    files = list((settings_env.event_path / "snapshots").glob("*.jpg"))
    assert len(files) == 1 and not list((settings_env.event_path / "snapshots").glob("*.part"))
    assert client.get(f"/api/alerts/{a['id']}/snapshot").content == r.content


def test_snapshot_fails_cleanly_when_the_source_video_is_gone(one_alert, settings_env):
    client, a = one_alert
    for f in settings_env.upload_path.glob("*"):
        f.unlink()
    r = client.get(f"/api/alerts/{a['id']}/snapshot")
    assert r.status_code == 404
    d = client.get(f"/api/alerts/{a['id']}")
    assert d.status_code == 200 and d.json()["evidence"]["annotated_video_url"]    # video link still offered


def test_rules_endpoint_and_no_secrets(one_alert):
    client, a = one_alert
    rules = client.get("/api/alerts/rules").json()["rules"]
    assert {r["id"] for r in rules} == {"restricted_zone_entry", "zone_exit", "line_crossing"}
    text = str(client.get(f"/api/alerts/{a['id']}").json()).lower()
    assert "sqlite" not in text and "upload" not in text and "/tmp" not in text
