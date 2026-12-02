"""Analytics, comparison, report and exports (Milestone 9) against hand-built analyses with known, checkable numbers."""
from __future__ import annotations

import csv
import io
import json
from datetime import datetime

import pytest
from sqlalchemy import select

from app.models.alert import Alert
from app.models.analysis import Analysis
from app.models.video import Video
from app.services import alert_service, analytics_service as an
from app.services import report_service as rs

SQUARE = [[0, 0], [10, 0], [10, 10], [0, 10]]


def ze(t, zone_id, name, track, cls, frame, ts):
    return {"type": t, "zone_id": zone_id, "zone_name": name, "track_id": track, "class_name": cls, "frame_index": frame, "timestamp_s": ts, "reason": "debounced", "point": [1, 1]}


def le(line_id, track, cls, direction, frame, ts):
    return {"type": "line_cross", "line_id": line_id, "line_name": "Fence", "track_id": track, "class_name": cls, "direction": direction, "frame_index": frame, "timestamp_s": ts,
            "point": [1, 1], "crossing_point": [1, 1], "from_point": [0, 0], "from_frame_index": frame - 1}


def write_results(path, frames=100, bad_lines=False):
    """100 frames at 0.1 s. person: frames 0-59 and 70-79; car: frames 60-79. Tracks: 1 p 0-19, 2 p 20-59, 4 car 60-79, 3 p 70-79."""
    tracks = {1: ("person", 0, 19), 2: ("person", 20, 59), 4: ("car", 60, 79), 3: ("person", 70, 79)}
    with path.open("w") as fh:
        for i in range(frames):
            dets = ([{"class_name": "person"}] if i < 60 or 70 <= i < 80 else []) + ([{"class_name": "car"}] if 60 <= i < 80 else [])
            trs = [{"track_id": tid, "class_name": c} for tid, (c, a, b) in tracks.items() if a <= i <= b]
            fh.write(json.dumps({"frame": i, "t": round(i * 0.1, 3), "detections": dets, "tracks": trs}) + "\n")
            if bad_lines and i == 10:
                fh.write("{not json\n")
                fh.write('{"frame": 11}\n')


@pytest.fixture()
def data(db_session, settings_env):
    v = Video(original_name="gate.avi", stored_name="a" * 8, size_bytes=1, width=64, height=48, fps=10.0, frame_count=100, duration_s=10.0)
    v2 = Video(original_name="yard.avi", stored_name="b" * 8, size_bytes=1, width=64, height=48, fps=10.0, frame_count=50, duration_s=5.0)
    db_session.add_all([v, v2])
    db_session.flush()
    results = settings_env.analysis_path / "a.jsonl"
    write_results(results)
    a = Analysis(video_id=v.id, status="completed", model_name="yolo11n.pt", device="cpu", confidence=0.35, iou=0.5, imgsz=320, frame_skip=1,
                 processed_frames=100, total_frames=100, elapsed_s=3.3333, fps=30.0, avg_inference_ms=20.0, avg_tracking_ms=1.0,
                 counts={"person": 70, "car": 20}, total_detections=90, frames_with_detections=80, max_in_frame=2,
                 tracking_enabled=True, tracker_name="ByteTrack", total_tracks=4, track_counts={"person": 3, "car": 1},
                 zone_monitoring=True, zones_used=[{"id": 1, "name": "Gate", "points": SQUARE}, {"id": 2, "name": "Yard", "points": SQUARE}],
                 zone_stats={"1": {"name": "Gate", "occupancy": 0, "max_occupancy": 2, "entries": 3, "exits": 2, "entries_by_class": {"person": 2, "car": 1}},
                             "2": {"name": "Yard", "occupancy": 0, "max_occupancy": 1, "entries": 1, "exits": 1, "entries_by_class": {"person": 1}}},
                 zone_events=[ze("enter", 1, "Gate", 1, "person", 10, 1.0), ze("exit", 1, "Gate", 1, "person", 20, 2.0), ze("enter", 1, "Gate", 2, "person", 30, 3.0),
                              ze("enter", 1, "Gate", 4, "car", 50, 5.0), ze("exit", 1, "Gate", 2, "person", 60, 6.0), ze("enter", 2, "Yard", 3, "person", 70, 7.0),
                              ze("exit", 2, "Yard", 3, "person", 80, 8.0)], zone_event_count=7,
                 line_monitoring=True, lines_used=[{"id": 1, "name": "Fence", "points": [[0, 0], [10, 10]]}],
                 line_stats={"1": {"name": "Fence", "total": 4, "a_to_b": 3, "b_to_a": 1, "by_class": {"person": {"a_to_b": 2, "b_to_a": 1}, "car": {"a_to_b": 1, "b_to_a": 0}}}},
                 line_events=[le(1, 1, "person", "a_to_b", 25, 2.5), le(1, 2, "person", "b_to_a", 45, 4.5), le(1, 2, "person", "a_to_b", 65, 6.5), le(1, 4, "car", "a_to_b", 90, 9.0)],
                 line_event_count=4, results_name="a.jsonl")
    b = Analysis(video_id=v2.id, status="completed", model_name="yolo11n.pt", device="cpu", confidence=0.35, iou=0.5, imgsz=320, frame_skip=1,
                 processed_frames=50, total_frames=50, elapsed_s=2.5, fps=20.0, counts={"person": 30}, total_detections=30, tracking_enabled=True, total_tracks=2,
                 track_counts={"person": 2})
    db_session.add_all([a, b])
    db_session.commit()
    alert_service.generate_for_analysis(db_session, a)
    db_session.commit()
    return {"a": a, "b": b, "v": v, "v2": v2, "db": db_session, "settings": settings_env}


def compute(d, **filters):
    bucket = filters.pop("bucket_s", None)
    return an.compute(d["db"], d["settings"], an.Filters(**filters), bucket)


# ------------------------------------------------------------------ detections / tracking
def test_detection_metrics_and_class_distribution(data):
    r = compute(data, analysis_id=data["a"].id)
    d = r["detections"]
    assert d["total"] == 90 and d["frames_processed"] == 100 and d["per_frame_avg"] == 0.9 and d["max_in_frame"] == 2
    assert [(c["name"], c["count"], c["percent"]) for c in d["by_class"]] == [("person", 70, 77.8), ("car", 20, 22.2)]
    assert r["kpis"] == {"analyses": 1, "detections": 90, "unique_tracks": 4, "zone_events": 7, "line_crossings": 4, "alerts": 11, "incidents": 0}


def test_tracking_metrics_from_results_file(data):
    t = compute(data, analysis_id=data["a"].id)["tracking"]
    assert t["total_unique"] == 4 and t["detail_available"]
    assert [(c["name"], c["count"]) for c in t["by_class"]] == [("person", 3), ("car", 1)]
    assert t["avg_duration_s"] == 2.15                                    # (1.9 + 3.9 + 1.9 + 0.9) / 4
    assert t["longest_track"] == {"track_id": 2, "class_name": "person", "duration_s": 3.9}
    assert t["avg_active_per_frame"] == 0.9 and t["max_active"] == 2


def test_multi_analysis_scope_sums_db_numbers_and_skips_file_only_metrics(data):
    r = compute(data)
    assert r["kpis"]["analyses"] == 2 and r["kpis"]["detections"] == 120 and r["kpis"]["unique_tracks"] == 6
    assert r["timeline"] is None and r["tracking"]["detail_available"] is False and r["scope"]["single_analysis_id"] is None
    assert any("single analysis" in n for n in r["notes"])
    assert r["performance"]["weighted_fps"] == round((100 + 50) / (3.3333 + 2.5), 1)


# ------------------------------------------------------------------ zones / lines
def test_zone_metrics_ranking_ratio_and_per_class(data):
    z = compute(data, analysis_id=data["a"].id)["zones"]
    gate, yard = z["rows"]
    assert (gate["name"], gate["entries"], gate["exits"], gate["events"], gate["entry_exit_ratio"], gate["peak_occupancy"]) == ("Gate", 3, 2, 5, 1.5, 2)
    assert gate["by_class"] == {"car": {"entries": 1, "exits": 0}, "person": {"entries": 2, "exits": 2}}
    assert (yard["entries"], yard["exits"], yard["entry_exit_ratio"]) == (1, 1, 1.0)
    assert z["total_entries"] == 4 and z["total_exits"] == 3


def test_zone_exit_ratio_is_none_not_a_division_error(data):
    a = data["a"]
    a.zone_stats = {"1": {**a.zone_stats["1"], "exits": 0}, "2": a.zone_stats["2"]}
    data["db"].commit()
    gate = compute(data, analysis_id=a.id)["zones"]["rows"][0]
    assert gate["entry_exit_ratio"] is None


def test_line_metrics_direction_and_classes(data):
    ln = compute(data, analysis_id=data["a"].id)["lines"]
    assert (ln["total"], ln["a_to_b"], ln["b_to_a"], ln["a_to_b_percent"]) == (4, 3, 1, 75.0)
    assert ln["rows"][0]["by_class"] == {"person": {"a_to_b": 2, "b_to_a": 1}, "car": {"a_to_b": 1, "b_to_a": 0}}
    assert {(c["name"], c["count"]) for c in ln["by_class"]} == {("person", 3), ("car", 1)}


def test_same_zone_name_in_two_analyses_is_merged_with_max_peak(data):
    db = data["db"]
    c = Analysis(video_id=data["v"].id, status="completed", model_name="m", device="cpu", confidence=.3, iou=.5, imgsz=320, frame_skip=1, processed_frames=10, fps=10.0,
                 tracking_enabled=True, zone_monitoring=True, zones_used=[{"id": 9, "name": "Gate", "points": SQUARE}],
                 zone_stats={"9": {"name": "Gate", "max_occupancy": 5, "entries": 2, "exits": 1, "entries_by_class": {"person": 2}}}, zone_event_count=3)
    db.add(c)
    db.commit()
    gate = next(z for z in compute(data)["zones"]["rows"] if z["name"] == "Gate")
    assert (gate["entries"], gate["exits"], gate["peak_occupancy"]) == (5, 3, 5)


# ------------------------------------------------------------------ alerts / incidents
def test_alert_metrics_match_the_alert_table(data):
    db = data["db"]
    rows = list(db.scalars(select(Alert)))
    r = compute(data, analysis_id=data["a"].id)["alerts"]
    assert r["total"] == len(rows) == 11
    assert r["by_severity"] == {"normal": 7, "warning": 4, "critical": 0}
    assert r["by_status"] == {"new": 11, "acknowledged": 0, "resolved": 0}
    assert {(x["name"], x["count"]) for x in r["by_type"]} == {("restricted_zone_entry", 4), ("zone_exit", 3), ("line_crossing", 4)}
    assert {(x["name"], x["count"]) for x in r["by_zone"]} == {("Gate", 5), ("Yard", 2)}
    assert [(x["name"], x["count"]) for x in r["by_line"]] == [("Fence", 4)]
    assert {(x["name"], x["count"]) for x in r["by_class"]} == {("person", 9), ("car", 2)}
    assert r["response"]["time_to_resolve"]["count"] == 0 and r["response"]["time_to_resolve"]["mean_s"] is None


def test_alert_resolution_statistics_use_real_timestamps(data):
    db = data["db"]
    first = db.scalars(select(Alert).order_by(Alert.id)).first()
    alert_service.transition(db, first, "acknowledge")
    alert_service.transition(db, first, "resolve")
    r = compute(data, analysis_id=data["a"].id)["alerts"]
    assert r["by_status"]["resolved"] == 1 and r["by_status"]["new"] == 10
    assert r["response"]["time_to_acknowledge"]["count"] == 1 and r["response"]["time_to_resolve"]["count"] == 1
    assert r["response"]["time_to_resolve"]["median_s"] >= 0 and "wall-clock" in r["response"]["basis"]


def test_incident_metrics(data):
    db = data["db"]
    ids = [a.id for a in db.scalars(select(Alert).where(Alert.source_type == "zone").order_by(Alert.timestamp_s))][:3]
    inc = alert_service.create_incident(db, ids, "Gate activity", 200)
    alert_service.create_incident(db, [a.id for a in db.scalars(select(Alert).where(Alert.incident_id.is_(None)).limit(2))], "Other", 200)
    alert_service.incident_action(db, inc, "resolve")
    i = compute(data, analysis_id=data["a"].id)["incidents"]
    assert i["total"] == 2 and i["by_status"] == {"open": 1, "acknowledged": 0, "resolved": 1}
    assert i["by_severity"]["warning"] >= 1 and i["alerts_per_incident"] == {"mean": 2.5, "max": 3}
    assert i["duration"]["resolved_count"] == 1 and i["duration"]["mean_s"] >= 0
    assert i["video_span"]["max_s"] >= 0 and {"id", "title", "severity", "status", "alert_count"} <= set(i["items"][0])
    assert compute(data, analysis_id=data["a"].id, severity="warning")["kpis"]["incidents"] <= 2
    assert compute(data, analysis_id=data["a"].id, status="resolved")["incidents"]["total"] == 1


# ------------------------------------------------------------------ timeline
def test_timeline_buckets_are_video_time_and_sum_to_totals(data):
    tl = compute(data, analysis_id=data["a"].id, bucket_s=5)["timeline"]
    assert tl["basis"] == "video time" and tl["bucket_s"] == 5 and len(tl["buckets"]) == 2
    b0, b1 = tl["buckets"]
    assert (b0["frames"], b0["detections"], b1["detections"]) == (50, 50, 40)
    assert (b0["zone_entries"], b1["zone_entries"], b0["zone_exits"], b1["zone_exits"]) == (2, 2, 1, 2)
    assert (b0["line_crossings"], b1["line_crossings"], b0["alerts"], b1["alerts"]) == (2, 2, 5, 6)
    assert (b0["new_tracks"], b1["new_tracks"]) == (2, 2)
    assert sum(b["detections"] for b in tl["buckets"]) == 90 and sum(b["alerts"] for b in tl["buckets"]) == 11
    assert b0["label"] == "0:00" and b1["label"] == "0:05"


def test_timeline_respects_class_filter_and_validates_bucket(data):
    tl = compute(data, analysis_id=data["a"].id, bucket_s=5, class_name="car")["timeline"]
    assert sum(b["detections"] for b in tl["buckets"]) == 20 and sum(b["zone_entries"] for b in tl["buckets"]) == 1
    with pytest.raises(an.ServiceError):
        compute(data, analysis_id=data["a"].id, bucket_s=0.1)          # below the 0.5 s minimum
    assert len(compute(data, analysis_id=data["a"].id, bucket_s=0.5)["timeline"]["buckets"]) == 20


def test_missing_results_file_degrades_cleanly(data):
    (data["settings"].analysis_path / "a.jsonl").unlink()
    r = compute(data, analysis_id=data["a"].id)
    assert r["timeline"] is None and r["tracking"]["detail_available"] is False and r["detections"]["total"] == 90
    assert any("no results file" in n or "could not be read" in n for n in r["notes"])


def test_malformed_results_lines_are_skipped_and_reported(data):
    write_results(data["settings"].analysis_path / "a.jsonl", bad_lines=True)
    r = compute(data, analysis_id=data["a"].id, bucket_s=5)
    assert r["results_file"]["bad_lines"] == 2 and any("2 unreadable" in n for n in r["notes"])
    assert sum(b["detections"] for b in r["timeline"]["buckets"]) == 90


# ------------------------------------------------------------------ filters
def test_class_filter_recomputes_everything_consistently(data):
    r = compute(data, class_name="car", analysis_id=data["a"].id)
    assert r["kpis"]["detections"] == 20 and r["kpis"]["unique_tracks"] == 1
    assert r["kpis"]["line_crossings"] == 1 and r["kpis"]["zone_events"] == 1            # car entered Gate once, never exited
    assert r["zones"]["rows"][0]["peak_occupancy"] is None                                # occupancy is not per-class
    assert r["kpis"]["alerts"] == 2 and r["alerts"]["by_class"] == [{"name": "car", "count": 2, "percent": 100.0}]


def test_zone_and_line_filters_narrow_sources(data):
    z = compute(data, analysis_id=data["a"].id, zone_id=2)
    assert [r["name"] for r in z["zones"]["rows"]] == ["Yard"] and z["lines"]["rows"] == [] and z["kpis"]["alerts"] == 2
    assert any("not tied to a zone" in n for n in z["notes"])
    ln = compute(data, analysis_id=data["a"].id, line_id=1)
    assert ln["zones"]["rows"] == [] and ln["kpis"]["line_crossings"] == 4 and ln["kpis"]["alerts"] == 4
    both = compute(data, analysis_id=data["a"].id, zone_id=1, line_id=1)
    assert both["kpis"]["alerts"] == 5 + 4 and both["kpis"]["zone_events"] == 5 and both["kpis"]["line_crossings"] == 4


def test_severity_status_and_period_filters(data):
    assert compute(data, analysis_id=data["a"].id, severity="warning")["kpis"]["alerts"] == 4
    assert compute(data, analysis_id=data["a"].id, status="resolved")["kpis"]["alerts"] == 0
    assert compute(data, video_id=data["v2"].id)["kpis"]["analyses"] == 1
    far = datetime(2999, 1, 1)
    assert compute(data, created_from=far)["kpis"]["analyses"] == 0 and compute(data, created_to=far)["kpis"]["analyses"] == 2


def test_invalid_filters_and_unknown_analysis(data):
    from app.services.errors import ServiceError
    for bad in ({"severity": "urgent"}, {"status": "closed"}):
        with pytest.raises(ServiceError):
            compute(data, **bad)
    with pytest.raises(ServiceError) as e:
        compute(data, analysis_id=999)
    assert e.value.status_code == 404


# ------------------------------------------------------------------ empty / edge data
def test_empty_database_has_no_invented_numbers(db_session, settings_env):
    r = an.compute(db_session, settings_env, an.Filters())
    assert r["kpis"] == {"analyses": 0, "detections": 0, "unique_tracks": 0, "zone_events": 0, "line_crossings": 0, "alerts": 0, "incidents": 0}
    assert r["detections"]["per_frame_avg"] is None and r["detections"]["by_class"] == [] and r["lines"]["a_to_b_percent"] is None
    assert r["performance"]["weighted_fps"] is None and r["timeline"] is None and r["insights"] == []
    assert r["alerts"]["by_severity"] == {"normal": 0, "warning": 0, "critical": 0}


def test_analysis_with_no_events_or_tracking_has_no_zone_line_or_track_rows(data):
    r = compute(data, analysis_id=data["b"].id)
    assert r["zones"]["rows"] == [] and r["lines"]["rows"] == [] and r["kpis"]["alerts"] == 0
    assert r["timeline"] is None and any("results file" in n for n in r["notes"])


def test_safe_division_helpers():
    assert an.pct(1, 0) is None and an.ratio(1, 0) is None and an.pct(1, 4) == 25.0 and an.ratio(3, 2) == 1.5


def test_unfinished_and_failed_analyses_are_excluded(data):
    data["b"].status = "running"
    data["db"].commit()
    assert compute(data)["kpis"]["analyses"] == 1


def test_stored_event_cap_is_disclosed(data):
    a = data["a"]
    a.zone_event_count = 50                      # true total exceeds the 7 stored events
    data["db"].commit()
    r = compute(data, analysis_id=a.id)
    assert r["zones"]["per_class_from_stored_events"] is True and any("more events than the database stores" in n for n in r["notes"])
    assert any("more events than the database stores" in x for x in r["limitations"])


# ------------------------------------------------------------------ insights
def test_insights_are_derived_from_the_numbers(data):
    r = compute(data, analysis_id=data["a"].id, bucket_s=5)
    ins = {i["id"]: i["text"] for i in r["insights"]}
    assert ins["top_class"].startswith("Person was the most frequently detected class: 70 of 90 detections (77.8%)")
    assert ins["top_zone_entries"] == "Gate recorded the highest number of zone entries (3)."
    assert ins["peak_occupancy"] == "Peak occupancy was 2 objects at the same time in Gate."
    assert ins["direction_share"] == "A→B crossings represented 75.0% of all 4 line crossings."
    assert ins["warning_alerts"] == "Warning alerts accounted for 4 of 11 generated alerts."
    assert ins["alert_status"] == "0 of 11 alerts are resolved; 11 still need attention."
    assert ins["longest_track"].startswith("The longest track (person #2) was visible for 3.9 s")
    assert ins["fps"] == "Analysis processed at 30 FPS."
    assert ins["busiest_period"] == "The busiest period was 0:05 of video time with 6 zone/line events."     # 5 vs 6 events
    assert all(i["basis"] for i in r["insights"])


def test_insights_are_not_emitted_without_support(data):
    r = compute(data, analysis_id=data["b"].id)
    ids = {i["id"] for i in r["insights"]}
    assert ids == {"top_class", "fps"}                                   # no zones, lines, alerts, tracks detail
    assert not any(i["id"] in ids for i in compute(data, class_name="bus")["insights"] if i["id"] != "fps")


def test_ties_do_not_produce_a_false_superlative(data):
    a = data["a"]
    a.counts = {"person": 10, "car": 10}
    a.zone_stats = {"1": {**a.zone_stats["1"], "entries": 2}, "2": {**a.zone_stats["2"], "entries": 2}}
    data["db"].commit()
    ids = {i["id"] for i in compute(data, analysis_id=a.id)["insights"]}
    assert "top_class" not in ids and "top_zone_entries" not in ids


# ------------------------------------------------------------------ comparison
def test_compare_two_analyses_with_differences(data):
    r = rs.compare(data["db"], data["settings"], data["a"].id, data["b"].id)
    rows = {x["key"]: x for x in r["rows"]}
    assert rows["detections"] == {"key": "detections", "label": "Total detections", "unit": None, "a": 90, "b": 30, "difference": -60, "percent": -66.7, "comparable": True, "percent_note": None}
    assert rows["video_duration_s"]["difference"] == -5.0 and rows["fps"]["difference"] == -10.0 and rows["fps"]["percent"] == -33.3
    assert rows["alerts"]["a"] == 11 and rows["alerts"]["b"] == 0 and rows["alerts"]["percent"] == -100.0
    assert rows["incidents"]["percent"] is None and rows["incidents"]["percent_note"].startswith("Not defined")        # A is 0
    assert any("different videos" in n for n in r["notes"]) and any("different durations" in n for n in r["notes"])
    per_min = {x["key"]: x for x in r["normalised_rows"]}
    assert per_min["detections_per_min"]["a"] == 540.0 and per_min["detections_per_min"]["b"] == 360.0


def test_compare_flags_incomparable_metrics(data):
    b = data["b"]
    b.tracking_enabled, b.imgsz = False, 640
    data["db"].commit()
    r = rs.compare(data["db"], data["settings"], data["a"].id, b.id)
    rows = {x["key"]: x for x in r["rows"]}
    assert rows["detections"]["comparable"] is False and rows["detections"]["difference"] is None
    assert rows["unique_tracks"]["comparable"] is False and rows["line_crossings"]["comparable"] is False
    assert rows["frames"]["comparable"] is True
    assert any("imgsz" in n for n in r["notes"]) and any("Tracking was enabled in only one" in n for n in r["notes"])


def test_compare_validation(data, analysis_client):
    client, _ = analysis_client
    a, b = data["a"].id, data["b"].id
    assert client.get("/api/analytics/compare", params={"a": a, "b": a}).status_code == 422
    assert client.get("/api/analytics/compare", params={"a": a, "b": 999}).status_code == 404
    data["b"].status = "stopped"
    data["db"].commit()
    assert client.get("/api/analytics/compare", params={"a": a, "b": b}).status_code == 409
    assert client.get("/api/analytics/compare", params={"a": a}).status_code == 422


# ------------------------------------------------------------------ report + exports
def test_report_contains_header_summary_findings_limitations_and_evidence(data):
    rep = rs.build_report(data["db"], data["settings"], data["a"].id, 5)
    assert rep["header"]["source_video"] == "gate.avi" and rep["header"]["resolution"] == "64x48" and rep["header"]["video_duration_s"] == 10.0
    assert rep["summary"] == {"detections": 90, "unique_tracks": 4, "zone_events": 7, "line_crossings": 4, "alerts": 11, "incidents": 0, "processing_fps": 30.0}
    assert rep["configuration"]["zones"][0]["name"] == "Gate" and rep["configuration"]["lines"][0]["name"] == "Fence"
    assert rep["key_findings"] == rep["analytics"]["insights"] and len(rep["limitations"]) >= 5
    assert [e["severity"] for e in rep["evidence"]] == ["warning"] * 3 and all(e["snapshot_url"].startswith("/api/alerts/") for e in rep["evidence"])
    assert any("wall-clock" in x for x in rep["limitations"]) and any("live CCTV" in x for x in rep["limitations"])


def test_report_numbers_equal_analytics_numbers(data, analysis_client):
    client, _ = analysis_client
    aid = data["a"].id
    ana = client.get("/api/analytics", params={"analysis_id": aid, "bucket_s": 5}).json()
    rep = client.get(f"/api/reports/{aid}", params={"bucket_s": 5}).json()
    for k in ("kpis", "detections", "tracking", "zones", "lines", "alerts", "incidents", "timeline", "insights"):
        assert rep["analytics"][k] == ana[k], k


def test_report_for_unknown_or_unfinished_analysis(data, analysis_client):
    client, _ = analysis_client
    assert client.get("/api/reports/999").status_code == 404
    data["b"].status = "running"
    data["db"].commit()
    assert client.get(f"/api/reports/{data['b'].id}").status_code == 409
    assert client.get(f"/api/reports/{data['a'].id}", params={"format": "docx"}).status_code == 422


def parse_csv(text):
    rows = [r for r in csv.reader(io.StringIO(text)) if r and not r[0].startswith("#")]
    assert rows[0] == ["section", "name", "metric", "value"]
    return {(r[0], r[1], r[2]): r[3] for r in rows[1:]}


def test_csv_export_matches_json(data, analysis_client):
    client, _ = analysis_client
    aid = data["a"].id
    r = client.get("/api/analytics/export", params={"format": "csv", "analysis_id": aid, "bucket_s": 5})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv") and "attachment" in r.headers["content-disposition"]
    csv_rows = parse_csv(r.text)
    js = client.get("/api/analytics/export", params={"format": "json", "analysis_id": aid, "bucket_s": 5})
    assert js.headers["content-type"] == "application/json" and "attachment" in js.headers["content-disposition"]
    j = js.json()
    for k, v in j["kpis"].items():
        assert csv_rows[("kpis", "all", k)] == str(v)
    for z in j["zones"]["rows"]:
        assert csv_rows[("zones", z["name"], "entries")] == str(z["entries"]) and csv_rows[("zones", z["name"], "exits")] == str(z["exits"])
    for ln in j["lines"]["rows"]:
        assert csv_rows[("lines", ln["name"], "a_to_b")] == str(ln["a_to_b"])
    for c in j["detections"]["by_class"]:
        assert csv_rows[("detections_by_class", c["name"], "count")] == str(c["count"])
    for s, n in j["alerts"]["by_severity"].items():
        assert csv_rows[("alerts_by_severity", s, "count")] == str(n)
    assert csv_rows[("timeline", "0.0s", "detections")] == "50" and csv_rows[("timeline", "5.0s", "detections")] == "40"
    assert csv_rows[("alert_response", "time_to_resolve", "mean_s")] == ""                    # None -> empty, not 0


def test_csv_neutralises_formula_injection_in_names(data):
    data["a"].zones_used = [{"id": 1, "name": "=HYPERLINK(\"x\")", "points": SQUARE}, {"id": 2, "name": "Yard", "points": SQUARE}]
    data["a"].zone_stats = {"1": {**data["a"].zone_stats["1"], "name": "=HYPERLINK(\"x\")"}, "2": data["a"].zone_stats["2"]}
    data["db"].commit()
    text = rs.to_csv(compute(data, analysis_id=data["a"].id))
    assert "'=HYPERLINK" in text and ",=HYPERLINK" not in text.replace("'=HYPERLINK", "")


def test_report_csv_and_json_downloads(data, analysis_client):
    client, _ = analysis_client
    aid = data["a"].id
    c = client.get(f"/api/reports/{aid}", params={"format": "csv"})
    assert c.status_code == 200 and f"analysis-{aid}-report.csv" in c.headers["content-disposition"] and c.text.startswith("# BorderVision AI analysis report")
    assert parse_csv(c.text)[("kpis", "all", "alerts")] == "11"
    j = client.get(f"/api/reports/{aid}", params={"download": "true"})
    assert "attachment" in j.headers["content-disposition"] and j.json()["summary"]["alerts"] == 11


def test_pdf_report_is_a_real_pdf_containing_the_real_values(data, analysis_client):
    client, _ = analysis_client
    r = client.get(f"/api/reports/{data['a'].id}", params={"format": "pdf"})
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf" and r.content[:5] == b"%PDF-" and len(r.content) > 5000
    assert "analysis-" in r.headers["content-disposition"] and r.headers["content-disposition"].endswith('.pdf"')
    text = _pdf_text(r.content)
    for needle in ("BorderVision AI", "Executive summary", "gate.avi", "64x48", "Detection analysis", "Zone analysis", "Line analysis", "Alert analysis", "Limitations",
                   "Gate", "Fence", "Warning alerts accounted for 4 of 11 generated alerts", "person", "yolo11n.pt"):
        assert needle in text, needle


def _pdf_text(blob: bytes) -> str:
    import re, zlib
    out = []
    for m in re.finditer(rb"stream\r?\n(.*?)endstream", blob, re.S):
        raw = m.group(1)
        for attempt in (lambda b: zlib.decompress(b), lambda b: __import__("base64").a85decode(b.strip(), adobe=True) and zlib.decompress(__import__("base64").a85decode(b.strip(), adobe=True))):
            try:
                out.append(attempt(raw).decode("latin-1"))
                break
            except Exception:
                continue
    joined = "\n".join(out)
    return "".join(re.findall(r"\((.*?)(?<!\\)\)", joined)) + joined


def test_pdf_survives_an_analysis_with_no_data(data, analysis_client):
    client, _ = analysis_client
    r = client.get(f"/api/reports/{data['b'].id}", params={"format": "pdf"})
    assert r.status_code == 200 and r.content[:5] == b"%PDF-"


def test_analytics_endpoint_validation(data, analysis_client):
    client, _ = analysis_client
    assert client.get("/api/analytics", params={"severity": "urgent"}).status_code == 422
    assert client.get("/api/analytics", params={"analysis_id": 999}).status_code == 404
    assert client.get("/api/analytics", params={"created_from": "2030-01-02T00:00:00", "created_to": "2030-01-01T00:00:00"}).status_code == 422
    assert client.get("/api/analytics", params={"analysis_id": data["a"].id, "bucket_s": 0.01}).status_code == 422
    assert client.get("/api/analytics/export", params={"format": "xml"}).status_code == 422
    body = client.get("/api/analytics").json()
    assert body["kpis"]["analyses"] == 2 and "sqlite" not in json.dumps(body).lower()
