"""Cross-camera Related Activity (Milestone 10).

This is CORRELATION, not identity. Two alerts on two different cameras are reported as possibly related only when ALL of
these hold, and each result lists exactly which signals matched:

  * the operator linked the two cameras (a `camera_links` row) - no link, no correlation;
  * the alerts were raised within that link's time window of each other (alert time = wall clock when the alert was
    created, within a fraction of a second of the event);
  * the detected object class is the same (person/vehicle ...).

Nothing here recognises a person: a track id belongs to one camera and means nothing on another, so the wording is
"Related Activity" / "Possible related event" and never "same person".
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.alert import Alert
from app.models.analysis import Analysis
from app.models.camera import Camera, CameraLink
from app.services import alert_service
from app.services.errors import ServiceError

DISCLAIMER = ("Correlation based on linked cameras, time proximity and object class. It does not confirm that the same "
              "individual or object appears on both cameras.")


def _aware(d: datetime) -> datetime:
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def _links_of(db: Session, camera_id: int) -> dict[int, CameraLink]:
    rows = db.scalars(select(CameraLink).where((CameraLink.camera_a_id == camera_id) | (CameraLink.camera_b_id == camera_id)))
    return {(l.camera_b_id if l.camera_a_id == camera_id else l.camera_a_id): l for l in rows}


def _basis(link: CameraLink, gap: float, cls: str, a_name: str, b_name: str) -> list[str]:
    label = f" ({link.label})" if link.label else ""
    return [f"Cameras {a_name} and {b_name} are linked{label}", f"Alerts {abs(gap):.1f} s apart, within the {link.max_gap_s:g} s window",
            f"Same object class: {cls}"]


def _entry(alert: Alert, gap: float, basis: list[str]) -> dict[str, Any]:
    return {"alert": alert_service.alert_to_dict(alert), "gap_s": round(gap, 2), "basis": basis}


def related_for_alert(db: Session, alert_id: int, limit: int = 20) -> dict[str, Any]:
    alert = alert_service.get_alert(db, alert_id)
    cam = alert.analysis.camera if alert.analysis else None
    out: dict[str, Any] = {"alert_id": alert.id, "camera_id": cam.id if cam else None, "related": [], "disclaimer": DISCLAIMER}
    if cam is None:
        out["note"] = "Related Activity applies to alerts raised by live cameras."
        return out
    links = _links_of(db, cam.id)
    if not links:
        out["note"] = "This camera is not linked to another camera, so no related activity is evaluated."
        return out
    t0 = _aware(alert.created_at)
    found: list[dict] = []
    for other_id, link in links.items():
        other = db.get(Camera, other_id)
        lo, hi = t0 - timedelta(seconds=link.max_gap_s), t0 + timedelta(seconds=link.max_gap_s)
        cands = db.scalars(select(Alert).where(
            Alert.analysis_id.in_(select(Analysis.id).where(Analysis.camera_id == other_id)),
            Alert.class_name == alert.class_name, Alert.created_at >= lo, Alert.created_at <= hi).order_by(Alert.created_at).limit(200))
        for c in cands:
            gap = (_aware(c.created_at) - t0).total_seconds()
            found.append(_entry(c, gap, _basis(link, gap, alert.class_name, cam.name, other.name if other else str(other_id))))
    found.sort(key=lambda e: abs(e["gap_s"]))
    out["related"] = found[:limit]
    out["note"] = None if found else "No alert of the same class on a linked camera within the time window."
    return out


def recent_related(db: Session, minutes: int = 15, camera_id: int | None = None, limit: int = 30) -> dict[str, Any]:
    """Pairs of recent alerts on linked cameras that satisfy every signal above (newest first)."""
    if not 1 <= minutes <= 1440:
        raise ServiceError("minutes must be between 1 and 1440.", 422)
    since = datetime.now(timezone.utc) - timedelta(minutes=minutes)
    links = list(db.scalars(select(CameraLink)))
    if camera_id is not None:
        links = [l for l in links if camera_id in (l.camera_a_id, l.camera_b_id)]
    names = {c.id: c.name for c in db.scalars(select(Camera))}
    pairs: list[dict[str, Any]] = []
    for link in links:
        def recent(cid: int) -> list[Alert]:
            return list(db.scalars(select(Alert).where(
                Alert.analysis_id.in_(select(Analysis.id).where(Analysis.camera_id == cid)), Alert.created_at >= since)
                .order_by(Alert.created_at).limit(400)))
        a_alerts, b_alerts = recent(link.camera_a_id), recent(link.camera_b_id)
        for a in a_alerts:
            for b in b_alerts:
                if a.class_name != b.class_name:
                    continue
                gap = (_aware(b.created_at) - _aware(a.created_at)).total_seconds()
                if abs(gap) <= link.max_gap_s:
                    pairs.append({"a": alert_service.alert_to_dict(a), "b": alert_service.alert_to_dict(b), "gap_s": round(gap, 2),
                                  "link_id": link.id, "basis": _basis(link, gap, a.class_name, names.get(link.camera_a_id, "A"), names.get(link.camera_b_id, "B")),
                                  "at": max(_aware(a.created_at), _aware(b.created_at)).isoformat()})
    pairs.sort(key=lambda p: p["at"], reverse=True)
    return {"window_minutes": minutes, "pairs": pairs[:limit], "total": len(pairs), "disclaimer": DISCLAIMER}
