"""Descriptive analytics over stored data (Milestone 9). Computed on demand, never inside the frame loop.

Sources of truth (nothing is duplicated into new tables):
  * Analysis row            -> detections, tracks, zone/line stats and capped event lists, performance, config
  * results JSONL (optional)-> per-frame detections/tracks for timelines and track durations (single analysis only)
  * Alert / Incident tables -> alert and incident metrics (M8)
  * Video row               -> duration and resolution

Time bases are never mixed: *video time* (seconds into the analysed video) for timelines, *analysis creation time* for
period filters and ordering, *wall-clock* only for operator actions on alerts/incidents (acknowledge/resolve latency).
There is no wall-clock timestamp for individual events, so no hourly/daily surveillance trend is produced.
"""
from __future__ import annotations

import json
import math
import statistics
from collections import Counter, OrderedDict, defaultdict
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.models.alert import Alert, Incident
from app.models.analysis import Analysis
from app.services import analysis_service
from app.services.alert_rules import SEVERITIES
from app.services.errors import ServiceError

FINISHED = ("completed", "stopped")
MAX_BUCKETS = 120
_CACHE: "OrderedDict[tuple, dict]" = OrderedDict()
_CACHE_SIZE = 16


# ------------------------------------------------------------------ small safe helpers
def pct(part: float, whole: float) -> float | None:
    """Percentage, or None when the whole is 0 (never a fake 0%)."""
    return round(100.0 * part / whole, 1) if whole else None


def ratio(a: float, b: float) -> float | None:
    return round(a / b, 2) if b else None


def _ranked(counter: dict[str, int | float], total: float | None = None) -> list[dict[str, Any]]:
    total = sum(counter.values()) if total is None else total
    rows = [{"name": k, "count": v, "percent": pct(v, total)} for k, v in counter.items() if v]
    return sorted(rows, key=lambda r: (-r["count"], r["name"]))


def _iso(d: datetime | None) -> str | None:
    if d is None:
        return None
    return (d if d.tzinfo else d.replace(tzinfo=timezone.utc)).isoformat()


@dataclass(frozen=True)
class Filters:
    analysis_id: int | None = None
    video_id: int | None = None
    zone_id: int | None = None
    line_id: int | None = None
    class_name: str | None = None
    severity: str | None = None
    status: str | None = None          # alert/incident status
    created_from: datetime | None = None
    created_to: datetime | None = None
    camera_id: int | None = None       # Milestone 10: sessions of one live camera (otherwise live sessions are not included)

    @property
    def source_filter(self) -> bool:
        return self.zone_id is not None or self.line_id is not None

    def source_ok(self, source_type: str, source_id: Any) -> bool:
        if not self.source_filter:
            return True
        return (source_type == "zone" and self.zone_id is not None and source_id == self.zone_id) or \
               (source_type == "line" and self.line_id is not None and source_id == self.line_id)

    def public(self) -> dict[str, Any]:
        return {k: (v.isoformat() if isinstance(v, datetime) else v) for k, v in self.__dict__.items() if v is not None}


def validate_filters(f: Filters) -> Filters:
    if f.severity and f.severity not in SEVERITIES:
        raise ServiceError(f"Invalid severity '{f.severity}'. Allowed: {', '.join(SEVERITIES)}.", 422)
    if f.status and f.status not in ("new", "acknowledged", "resolved", "open"):
        raise ServiceError("Invalid status. Allowed: new, acknowledged, resolved, open.", 422)
    if f.created_from and f.created_to and f.created_from > f.created_to:
        raise ServiceError("created_from must not be after created_to.", 422)
    return f


def _stat_rows(a: Analysis, kind: str) -> list[dict[str, Any]]:
    """Zone/line definitions of this analysis, from its own start-of-run snapshot."""
    used = a.zones_used if kind == "zone" else a.lines_used
    return [u for u in (used or []) if isinstance(u, dict) and "id" in u]


# ------------------------------------------------------------------ results file (timelines, track durations)
def read_results(path: Path, class_name: str | None) -> dict[str, Any]:
    """One streaming pass over the per-frame results file. Corrupt lines are skipped and counted."""
    st = path.stat()
    key = (str(path), st.st_mtime_ns, st.st_size, class_name)
    if key in _CACHE:
        _CACHE.move_to_end(key)
        return _CACHE[key]
    frames: list[tuple[float, int, int]] = []          # (t, detections, active tracks)
    tracks: dict[int, dict[str, Any]] = {}
    bad = 0
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
                t = float(rec["t"])
                dets = rec.get("detections") or []
                trs = rec.get("tracks") or []
            except (ValueError, KeyError, TypeError):
                bad += 1
                continue
            if class_name:
                dets = [d for d in dets if isinstance(d, dict) and d.get("class_name") == class_name]
                trs = [x for x in trs if isinstance(x, dict) and x.get("class_name") == class_name]
            frames.append((t, len(dets), len(trs)))
            for tr in trs:
                tid = tr.get("track_id")
                if not isinstance(tid, int):
                    continue
                rec_t = tracks.setdefault(tid, {"first": t, "last": t, "class": tr.get("class_name", "object"), "frames": 0})
                rec_t["last"] = max(rec_t["last"], t)
                rec_t["first"] = min(rec_t["first"], t)
                rec_t["frames"] += 1
    out = {"frames": frames, "tracks": tracks, "bad_lines": bad}
    _CACHE[key] = out
    while len(_CACHE) > _CACHE_SIZE:
        _CACHE.popitem(last=False)
    return out


def _bucket_size(duration: float, requested: float | None) -> float:
    if requested is not None:
        if not 0.5 <= requested <= 3600:
            raise ServiceError("bucket_s must be between 0.5 and 3600 seconds.", 422)
        return requested
    for b in (1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 1800, 3600):
        if duration / b <= 60:
            return float(b)
    return 3600.0


def _fmt_t(s: float) -> str:
    s = int(round(s))
    return f"{s // 60}:{s % 60:02d}"


# ------------------------------------------------------------------ per-analysis pieces
def _zone_rows(a: Analysis, f: Filters) -> tuple[list[dict], bool]:
    """Returns rows and whether per-class numbers are derived from capped stored events."""
    events = [e for e in (a.zone_events or []) if isinstance(e, dict)]
    truncated = (a.zone_event_count or 0) > len(events)
    by_zone_cls: dict[Any, dict[str, Counter]] = defaultdict(lambda: {"enter": Counter(), "exit": Counter()})
    for e in events:
        if e.get("type") in ("enter", "exit"):
            by_zone_cls[e.get("zone_id")][e["type"]][e.get("class_name", "object")] += 1
    rows = []
    stats = a.zone_stats or {}
    for z in _stat_rows(a, "zone"):
        if not f.source_ok("zone", z["id"]) or (f.source_filter and f.zone_id is None):
            continue
        s = stats.get(str(z["id"])) or {}
        ev = by_zone_cls.get(z["id"], {"enter": Counter(), "exit": Counter()})
        entries, exits, peak = int(s.get("entries", 0) or 0), int(s.get("exits", 0) or 0), s.get("max_occupancy")
        classes = set(ev["enter"]) | set(ev["exit"]) | set((s.get("entries_by_class") or {}))
        stat_entries = s.get("entries_by_class") or {}
        by_class = {c: {"entries": ev["enter"].get(c, 0) if truncated else stat_entries.get(c, ev["enter"].get(c, 0)), "exits": ev["exit"].get(c, 0)}
                    for c in sorted(classes)}
        if f.class_name:                       # class view: derived from stored events; occupancy is not per-class
            entries, exits, peak = ev["enter"].get(f.class_name, 0), ev["exit"].get(f.class_name, 0), None
            by_class = {c: v for c, v in by_class.items() if c == f.class_name}
        rows.append({"analysis_id": a.id, "zone_id": z["id"], "name": z.get("name", f"Zone {z['id']}"), "entries": entries, "exits": exits,
                     "events": entries + exits, "entry_exit_ratio": ratio(entries, exits), "peak_occupancy": peak, "by_class": by_class})
    return rows, truncated


def _line_rows(a: Analysis, f: Filters) -> tuple[list[dict], bool]:
    events = [e for e in (a.line_events or []) if isinstance(e, dict)]
    truncated = (a.line_event_count or 0) > len(events)
    stats = a.line_stats or {}
    rows = []
    for ln in _stat_rows(a, "line"):
        if not f.source_ok("line", ln["id"]) or (f.source_filter and f.line_id is None):
            continue
        s = stats.get(str(ln["id"])) or {}
        by_class = {c: {"a_to_b": int(v.get("a_to_b", 0)), "b_to_a": int(v.get("b_to_a", 0))} for c, v in (s.get("by_class") or {}).items() if isinstance(v, dict)}
        a2b, b2a = int(s.get("a_to_b", 0) or 0), int(s.get("b_to_a", 0) or 0)
        if f.class_name:
            c = by_class.get(f.class_name, {"a_to_b": 0, "b_to_a": 0})
            a2b, b2a, by_class = c["a_to_b"], c["b_to_a"], ({f.class_name: c} if c["a_to_b"] or c["b_to_a"] else {})
        rows.append({"analysis_id": a.id, "line_id": ln["id"], "name": ln.get("name", f"Line {ln['id']}"), "total": a2b + b2a, "a_to_b": a2b, "b_to_a": b2a,
                     "a_to_b_percent": pct(a2b, a2b + b2a), "by_class": by_class})
    return rows, truncated


def _merge_by_name(rows: list[dict], numeric: tuple[str, ...], peak_key: str | None = None) -> list[dict]:
    out: dict[str, dict] = {}
    for r in rows:
        t = out.get(r["name"])
        if t is None:
            t = out[r["name"]] = {**{k: v for k, v in r.items() if k not in ("analysis_id",)}, "by_class": {}}
            for k in numeric:
                t[k] = 0
            if peak_key:
                t[peak_key] = None
        for k in numeric:
            t[k] += r[k]
        if peak_key and r.get(peak_key) is not None:
            t[peak_key] = max(t[peak_key] or 0, r[peak_key])
        for c, v in r["by_class"].items():
            d = t["by_class"].setdefault(c, {k: 0 for k in v})
            for k, n in v.items():
                d[k] += n
    for t in out.values():
        if "entries" in numeric:
            t["events"] = t["entries"] + t["exits"]
            t["entry_exit_ratio"] = ratio(t["entries"], t["exits"])
        if "a_to_b" in numeric:
            t["a_to_b_percent"] = pct(t["a_to_b"], t["total"])
    return sorted(out.values(), key=lambda r: (-(r.get("events", r.get("total", 0))), r["name"]))


def _alert_filter_conds(scope_ids: list[int], f: Filters):
    conds = [Alert.analysis_id.in_(scope_ids)]
    if f.severity:
        conds.append(Alert.severity == f.severity)
    if f.status in ("new", "acknowledged", "resolved"):
        conds.append(Alert.status == f.status)
    if f.class_name:
        conds.append(Alert.class_name == f.class_name)
    if f.source_filter:
        parts = []
        if f.zone_id is not None:
            parts.append((Alert.source_type == "zone") & (Alert.source_ref_id == f.zone_id))
        if f.line_id is not None:
            parts.append((Alert.source_type == "line") & (Alert.source_ref_id == f.line_id))
        conds.append(parts[0] if len(parts) == 1 else parts[0] | parts[1])
    return conds


def _delays(pairs: list[tuple[datetime, datetime]]) -> dict[str, Any]:
    secs = sorted(max(0.0, (b - a).total_seconds()) for a, b in pairs)
    if not secs:
        return {"count": 0, "mean_s": None, "median_s": None, "max_s": None}
    return {"count": len(secs), "mean_s": round(statistics.fmean(secs), 1), "median_s": round(statistics.median(secs), 1), "max_s": round(secs[-1], 1)}


def alert_metrics(db: Session, scope_ids: list[int], f: Filters, names: dict[int, str] | None = None) -> dict[str, Any]:
    if not scope_ids:
        return _empty_alerts()
    rows = list(db.scalars(select(Alert).where(*_alert_filter_conds(scope_ids, f))))
    by_status, by_sev, by_type, by_class = Counter(), Counter(), Counter(), Counter()
    by_zone, by_line = Counter(), Counter()
    ack, res = [], []
    for a in rows:
        by_status[a.status] += 1
        by_sev[a.severity] += 1
        by_type[a.alert_type] += 1
        by_class[a.class_name] += 1
        (by_zone if a.source_type == "zone" else by_line)[a.source_name or f"{a.source_type} {a.source_ref_id}"] += 1
        if a.acknowledged_at and a.created_at:
            ack.append((_naive(a.created_at), _naive(a.acknowledged_at)))
        if a.resolved_at and a.created_at:
            res.append((_naive(a.created_at), _naive(a.resolved_at)))
    total = len(rows)
    return {
        "total": total,
        "by_status": {s: by_status.get(s, 0) for s in ("new", "acknowledged", "resolved")},
        "by_severity": {s: by_sev.get(s, 0) for s in SEVERITIES},
        "by_type": _ranked(by_type, total), "by_zone": _ranked(by_zone, total), "by_line": _ranked(by_line, total), "by_class": _ranked(by_class, total),
        "response": {"basis": "wall-clock time between an alert being generated and an operator action",
                     "time_to_acknowledge": _delays(ack), "time_to_resolve": _delays(res)},
    }


def _naive(d: datetime) -> datetime:
    return d.replace(tzinfo=None) if d.tzinfo else d


def _empty_alerts() -> dict[str, Any]:
    return {"total": 0, "by_status": {"new": 0, "acknowledged": 0, "resolved": 0}, "by_severity": {s: 0 for s in SEVERITIES}, "by_type": [], "by_zone": [], "by_line": [],
            "by_class": [], "response": {"basis": "wall-clock time between an alert being generated and an operator action",
                                          "time_to_acknowledge": _delays([]), "time_to_resolve": _delays([])}}


def incident_metrics(db: Session, scope_ids: list[int], f: Filters) -> dict[str, Any]:
    empty = {"total": 0, "by_status": {"open": 0, "acknowledged": 0, "resolved": 0}, "by_severity": {s: 0 for s in SEVERITIES}, "alerts_per_incident": {"mean": None, "max": None},
             "duration": {"basis": "wall-clock time from incident creation to resolution", "resolved_count": 0, "mean_s": None, "median_s": None, "max_s": None},
             "video_span": {"basis": "video time from the first to the latest alert of the incident", "mean_s": None, "max_s": None}, "by_zone": [], "by_line": [], "items": []}
    if not scope_ids:
        return empty
    incs = list(db.scalars(select(Incident).where(Incident.analysis_id.in_(scope_ids)).order_by(Incident.id)))
    kept = []
    for i in incs:
        alerts = [a for a in i.alerts if (not f.class_name or a.class_name == f.class_name) and f.source_ok(a.source_type, a.source_ref_id)]
        if (f.class_name or f.source_filter) and not alerts:
            continue
        if f.severity and i.severity != f.severity:
            continue
        if f.status in ("open", "acknowledged", "resolved") and i.status != f.status:
            continue
        kept.append((i, alerts))
    if not kept:
        return empty
    by_status, by_sev, zones, lines = Counter(), Counter(), Counter(), Counter()
    durations, spans, counts, items = [], [], [], []
    for i, alerts in kept:
        by_status[i.status] += 1
        by_sev[i.severity] += 1
        counts.append(len(i.alerts))
        for name in {a.source_name for a in alerts if a.source_type == "zone"}:
            zones[name] += 1
        for name in {a.source_name for a in alerts if a.source_type == "line"}:
            lines[name] += 1
        if i.resolved_at and i.created_at:
            durations.append((_naive(i.created_at), _naive(i.resolved_at)))
        if i.alerts:
            ts = [a.timestamp_s for a in i.alerts]
            spans.append(max(ts) - min(ts))
        items.append({"id": i.id, "analysis_id": i.analysis_id, "title": i.title, "severity": i.severity, "status": i.status, "alert_count": len(i.alerts),
                      "start_s": min((a.timestamp_s for a in i.alerts), default=None), "end_s": max((a.timestamp_s for a in i.alerts), default=None)})
    d = _delays(durations)
    return {"total": len(kept), "by_status": {s: by_status.get(s, 0) for s in ("open", "acknowledged", "resolved")}, "by_severity": {s: by_sev.get(s, 0) for s in SEVERITIES},
            "alerts_per_incident": {"mean": round(statistics.fmean(counts), 1), "max": max(counts)},
            "duration": {"basis": "wall-clock time from incident creation to resolution", "resolved_count": d["count"], "mean_s": d["mean_s"], "median_s": d["median_s"], "max_s": d["max_s"]},
            "video_span": {"basis": "video time from the first to the latest alert of the incident", "mean_s": round(statistics.fmean(spans), 1) if spans else None, "max_s": round(max(spans), 1) if spans else None},
            "by_zone": _ranked(zones), "by_line": _ranked(lines), "items": items}


# ------------------------------------------------------------------ scope
def resolve_scope(db: Session, f: Filters) -> list[Analysis]:
    stmt = select(Analysis).where(Analysis.status.in_(FINISHED))
    if f.analysis_id is not None:
        stmt = stmt.where(Analysis.id == f.analysis_id)
    elif f.camera_id is not None:
        stmt = stmt.where(Analysis.camera_id == f.camera_id)
    else:
        stmt = stmt.where(Analysis.camera_id.is_(None))         # recorded-video analyses; live sessions need a camera filter
    if f.video_id is not None:
        stmt = stmt.where(Analysis.video_id == f.video_id)
    if f.created_from:
        stmt = stmt.where(Analysis.created_at >= f.created_from)
    if f.created_to:
        stmt = stmt.where(Analysis.created_at <= f.created_to)
    return list(db.scalars(stmt.order_by(Analysis.id)))


# ------------------------------------------------------------------ main entry
def compute(db: Session, settings: Settings, f: Filters, bucket_s: float | None = None) -> dict[str, Any]:
    f = validate_filters(f)
    if bucket_s is not None and not 0.5 <= bucket_s <= 3600:       # validated here so a bad value is a 422, never swallowed below
        raise ServiceError("bucket_s must be between 0.5 and 3600 seconds.", 422)
    if f.analysis_id is not None and db.get(Analysis, f.analysis_id) is None:
        raise ServiceError("Analysis not found.", 404)
    scope = resolve_scope(db, f)
    ids = [a.id for a in scope]
    single = scope[0] if len(scope) == 1 else None
    notes: list[str] = []

    # detections
    cls = f.class_name
    det_counter: Counter = Counter()
    for a in scope:
        for k, v in (a.counts or {}).items():
            det_counter[k] += int(v or 0)
    total_det_all = sum(det_counter.values())
    det_total = det_counter.get(cls, 0) if cls else total_det_all
    frames = sum(a.processed_frames or 0 for a in scope)
    detections = {"total": det_total, "frames_processed": frames, "per_frame_avg": round(det_total / frames, 2) if frames else None,
                  "max_in_frame": max((a.max_in_frame or 0 for a in scope), default=0) if not cls else None,
                  "frames_with_detections": sum(a.frames_with_detections or 0 for a in scope) if not cls else None,
                  "by_class": _ranked({cls: det_total} if cls else dict(det_counter), total_det_all if not cls else det_total) if det_total else [],
                  "note": "Per-frame detections summed over frames; the same object is counted once per frame. Use unique tracks for objects."}

    # tracking
    trk_counter: Counter = Counter()
    for a in scope:
        for k, v in (a.track_counts or {}).items():
            trk_counter[k] += int(v or 0)
    trk_total_all = sum(trk_counter.values())
    trk_total = trk_counter.get(cls, 0) if cls else trk_total_all
    tracking = {"analyses_with_tracking": sum(1 for a in scope if a.tracking_enabled), "total_unique": trk_total,
                "by_class": _ranked({cls: trk_total} if cls else dict(trk_counter), trk_total_all if not cls else trk_total) if trk_total else [],
                "detail_available": False, "avg_duration_s": None, "longest_track": None, "avg_active_per_frame": None, "max_active": None,
                "note": "Unique tracks are counted per analysis and summed; tracks can fragment (occlusion, missed detections), so this can overstate the real number of people."}
    if len(scope) > 1:
        notes.append("Track durations and per-frame activity are available when a single analysis is selected.")

    # zones / lines
    zone_rows: list[dict] = []
    line_rows: list[dict] = []
    ztrunc = ltrunc = False
    for a in scope:
        r, t = _zone_rows(a, f)
        zone_rows += r
        ztrunc |= t
        r, t = _line_rows(a, f)
        line_rows += r
        ltrunc |= t
    zones = _merge_by_name(zone_rows, ("entries", "exits"), "peak_occupancy")
    lines_ = _merge_by_name(line_rows, ("total", "a_to_b", "b_to_a"))
    a2b, b2a = sum(r["a_to_b"] for r in lines_), sum(r["b_to_a"] for r in lines_)
    zone_block = {"rows": zones, "total_entries": sum(r["entries"] for r in zones), "total_exits": sum(r["exits"] for r in zones),
                  "per_class_from_stored_events": ztrunc or bool(cls),
                  "note": "Per-class zone numbers come from stored events (capped per analysis)." if (ztrunc or cls) else None}
    line_block = {"rows": lines_, "total": a2b + b2a, "a_to_b": a2b, "b_to_a": b2a, "a_to_b_percent": pct(a2b, a2b + b2a),
                  "by_class": _ranked(_sum_class(lines_)), "note": "Line crossings are counted by the tracker, so they depend on track continuity." if (a2b + b2a) else None}

    # timeline + track detail (single analysis only)
    timeline = None
    results_info = {"available": False, "bad_lines": 0}
    if single is not None:
        try:
            path = analysis_service.analysis_results_path(single, settings)
            data = read_results(path, cls)
            results_info = {"available": True, "bad_lines": data["bad_lines"]}
            timeline = _build_timeline(db, single, f, data, bucket_s)
            if single.tracking_enabled and data["tracks"]:
                durs = [(t["last"] - t["first"], tid, t["class"]) for tid, t in data["tracks"].items()]
                longest = max(durs)
                tracking.update(detail_available=True, avg_duration_s=round(statistics.fmean(d[0] for d in durs), 2),
                                longest_track={"track_id": longest[1], "class_name": longest[2], "duration_s": round(longest[0], 2)},
                                avg_active_per_frame=round(statistics.fmean(fr[2] for fr in data["frames"]), 2) if data["frames"] else None,
                                max_active=max((fr[2] for fr in data["frames"]), default=None),
                                duration_note="First-to-last time a track was seen in the video; a track can be hidden in between.")
        except ServiceError:
            notes.append("This analysis has no results file, so timelines and track durations are unavailable.")
        except OSError:
            notes.append("The results file could not be read, so timelines and track durations are unavailable.")
        if results_info["bad_lines"]:
            notes.append(f"{results_info['bad_lines']} unreadable line(s) in the results file were skipped.")

    alerts = alert_metrics(db, ids, f)
    incidents = incident_metrics(db, ids, f)
    performance = _performance(scope)
    if f.source_filter:
        notes.append("Zone/line filter narrows zone, line, alert and incident metrics; detections and tracks are not tied to a zone or line and are unchanged.")
    if ztrunc or ltrunc:
        notes.append("Some analyses produced more events than the database stores; totals are exact, per-class and timeline views use the stored events.")

    kpis = {"analyses": len(scope), "detections": det_total, "unique_tracks": trk_total, "zone_events": zone_block["total_entries"] + zone_block["total_exits"],
            "line_crossings": line_block["total"], "alerts": alerts["total"], "incidents": incidents["total"]}
    result = {"scope": {"analysis_ids": ids, "count": len(scope), "single_analysis_id": single.id if single else None, "filters": f.public(),
                        "time_basis": {"timelines": "video time", "period_filters": "analysis creation time", "operator_response": "wall-clock"}},
              "kpis": kpis, "detections": detections, "tracking": tracking, "zones": zone_block, "lines": line_block, "alerts": alerts, "incidents": incidents,
              "performance": performance, "timeline": timeline, "results_file": results_info, "notes": notes}
    from app.services.analytics_insights import build_insights, limitations
    result["insights"] = build_insights(result)
    result["limitations"] = limitations(result, scope)
    return result


def _sum_class(rows: list[dict]) -> dict[str, int]:
    out: Counter = Counter()
    for r in rows:
        for c, v in r["by_class"].items():
            out[c] += v.get("a_to_b", 0) + v.get("b_to_a", 0)
    return dict(out)


def _performance(scope: list[Analysis]) -> dict[str, Any]:
    rows = []
    for a in scope:
        v = a.video
        rows.append({"analysis_id": a.id, "video_id": a.video_id, "video_name": v.original_name if v else None, "status": a.status, "created_at": _iso(a.created_at),
                     "fps": a.fps, "elapsed_s": a.elapsed_s, "processed_frames": a.processed_frames, "total_frames": a.total_frames,
                     "video_duration_s": v.duration_s if v else None, "resolution": f"{v.width}x{v.height}" if v else None,
                     "model": a.model_name, "device": a.device, "imgsz": a.imgsz, "confidence": a.confidence, "iou": a.iou, "frame_skip": a.frame_skip,
                     "tracking": bool(a.tracking_enabled), "tracker": a.tracker_name, "avg_inference_ms": a.avg_inference_ms, "avg_tracking_ms": a.avg_tracking_ms})
    proc = sum(r["processed_frames"] or 0 for r in rows)
    el = sum(r["elapsed_s"] or 0 for r in rows if r["fps"])
    pf = sum(r["processed_frames"] or 0 for r in rows if r["fps"])
    return {"rows": rows, "weighted_fps": round(pf / el, 1) if el else None, "total_processed_frames": proc,
            "total_processing_s": round(sum(r["elapsed_s"] or 0 for r in rows), 1),
            "basis": "frame-weighted: total processed frames / total processing seconds"}


def _build_timeline(db: Session, a: Analysis, f: Filters, data: dict, requested: float | None) -> dict[str, Any] | None:
    frames = data["frames"]
    if not frames:
        return None
    duration = max(max(t for t, _, _ in frames), (a.video.duration_s if a.video and a.video.duration_s else 0) or 0)
    size = _bucket_size(duration, requested)
    need = max(1, math.ceil(duration / size))
    n = min(MAX_BUCKETS, need)
    if requested is not None and need > MAX_BUCKETS:
        raise ServiceError(f"bucket_s too small for this video (max {MAX_BUCKETS} buckets).", 422)
    idx = lambda t: min(n - 1, int(t // size))
    buckets = [{"start_s": round(i * size, 3), "label": _fmt_t(i * size), "frames": 0, "detections": 0, "_trk": 0, "new_tracks": 0, "zone_entries": 0, "zone_exits": 0,
                "line_crossings": 0, "alerts": 0} for i in range(n)]
    for t, d, k in frames:
        b = buckets[idx(t)]
        b["frames"] += 1; b["detections"] += d; b["_trk"] += k
    for tr in data["tracks"].values():
        buckets[idx(tr["first"])]["new_tracks"] += 1
    for e in a.zone_events or []:
        if isinstance(e, dict) and "timestamp_s" in e and (not f.class_name or e.get("class_name") == f.class_name) and f.source_ok("zone", e.get("zone_id")) and not (f.source_filter and f.zone_id is None):
            buckets[idx(float(e["timestamp_s"]))]["zone_entries" if e.get("type") == "enter" else "zone_exits"] += 1
    for e in a.line_events or []:
        if isinstance(e, dict) and "timestamp_s" in e and (not f.class_name or e.get("class_name") == f.class_name) and f.source_ok("line", e.get("line_id")) and not (f.source_filter and f.line_id is None):
            buckets[idx(float(e["timestamp_s"]))]["line_crossings"] += 1
    for ts, in db.execute(select(Alert.timestamp_s).where(*_alert_filter_conds([a.id], f))):
        buckets[idx(ts)]["alerts"] += 1
    for b in buckets:
        b["avg_detections_per_frame"] = round(b["detections"] / b["frames"], 2) if b["frames"] else None
        b["avg_active_tracks"] = round(b.pop("_trk") / b["frames"], 2) if b["frames"] else None
        b["events"] = b["zone_entries"] + b["zone_exits"] + b["line_crossings"]
    return {"analysis_id": a.id, "basis": "video time", "bucket_s": size, "duration_s": round(duration, 2), "buckets": buckets,
            "events_from_stored_events": (a.zone_event_count or 0) > len(a.zone_events or []) or (a.line_event_count or 0) > len(a.line_events or [])}
