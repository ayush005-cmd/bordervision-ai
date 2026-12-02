"""Authentication and authorisation for every API route (Milestone 12).

`authorize` is installed once as an application-wide dependency. It finds the route's permission in `core.rbac.ROUTE_PERMISSIONS`
(a missing entry is refused for everybody), identifies the caller from the session cookie or an `Authorization: Bearer` token, and
enforces: a valid unexpired session of an active account, the same-origin rule for cookie-authenticated writes, the
"must change password first" gate, and the role's permission. Handlers read the caller from `request.state.user`.
"""
from __future__ import annotations

from urllib.parse import urlsplit

from fastapi import Depends, Request
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.rbac import API_PREFIX, ALLOWED_WHILE_PASSWORD_CHANGE_REQUIRED, AUTHENTICATED, PUBLIC, has_permission, permission_for
from app.database.session import get_db
from app.models.user import User
from app.services import audit_service, auth_service
from app.services.errors import ServiceError

COOKIE_NAME = "bv_session"
_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def client_ip(request: Request) -> str | None:
    return request.client.host if request.client else None


def _request_id(request: Request) -> str | None:
    return getattr(request.state, "request_id", None)


def extract_token(request: Request) -> tuple[str | None, bool]:
    """(token, came_from_cookie). An Authorization header wins over the cookie."""
    header = request.headers.get("authorization", "")
    if header[:7].lower() == "bearer " and header[7:].strip():
        return header[7:].strip(), False
    cookie = request.cookies.get(COOKIE_NAME)
    return (cookie, True) if cookie else (None, False)


def _origin_allowed(request: Request, settings: Settings) -> bool:
    """A browser always states its Origin on a cross-site write; it must be this server or a configured front-end."""
    origin = request.headers.get("origin")
    if not origin:
        return True                                      # not a browser cross-site request (curl, tests, same-site tools)
    if origin in settings.cors_origin_list:
        return True
    parts = urlsplit(origin)
    return parts.netloc == request.headers.get("host") and parts.scheme in ("http", "https")


def _full_path_format(request: Request) -> str:
    """The route template including its router prefix, e.g. /api/videos/{video_id}. (The matched route only knows the part after /api.)"""
    route = request.scope.get("route")
    template = getattr(route, "path_format", None)
    path = request.scope.get("path", "")
    if template is None or not path.startswith(API_PREFIX + "/") or not route.path_regex.match(path[len(API_PREFIX):]):
        return path                                       # not an /api route: matches nothing in the table, so it is refused
    return API_PREFIX + template


async def authorize(request: Request, db: Session = Depends(get_db), settings: Settings = Depends(get_settings)) -> None:
    path_format = _full_path_format(request)
    perm = permission_for(request.method, path_format)
    request.state.user = None
    token, via_cookie = extract_token(request)
    # A recently verified session is answered from memory (no thread hop, no query); only a miss goes to the database.
    found = auth_service.cached_principal(token) if token else None
    if found is None and token:
        found = await run_in_threadpool(auth_service.resolve_principal, db, token, settings)
    if perm == PUBLIC:                                   # open to everyone; a signed-in caller is still recognised (richer readiness detail)
        request.state.user = found
        return
    if found is None:
        raise ServiceError("Authentication required.", 401, code="not_authenticated")
    user = found
    request.state.user = user
    if via_cookie and request.method not in _SAFE_METHODS and not _origin_allowed(request, settings):
        await run_in_threadpool(audit_service.record, db, action="access.denied", actor=user, outcome="denied", ip=client_ip(request),
                                request_id=_request_id(request), detail={"reason": "cross-origin write", "route": f"{request.method} {path_format}"})
        raise ServiceError("Cross-origin request refused.", 403, code="csrf")
    if user.must_change_password and (request.method, path_format) not in ALLOWED_WHILE_PASSWORD_CHANGE_REQUIRED:
        raise ServiceError("You must change your password before continuing.", 403, code="password_change_required")
    if perm == AUTHENTICATED:
        return
    if perm is None or not has_permission(user.role, perm):
        await run_in_threadpool(audit_service.record, db, action="access.denied", actor=user, outcome="denied", ip=client_ip(request),
                                request_id=_request_id(request), detail={"route": f"{request.method} {path_format}", "needs": perm or "unmapped route"})
        raise ServiceError("You do not have permission to do that.", 403, code="forbidden")


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    """The caller's account row (for handlers that read or change it). `request.state.user` is the lightweight Principal."""
    principal = getattr(request.state, "user", None)
    user = db.get(User, principal.id) if principal is not None else None
    if user is None:                                      # only reachable if a handler is attached to a PUBLIC route by mistake
        raise ServiceError("Authentication required.", 401, code="not_authenticated")
    return user


def audit(request: Request, db: Session, action: str, *, target_type: str = "", target_id=None, detail: dict | None = None,
          outcome: str = "success") -> None:
    """Record a protected operation by the current user. Call it after the operation succeeded."""
    audit_service.record(db, action=action, actor=getattr(request.state, "user", None), target_type=target_type,
                         target_id="" if target_id is None else target_id, outcome=outcome, detail=detail,
                         ip=client_ip(request), request_id=_request_id(request))
