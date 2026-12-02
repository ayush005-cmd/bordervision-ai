"""Alert endpoints (Milestone 8). Conventions follow the other routers: thin handlers, ServiceError for failures."""
from datetime import datetime

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import audit
from app.core.config import Settings, get_settings
from app.database.session import get_db
from app.services import alert_service, analysis_service, evidence_service
from app.services.alert_rules import rules_overview

router = APIRouter(tags=["alerts"])


class TransitionBody(BaseModel):
    note: str | None = Field(default=None, max_length=300)


@router.get("/alerts")
def list_alerts(
    severity: str | None = None, status: str | None = None, alert_type: str | None = None,
    zone_id: int | None = None, line_id: int | None = None, class_name: str | None = Query(None, max_length=30),
    analysis_id: int | None = None, incident_id: int | None = None, camera_id: int | None = None,
    scope: str | None = Query(None, max_length=10),
    created_from: datetime | None = None, created_to: datetime | None = None,
    sort: str = "newest", limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    rows, total = alert_service.list_alerts(
        db, severity=severity, status=status, alert_type=alert_type, zone_id=zone_id, line_id=line_id,
        class_name=class_name, analysis_id=analysis_id, incident_id=incident_id, created_from=created_from,
        created_to=created_to, camera_id=camera_id, scope=scope, sort=sort, limit=limit, offset=offset)
    return {"items": [alert_service.alert_to_dict(a) for a in rows], "total": total, "limit": limit, "offset": offset}


@router.get("/alerts/summary")
def alert_summary(db: Session = Depends(get_db)):
    return {**alert_service.alert_summary(db), "alert_types": alert_service.alert_types(db)}


@router.get("/alerts/rules")
def alert_rules():
    """The active rules, so the UI can explain why an alert exists."""
    return {"rules": rules_overview()}


@router.get("/alerts/{alert_id}")
def get_alert(alert_id: int, settings: Settings = Depends(get_settings), db: Session = Depends(get_db)):
    alert = alert_service.get_alert(db, alert_id)
    return {**alert_service.alert_to_dict(alert, detail=True), "evidence": evidence_service.build_evidence(alert, settings)}


@router.get("/alerts/{alert_id}/snapshot")
def alert_snapshot(alert_id: int, settings: Settings = Depends(get_settings), db: Session = Depends(get_db)):
    alert = alert_service.get_alert(db, alert_id)
    return FileResponse(evidence_service.snapshot_jpeg(alert, settings), media_type="image/jpeg")


def _act(action: str):
    def handler(alert_id: int, request: Request, body: TransitionBody = TransitionBody(), db: Session = Depends(get_db)):
        alert = alert_service.transition(db, alert_service.get_alert(db, alert_id), action, body.note)
        audit(request, db, f"alert.{action}", target_type="alert", target_id=alert_id, detail={"has_note": bool(body.note)})
        return alert_service.alert_to_dict(alert, detail=True)
    handler.__name__ = f"{action}_alert"
    return handler


for _action in ("acknowledge", "resolve", "reopen"):
    router.add_api_route(f"/alerts/{{alert_id}}/{_action}", _act(_action), methods=["POST"])


@router.post("/analyses/{analysis_id}/alerts/sync")
def sync_alerts(analysis_id: int, request: Request, settings: Settings = Depends(get_settings), db: Session = Depends(get_db)):
    """Generate alerts for an existing finished analysis. Idempotent: running it again creates nothing new."""
    analysis = analysis_service.get_analysis(db, analysis_id)
    created = alert_service.sync_analysis(db, analysis, settings.alert_min_severity)
    audit(request, db, "analysis.alerts_sync", target_type="analysis", target_id=analysis_id, detail={"created": created})
    return {"analysis_id": analysis_id, "created": created}
