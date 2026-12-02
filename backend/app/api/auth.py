"""Login, logout, registration and the caller's own account (Milestone 12)."""
from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import COOKIE_NAME, audit, client_ip, current_user
from app.core import security
from app.core.config import Settings, get_settings
from app.core.rbac import Role
from app.database.session import get_db
from app.models.user import User
from app.services import audit_service, auth_service
from app.services.errors import ServiceError

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    username: str = Field(max_length=64)
    password: str = Field(max_length=256)


class RegisterBody(BaseModel):
    """Public sign-up. There is deliberately no `role` field: extra fields are rejected, and the role is always DEMO_VIEWER."""
    model_config = ConfigDict(extra="forbid")
    username: str = Field(max_length=64)
    password: str = Field(max_length=256)
    display_name: str | None = Field(default=None, max_length=80)


class ChangePasswordBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    current_password: str = Field(max_length=256)
    new_password: str = Field(max_length=256)


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


@router.get("/config")
def auth_config(response: Response, settings: Settings = Depends(get_settings)):
    """What the login screen needs before anyone is signed in."""
    _no_store(response)
    return {"registration_enabled": settings.allow_public_registration, "password_min_length": settings.password_min_length,
            "registration_role": Role.DEMO_VIEWER.value}


@router.post("/login")
def login(body: LoginBody, request: Request, response: Response, db: Session = Depends(get_db), settings: Settings = Depends(get_settings)):
    _no_store(response)
    ip, rid = client_ip(request), getattr(request.state, "request_id", None)
    try:
        user = auth_service.authenticate(db, body.username, body.password, ip, settings)
    except ServiceError as exc:
        known = db.scalar(select(User.username).where(User.username == body.username.strip().lower()))   # never store typed text of unknown names
        audit_service.record(db, action="auth.login_throttled" if exc.status_code == 429 else "auth.login_failed", outcome="failure",
                             actor_username=known or "", ip=ip, request_id=rid, detail={"reason": exc.message, "known_user": bool(known)})
        raise
    token, session = auth_service.create_session(db, user, ip, request.headers.get("user-agent"), settings)
    response.set_cookie(COOKIE_NAME, token, max_age=int(settings.session_ttl_hours * 3600), httponly=True, samesite="lax",
                        secure=settings.cookie_secure, path="/api")
    audit_service.record(db, action="auth.login", actor=user, target_type="session", target_id=session.id, ip=ip, request_id=rid)
    out = {"user": auth_service.me_to_dict(user), "expires_at": session.expires_at.isoformat()}
    if request.headers.get("x-auth-mode", "").lower() == "bearer":      # API clients opt in; the browser app never sees the token
        out["token"] = token
    return out


@router.post("/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)):
    _no_store(response)
    principal = getattr(request.state, "user", None)
    if principal is not None:
        auth_service.revoke_session_id(db, principal.session_id)
        audit(request, db, "auth.logout", target_type="session", target_id=principal.session_id)
    response.delete_cookie(COOKIE_NAME, path="/api")
    return {"ok": True}


@router.get("/me")
def me(response: Response, user: User = Depends(current_user)):
    _no_store(response)
    return auth_service.me_to_dict(user)


@router.post("/change-password")
def change_password(body: ChangePasswordBody, request: Request, response: Response, user: User = Depends(current_user),
                    db: Session = Depends(get_db), settings: Settings = Depends(get_settings)):
    _no_store(response)
    key = f"pw:{user.id}"
    window = settings.login_lockout_minutes * 60
    wait = auth_service.throttle.retry_after(key, window, settings.login_max_failures)
    if wait:
        raise auth_service.Throttled(wait)
    if not security.verify_password(body.current_password, user.password_hash):
        auth_service.throttle.hit(key)
        audit(request, db, "auth.password_change_failed", target_type="user", target_id=user.id, outcome="failure")
        raise ServiceError("Current password is incorrect.", 403)
    if body.new_password == body.current_password:
        raise ServiceError("The new password must differ from the current one.", 422)
    auth_service.set_password(db, user, body.new_password, settings, must_change=False, keep_session_id=request.state.user.session_id)
    auth_service.throttle.clear(key)
    audit(request, db, "auth.password_changed", target_type="user", target_id=user.id)
    return {"ok": True}


@router.post("/register", status_code=201)
def register(body: RegisterBody, request: Request, response: Response, db: Session = Depends(get_db), settings: Settings = Depends(get_settings)):
    """Public sign-up creates a DEMO_VIEWER and nothing else; operational accounts are created by an admin."""
    _no_store(response)
    if not settings.allow_public_registration:
        raise ServiceError("Public registration is disabled. Ask an administrator for an account.", 403)
    ip = client_ip(request)
    rkey = f"reg:{ip or '-'}"
    wait = auth_service.throttle.retry_after(rkey, 3600, 10)
    if wait:
        raise auth_service.Throttled(wait)
    auth_service.throttle.hit(rkey)
    user = auth_service.create_user(db, username=body.username, password=body.password, role=Role.DEMO_VIEWER.value,
                                    display_name=body.display_name, settings=settings)
    audit_service.record(db, action="auth.register", actor=user, target_type="user", target_id=user.id, ip=ip,
                         request_id=getattr(request.state, "request_id", None), detail={"role": user.role})
    return auth_service.user_to_dict(user)
