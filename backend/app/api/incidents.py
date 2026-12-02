"""Incident endpoints (Milestone 8): operator-created groups of alerts of one analysis."""
from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import audit
from app.core.config import Settings, get_settings
from app.database.session import get_db
from app.services import alert_service

router = APIRouter(tags=["incidents"])


class IncidentCreate(BaseModel):
    alert_ids: list[int] = Field(min_length=1, max_length=1000)
    title: str | None = Field(default=None, max_length=160)
    note: str | None = Field(default=None, max_length=2000)


class NoteCreate(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


@router.get("/incidents")
def list_incidents(status: str | None = None, severity: str | None = None, analysis_id: int | None = None,
                   limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0), db: Session = Depends(get_db)):
    rows, total = alert_service.list_incidents(db, status=status, severity=severity, analysis_id=analysis_id,
                                               limit=limit, offset=offset)
    return {"items": [alert_service.incident_to_dict(i) for i in rows], "total": total, "limit": limit, "offset": offset}


@router.post("/incidents", status_code=201)
def create_incident(body: IncidentCreate, request: Request, settings: Settings = Depends(get_settings), db: Session = Depends(get_db)):
    inc = alert_service.create_incident(db, body.alert_ids, body.title, settings.max_incident_alerts, body.note)
    audit(request, db, "incident.create", target_type="incident", target_id=inc.id, detail={"alerts": len(body.alert_ids)})
    return alert_service.incident_to_dict(inc, detail=True)


@router.get("/incidents/{incident_id}")
def get_incident(incident_id: int, db: Session = Depends(get_db)):
    return alert_service.incident_to_dict(alert_service.get_incident(db, incident_id), detail=True)


def _act(action: str):
    def handler(incident_id: int, request: Request, db: Session = Depends(get_db)):
        inc = alert_service.incident_action(db, alert_service.get_incident(db, incident_id), action)
        audit(request, db, f"incident.{action}", target_type="incident", target_id=incident_id)
        return alert_service.incident_to_dict(inc, detail=True)
    handler.__name__ = f"{action}_incident"
    return handler


for _action in ("acknowledge", "resolve", "reopen"):
    router.add_api_route(f"/incidents/{{incident_id}}/{_action}", _act(_action), methods=["POST"])


@router.post("/incidents/{incident_id}/notes", status_code=201)
def add_note(incident_id: int, body: NoteCreate, request: Request, db: Session = Depends(get_db)):
    inc = alert_service.get_incident(db, incident_id)
    n = alert_service.add_note(db, inc, body.text)
    audit(request, db, "incident.note", target_type="incident", target_id=incident_id)
    return {"id": n.id, "text": n.text, "created_at": alert_service._iso(n.created_at)}
