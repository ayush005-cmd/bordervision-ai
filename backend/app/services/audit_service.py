"""Audit trail (Milestone 12). Append-only: nothing here updates or deletes a row."""
from __future__ import annotations

import logging
import re
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.logging import log_event
from app.models.user import AuditLog, User

logger = logging.getLogger("app.audit")
_SECRET_KEYS = re.compile(r"pass|secret|token|authorization|cookie|credential|auth_user|api[-_]?key", re.I)
_URL_USERINFO = re.compile(r"(\w+://)[^/\s:@]+:[^/\s]*@")


def clean_detail(value: Any, depth: int = 0) -> Any:
    """Copy of `value` that is safe to store: secrets are masked, URLs lose their user:password part, text is length-limited."""
    if depth > 4:
        return "…"
    if isinstance(value, dict):
        return {str(k)[:40]: ("[hidden]" if _SECRET_KEYS.search(str(k)) else clean_detail(v, depth + 1)) for k, v in list(value.items())[:30]}
    if isinstance(value, (list, tuple, set)):
        return [clean_detail(v, depth + 1) for v in list(value)[:30]]
    if isinstance(value, str):
        return _URL_USERINFO.sub(r"\1", value)[:300]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return str(value)[:100]


def record(db: Session, *, action: str, actor: User | None = None, target_type: str = "", target_id: Any = "",
           outcome: str = "success", detail: dict | None = None, ip: str | None = None, request_id: str | None = None,
           actor_username: str | None = None) -> AuditLog | None:
    """Write one audit row (in its own commit). A failure to audit is logged loudly but never turns a finished operation into an error."""
    try:
        row = AuditLog(
            actor_id=actor.id if actor else None, actor_username=(actor.username if actor else (actor_username or ""))[:64],
            actor_role=actor.role if actor else "", action=action[:60], target_type=target_type[:30], target_id=str(target_id)[:40],
            outcome=outcome, detail=clean_detail(detail or {}), ip=(ip or None) and ip[:64], request_id=request_id)
        db.add(row)
        db.commit()
        log_event(logger, logging.INFO if outcome == "success" else logging.WARNING, "audit", action=action, outcome=outcome,
                  actor=row.actor_username or "-", target=f"{target_type}:{target_id}" if target_type else "-")
        return row
    except Exception:
        db.rollback()
        logger.error("AUDIT WRITE FAILED for %s", action, exc_info=True)
        return None


def to_dict(a: AuditLog) -> dict:
    return {"id": a.id, "ts": a.ts.isoformat() if a.ts else None, "actor_id": a.actor_id, "actor": a.actor_username, "role": a.actor_role,
            "action": a.action, "target_type": a.target_type, "target_id": a.target_id, "outcome": a.outcome, "detail": a.detail or {},
            "ip": a.ip, "request_id": a.request_id}


def list_entries(db: Session, *, action: str | None = None, actor: str | None = None, outcome: str | None = None,
                 target_type: str | None = None, limit: int = 50, offset: int = 0) -> tuple[list[AuditLog], int]:
    q = select(AuditLog)
    if action:
        q = q.where(AuditLog.action.startswith(action)) if action.endswith(".") else q.where(AuditLog.action == action)
    if actor:
        q = q.where(AuditLog.actor_username == actor.lower())
    if outcome:
        q = q.where(AuditLog.outcome == outcome)
    if target_type:
        q = q.where(AuditLog.target_type == target_type)
    total = db.scalar(select(func.count()).select_from(q.subquery())) or 0
    rows = db.scalars(q.order_by(AuditLog.id.desc()).limit(limit).offset(offset)).all()
    return list(rows), total


def action_names(db: Session) -> list[str]:
    return list(db.scalars(select(AuditLog.action).distinct().order_by(AuditLog.action)).all())
