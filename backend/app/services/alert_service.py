"""Alert and incident management (Milestone 8): generation from stored events, lifecycle, incidents, queries.

Dependency direction: this module uses the rule engine and the models; it knows nothing about HTTP or the CV code.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.alert import ALERT_STATUSES, INCIDENT_STATUSES, Alert, AlertHistory, Incident, IncidentNote
from app.models.analysis import Analysis
from app.services.alert_rules import SEVERITIES, Severity, evaluate, events_from_analysis
from app.services.errors import ServiceError

MAX_NOTE = 2000
MAX_TITLE = 160


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ------------------------------------------------------------------ generation (idempotent)
def create_alerts(db: Session, analysis_id: int, events, floor: Severity, existing: set[str]) -> list[Alert]:
    """Turn normalised events into Alert rows through the rule engine (the one place alerts are built, for recorded
    analyses and live cameras alike). An event whose key is in `existing` is skipped. Flushes, does not commit."""
    created: list[Alert] = []
    for ev in events:
        draft = evaluate(ev, floor)
        if draft is None or ev.key in existing:
            continue
        existing.add(ev.key)
        alert = Alert(
            analysis_id=analysis_id, event_key=ev.key, source_type=ev.source, kind=ev.kind, rule_id=draft.rule_id,
            alert_type=draft.alert_type, severity=draft.severity.value, title=draft.title,
            description=draft.description, status="new", source_ref_id=ev.source_id, source_name=ev.source_name[:100],
            track_id=ev.track_id, class_name=ev.class_name[:30], direction=ev.direction, frame_index=ev.frame_index,
            timestamp_s=ev.timestamp_s, event_data=ev.data)
        alert.history.append(AlertHistory(from_status=None, to_status="new", note="Alert generated"))
        db.add(alert)
        created.append(alert)
    db.flush()
    return created


def generate_for_analysis(db: Session, analysis: Analysis, min_severity: str = "normal") -> int:
    """Create the alerts for every stored event of `analysis` that satisfies a rule. Safe to call any number of
    times: an event that already has an alert (same analysis + event key) is skipped, so nothing is duplicated.
    Returns the number of NEW alerts. Flushes but does not commit."""
    existing = set(db.scalars(select(Alert.event_key).where(Alert.analysis_id == analysis.id)))
    return len(create_alerts(db, analysis.id, events_from_analysis(analysis), Severity(min_severity), existing))


def sync_analysis(db: Session, analysis: Analysis, min_severity: str = "normal") -> int:
    """Generate alerts for an existing analysis (backfill / re-run). Committed; idempotent."""
    if analysis.status not in ("completed", "stopped"):
        raise ServiceError("Alerts are generated when an analysis finishes.", 409)
    try:
        created = generate_for_analysis(db, analysis, min_severity)
        db.commit()
    except IntegrityError:           # a concurrent run won the race: the unique key kept us duplicate-free
        db.rollback()
        created = 0
    return created


# ------------------------------------------------------------------ lookup / query
def get_alert(db: Session, alert_id: int) -> Alert:
    alert = db.get(Alert, alert_id)
    if alert is None:
        raise ServiceError("Alert not found.", 404)
    return alert


def _in(value: str | None, allowed: tuple[str, ...], name: str) -> str | None:
    if value is None or value == "":
        return None
    value = value.lower()
    if value not in allowed:
        raise ServiceError(f"Invalid {name}: '{value}'. Allowed: {', '.join(allowed)}.", 422)
    return value


def list_alerts(db: Session, *, severity=None, status=None, alert_type=None, zone_id=None, line_id=None,
                class_name=None, analysis_id=None, incident_id=None, created_from=None, created_to=None,
                camera_id=None, scope=None, sort: str = "newest", limit: int = 50, offset: int = 0) -> tuple[list[Alert], int]:
    conds = []
    if (s := _in(severity, SEVERITIES, "severity")):
        conds.append(Alert.severity == s)
    if (s := _in(status, ALERT_STATUSES, "status")):
        conds.append(Alert.status == s)
    if alert_type:
        conds.append(Alert.alert_type == alert_type)
    if zone_id is not None:
        conds.append((Alert.source_type == "zone") & (Alert.source_ref_id == zone_id))
    if line_id is not None:
        conds.append((Alert.source_type == "line") & (Alert.source_ref_id == line_id))
    if class_name:
        conds.append(Alert.class_name == class_name.lower())
    if analysis_id is not None:
        conds.append(Alert.analysis_id == analysis_id)
    if incident_id is not None:
        conds.append(Alert.incident_id == incident_id)
    if camera_id is not None:             # Milestone 10: alerts raised by one live camera
        conds.append(Alert.analysis_id.in_(select(Analysis.id).where(Analysis.camera_id == camera_id)))
    if scope is not None:
        if scope not in ("live", "recorded"):
            raise ServiceError("Invalid scope. Allowed: live, recorded.", 422)
        conds.append(Alert.analysis_id.in_(select(Analysis.id).where(
            Analysis.camera_id.is_not(None) if scope == "live" else Analysis.camera_id.is_(None))))
    if created_from is not None:
        conds.append(Alert.created_at >= created_from)
    if created_to is not None:
        conds.append(Alert.created_at <= created_to)
    if sort not in ("newest", "oldest", "severity", "video_time"):
        raise ServiceError("Invalid sort. Allowed: newest, oldest, severity, video_time.", 422)
    sev_rank = func.iif(Alert.severity == "critical", 2, func.iif(Alert.severity == "warning", 1, 0))
    order = {"newest": (Alert.created_at.desc(), Alert.id.desc()), "oldest": (Alert.created_at.asc(), Alert.id.asc()),
             "severity": (sev_rank.desc(), Alert.created_at.desc(), Alert.id.desc()),
             "video_time": (Alert.analysis_id.desc(), Alert.timestamp_s.asc(), Alert.id.asc())}[sort]
    total = db.scalar(select(func.count()).select_from(Alert).where(*conds)) or 0
    rows = list(db.scalars(select(Alert).where(*conds).order_by(*order).limit(limit).offset(offset)))
    return rows, total


def alert_summary(db: Session) -> dict[str, int]:
    by_status = dict(db.execute(select(Alert.status, func.count()).group_by(Alert.status)).all())
    by_sev = dict(db.execute(select(Alert.severity, func.count()).group_by(Alert.severity)).all())
    active_by_sev = dict(db.execute(
        select(Alert.severity, func.count()).where(Alert.status != "resolved").group_by(Alert.severity)).all())
    inc = dict(db.execute(select(Incident.status, func.count()).group_by(Incident.status)).all())
    return {
        "total": sum(by_status.values()),
        "new": by_status.get("new", 0), "acknowledged": by_status.get("acknowledged", 0),
        "resolved": by_status.get("resolved", 0), "active": by_status.get("new", 0) + by_status.get("acknowledged", 0),
        "warning": by_sev.get("warning", 0), "critical": by_sev.get("critical", 0), "normal": by_sev.get("normal", 0),
        "active_warning": active_by_sev.get("warning", 0), "active_critical": active_by_sev.get("critical", 0),
        "open_incidents": inc.get("open", 0) + inc.get("acknowledged", 0),
        "incidents_total": sum(inc.values()),
    }


def alert_types(db: Session) -> list[str]:
    return list(db.scalars(select(Alert.alert_type).distinct().order_by(Alert.alert_type)))


# ------------------------------------------------------------------ lifecycle
_ALLOWED = {"acknowledge": ({"new"}, "acknowledged"), "resolve": ({"new", "acknowledged"}, "resolved"),
            "reopen": ({"resolved"}, "new")}


def _clean_note(note: str | None, limit: int = 300) -> str | None:
    note = (note or "").strip()
    if len(note) > limit:
        raise ServiceError(f"Note is too long (max {limit} characters).", 422)
    return note or None


def transition(db: Session, alert: Alert, action: str, note: str | None = None, *, commit: bool = True) -> Alert:
    allowed_from, target = _ALLOWED[action]
    if alert.status not in allowed_from:
        raise ServiceError(f"Cannot {action} an alert that is {alert.status}.", 409)
    now, prev = _now(), alert.status
    alert.status = target
    if target == "acknowledged":
        alert.acknowledged_at = now
    elif target == "resolved":
        alert.resolved_at = now
    else:                                  # reopen: back to new; history keeps the earlier times
        alert.acknowledged_at = alert.resolved_at = None
    alert.history.append(AlertHistory(from_status=prev, to_status=target, at=now, note=_clean_note(note)))
    if alert.incident_id is not None:
        refresh_incident_severity(db, alert.incident)
    if commit:
        db.commit()
        db.refresh(alert)
    return alert


# ------------------------------------------------------------------ incidents
def get_incident(db: Session, incident_id: int) -> Incident:
    inc = db.get(Incident, incident_id)
    if inc is None:
        raise ServiceError("Incident not found.", 404)
    return inc


def refresh_incident_severity(db: Session, incident: Incident) -> None:
    sev = max((Severity(a.severity) for a in incident.alerts), key=lambda s: s.rank, default=Severity.NORMAL)
    incident.severity = sev.value


def create_incident(db: Session, alert_ids: list[int], title: str | None, max_alerts: int, note: str | None = None) -> Incident:
    ids = list(dict.fromkeys(alert_ids))
    if not ids:
        raise ServiceError("An incident needs at least one alert.", 422)
    if len(ids) > max_alerts:
        raise ServiceError(f"An incident can group at most {max_alerts} alerts.", 422)
    alerts = list(db.scalars(select(Alert).where(Alert.id.in_(ids))))
    if len(alerts) != len(ids):
        missing = sorted(set(ids) - {a.id for a in alerts})
        raise ServiceError(f"Alert(s) not found: {missing}.", 404)
    if len({a.analysis_id for a in alerts}) != 1:
        raise ServiceError("All alerts of an incident must come from the same analysis.", 422)
    taken = [a.id for a in alerts if a.incident_id is not None]
    if taken:
        raise ServiceError(f"Alert(s) already belong to an incident: {taken}.", 409)
    title = (title or "").strip()
    if len(title) > MAX_TITLE:
        raise ServiceError(f"Title is too long (max {MAX_TITLE} characters).", 422)
    alerts.sort(key=lambda a: (a.timestamp_s, a.id))
    if not title:
        names = sorted({a.source_name for a in alerts if a.source_name})
        title = f"{len(alerts)} alert{'s' if len(alerts) != 1 else ''}" + (f" · {', '.join(names)[:100]}" if names else "")
    inc = Incident(analysis_id=alerts[0].analysis_id, title=title, status="open")
    inc.alerts = alerts
    refresh_incident_severity(db, inc)
    if (n := _clean_note(note, MAX_NOTE)):
        inc.notes.append(IncidentNote(text=n))
    db.add(inc)
    db.commit()
    db.refresh(inc)
    return inc


def list_incidents(db: Session, *, status=None, severity=None, analysis_id=None, limit=50, offset=0):
    conds = []
    if (s := _in(status, INCIDENT_STATUSES, "status")):
        conds.append(Incident.status == s)
    if (s := _in(severity, SEVERITIES, "severity")):
        conds.append(Incident.severity == s)
    if analysis_id is not None:
        conds.append(Incident.analysis_id == analysis_id)
    total = db.scalar(select(func.count()).select_from(Incident).where(*conds)) or 0
    rows = list(db.scalars(select(Incident).where(*conds).order_by(Incident.created_at.desc(), Incident.id.desc())
                           .limit(limit).offset(offset)))
    return rows, total


def incident_action(db: Session, incident: Incident, action: str) -> Incident:
    """acknowledge | resolve | reopen. Resolving also resolves the member alerts that are still active, so an
    incident can never be 'resolved' while it contains unresolved work; each alert gets its own history entry."""
    rules = {"acknowledge": ({"open"}, "acknowledged"), "resolve": ({"open", "acknowledged"}, "resolved"),
             "reopen": ({"resolved"}, "open")}
    if action not in rules:
        raise ServiceError("Unknown incident action.", 422)
    allowed_from, target = rules[action]
    if incident.status not in allowed_from:
        raise ServiceError(f"Cannot {action} an incident that is {incident.status}.", 409)
    now = _now()
    incident.status = target
    if target == "acknowledged":
        incident.acknowledged_at = now
    elif target == "resolved":
        incident.resolved_at = now
        for a in incident.alerts:
            if a.status != "resolved":
                transition(db, a, "resolve", "Resolved with incident", commit=False)
    else:
        incident.acknowledged_at = incident.resolved_at = None
    db.commit()
    db.refresh(incident)
    return incident


def add_note(db: Session, incident: Incident, text: str) -> IncidentNote:
    text = (text or "").strip()
    if not text:
        raise ServiceError("A note cannot be empty.", 422)
    if len(text) > MAX_NOTE:
        raise ServiceError(f"A note is at most {MAX_NOTE} characters.", 422)
    note = IncidentNote(text=text)
    incident.notes.append(note)
    incident.updated_at = _now()
    db.commit()
    db.refresh(note)
    return note


# ------------------------------------------------------------------ serialisation
def _iso(d: datetime | None) -> str | None:
    if d is None:
        return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=timezone.utc)
    return d.isoformat()


def alert_to_dict(a: Alert, *, detail: bool = False) -> dict[str, Any]:
    out = {
        "id": a.id, "analysis_id": a.analysis_id, "video_id": a.analysis.video_id if a.analysis else None,
        "event_key": a.event_key, "source_type": a.source_type, "kind": a.kind, "rule_id": a.rule_id,
        "alert_type": a.alert_type, "severity": a.severity, "title": a.title, "description": a.description,
        "status": a.status, "zone_id": a.source_ref_id if a.source_type == "zone" else None,
        "line_id": a.source_ref_id if a.source_type == "line" else None, "source_name": a.source_name,
        "track_id": a.track_id, "class_name": a.class_name, "direction": a.direction,
        "frame_index": a.frame_index, "timestamp_s": a.timestamp_s, "incident_id": a.incident_id,
        "created_at": _iso(a.created_at), "acknowledged_at": _iso(a.acknowledged_at), "resolved_at": _iso(a.resolved_at),
    }
    cam = a.analysis.camera if a.analysis else None
    out.update({"camera_id": cam.id if cam else None, "camera_name": cam.name if cam else None,
                "camera_location": " · ".join(p for p in (cam.location, cam.building, cam.gate, cam.floor) if p) if cam else None})
    if detail:
        out["history"] = [{"from_status": h.from_status, "to_status": h.to_status, "at": _iso(h.at), "note": h.note}
                          for h in a.history]
        out["event_data"] = a.event_data or {}
        out["incident"] = ({"id": a.incident.id, "title": a.incident.title, "status": a.incident.status,
                            "severity": a.incident.severity} if a.incident else None)
    return out


def incident_to_dict(i: Incident, *, detail: bool = False) -> dict[str, Any]:
    alerts = i.alerts
    latest = max(alerts, key=lambda a: (a.timestamp_s, a.id), default=None)
    sources = sorted({(a.source_type, a.source_ref_id, a.source_name) for a in alerts}, key=lambda s: (s[0], str(s[1])))
    out = {
        "id": i.id, "analysis_id": i.analysis_id, "video_id": i.analysis.video_id if i.analysis else None,
        "title": i.title, "severity": i.severity, "status": i.status, "alert_count": len(alerts),
        "start_timestamp_s": min((a.timestamp_s for a in alerts), default=None),
        "latest_timestamp_s": latest.timestamp_s if latest else None,
        "latest_alert": ({"id": latest.id, "title": latest.title, "description": latest.description} if latest else None),
        "zones": [{"id": s[1], "name": s[2]} for s in sources if s[0] == "zone"],
        "lines": [{"id": s[1], "name": s[2]} for s in sources if s[0] == "line"],
        "created_at": _iso(i.created_at), "updated_at": _iso(i.updated_at),
        "acknowledged_at": _iso(i.acknowledged_at), "resolved_at": _iso(i.resolved_at),
        "note_count": len(i.notes),
    }
    if detail:
        out["alerts"] = [alert_to_dict(a) for a in alerts]
        out["notes"] = [{"id": n.id, "text": n.text, "created_at": _iso(n.created_at)} for n in i.notes]
    return out
