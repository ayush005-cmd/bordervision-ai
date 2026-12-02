"""User management, session revocation and the audit log (Milestone 12). Every route here needs the ADMIN-only permissions."""
from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import audit, current_user
from app.core import security
from app.core.config import Settings, get_settings
from app.core.rbac import ROLE_LABELS, ROLES
from app.database.session import get_db
from app.models.user import User
from app.services import audit_service, auth_service

router = APIRouter(prefix="/admin", tags=["admin"])


class CreateUserBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(max_length=64)
    role: str = Field(max_length=20)
    display_name: str | None = Field(default=None, max_length=80)
    password: str | None = Field(default=None, max_length=256, description="Omit to have a random temporary password generated.")


class UpdateUserBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    role: str | None = Field(default=None, max_length=20)
    is_active: bool | None = None
    display_name: str | None = Field(default=None, max_length=80)


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


@router.get("/users")
def list_users(response: Response, role: str | None = Query(None, max_length=20), active: bool | None = None,
               limit: int = Query(200, ge=1, le=500), db: Session = Depends(get_db)):
    _no_store(response)
    q = select(User).order_by(User.id)
    if role:
        q = q.where(User.role == role)
    if active is not None:
        q = q.where(User.is_active.is_(active))
    rows = db.scalars(q.limit(limit)).all()
    return {"items": [auth_service.user_to_dict(u) for u in rows], "roles": [{"value": r, "label": ROLE_LABELS[r]} for r in ROLES]}


@router.post("/users", status_code=201)
def create_user(body: CreateUserBody, request: Request, response: Response, db: Session = Depends(get_db), settings: Settings = Depends(get_settings),
                admin: User = Depends(current_user)):
    """Creates an account that must choose its own password at first login. A generated temporary password is returned once."""
    _no_store(response)
    generated = body.password is None
    password = security.generate_password() if generated else body.password
    user = auth_service.create_user(db, username=body.username, password=password, role=body.role, display_name=body.display_name,
                                    settings=settings, created_by=admin, must_change_password=True)
    audit(request, db, "user.create", target_type="user", target_id=user.id, detail={"username": user.username, "role": user.role,
                                                                                    "password_generated": generated})
    return {**auth_service.user_to_dict(user), **({"temporary_password": password} if generated else {})}


@router.get("/users/{user_id}")
def get_user(user_id: int, response: Response, db: Session = Depends(get_db)):
    _no_store(response)
    return auth_service.user_to_dict(auth_service.get_user(db, user_id))


@router.patch("/users/{user_id}")
def update_user(user_id: int, body: UpdateUserBody, request: Request, response: Response, db: Session = Depends(get_db),
                admin: User = Depends(current_user)):
    _no_store(response)
    user = auth_service.get_user(db, user_id)
    changes = auth_service.update_user(db, user, role=body.role, is_active=body.is_active, display_name=body.display_name, acting=admin)
    if "role" in changes:
        audit(request, db, "user.role_change", target_type="user", target_id=user.id, detail={"username": user.username, "from": changes["role"][0], "to": changes["role"][1]})
    if "is_active" in changes:
        audit(request, db, "user.activate" if changes["is_active"][1] else "user.deactivate", target_type="user", target_id=user.id,
              detail={"username": user.username})
    if "display_name" in changes:
        audit(request, db, "user.update", target_type="user", target_id=user.id, detail={"username": user.username, "fields": ["display_name"]})
    return auth_service.user_to_dict(user)


@router.post("/users/{user_id}/reset-password")
def reset_password(user_id: int, request: Request, response: Response, db: Session = Depends(get_db), settings: Settings = Depends(get_settings)):
    """Sets a new random temporary password (shown once), forces a change at next login and ends every session of the account."""
    _no_store(response)
    user = auth_service.get_user(db, user_id)
    temp = security.generate_password()
    auth_service.set_password(db, user, temp, settings, must_change=True)
    audit(request, db, "user.password_reset", target_type="user", target_id=user.id, detail={"username": user.username})
    return {"user": auth_service.user_to_dict(user), "temporary_password": temp}


@router.post("/users/{user_id}/revoke-sessions")
def revoke_sessions(user_id: int, request: Request, response: Response, db: Session = Depends(get_db)):
    _no_store(response)
    user = auth_service.get_user(db, user_id)
    n = auth_service.revoke_user_sessions(db, user.id)
    audit(request, db, "user.sessions_revoked", target_type="user", target_id=user.id, detail={"username": user.username, "sessions": n})
    return {"revoked": n}


@router.get("/sessions")
def active_sessions(response: Response, db: Session = Depends(get_db)):
    _no_store(response)
    return {"items": [auth_service.session_to_dict(s, u) for s, u in auth_service.list_sessions(db)]}


@router.get("/audit")
def audit_log(response: Response, action: str | None = Query(None, max_length=60), actor: str | None = Query(None, max_length=64),
              outcome: str | None = Query(None, pattern="^(success|denied|failure)$"), target_type: str | None = Query(None, max_length=30),
              limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0), db: Session = Depends(get_db)):
    _no_store(response)
    rows, total = audit_service.list_entries(db, action=action, actor=actor, outcome=outcome, target_type=target_type, limit=limit, offset=offset)
    return {"items": [audit_service.to_dict(a) for a in rows], "total": total, "limit": limit, "offset": offset}


@router.get("/audit/actions")
def audit_actions(db: Session = Depends(get_db)):
    return {"actions": audit_service.action_names(db)}
