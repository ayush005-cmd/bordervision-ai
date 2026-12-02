"""Accounts, login sessions and the login throttle (Milestone 12)."""
from __future__ import annotations

import logging
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import security
from app.core.config import Settings
from app.core.rbac import ROLES, Role, role_permissions
from app.models.user import AuthSession, User
from app.services.errors import ServiceError

logger = logging.getLogger("app.auth")
_TOUCH_EVERY_S = 60.0


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: datetime | None) -> datetime | None:
    return dt if dt is None or dt.tzinfo else dt.replace(tzinfo=timezone.utc)   # SQLite returns naive datetimes


# ------------------------------------------------------------------ throttle
class Throttle:
    """In-memory sliding-window failure counter. It is per process: it slows guessing on one server, it is not a distributed limiter."""

    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _prune(self, key: str, window_s: float, now: float) -> deque[float]:
        q = self._hits[key]
        while q and now - q[0] > window_s:
            q.popleft()
        if not q:
            self._hits.pop(key, None)
        return q

    def count(self, key: str, window_s: float) -> int:
        with self._lock:
            return len(self._prune(key, window_s, time.monotonic()))

    def retry_after(self, key: str, window_s: float, limit: int) -> float:
        with self._lock:
            now = time.monotonic()
            q = self._prune(key, window_s, now)
            return max(0.0, window_s - (now - q[0])) if len(q) >= limit else 0.0

    def hit(self, key: str) -> None:
        with self._lock:
            self._hits[key].append(time.monotonic())
            if len(self._hits) > 20000:                     # bounded: drop the oldest keys under a flood of distinct names
                for k in list(self._hits)[:5000]:
                    self._hits.pop(k, None)

    def clear(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


throttle = Throttle()


class Throttled(ServiceError):
    def __init__(self, retry_after_s: float):
        super().__init__("Too many attempts. Try again later.", 429)
        self.retry_after = max(1, int(retry_after_s) + 1)


# ------------------------------------------------------------------ verified-session cache
@dataclass(frozen=True)
class Principal:
    """What a request needs to know about the caller: enough to authorise and to audit, with no database object attached."""
    id: int
    username: str
    role: str
    must_change_password: bool
    session_id: int


class PrincipalCache:
    """Short-lived memory of verified sessions, so a page that polls live frames several times a second does not query the
    database for every request (measured: the lookup plus its thread hop cost ~5 ms per request under load).

    Every change made through this process (logout, revocation, role change, deactivation, password change) drops the affected
    entries at once. A change made by another process (e.g. a second server on the same database) is seen after at most
    `auth_cache_ttl_s` seconds. `auth_cache_ttl_s=0` disables the cache."""

    def __init__(self) -> None:
        self._items: dict[str, tuple[float, datetime, Principal]] = {}
        self._lock = threading.Lock()

    def get(self, token_hash: str) -> Principal | None:
        with self._lock:
            hit = self._items.get(token_hash)
            if hit is None:
                return None
            fresh_until, absolute_expiry, principal = hit
            if time.monotonic() >= fresh_until or absolute_expiry <= _now():
                self._items.pop(token_hash, None)
                return None
            return principal

    def put(self, token_hash: str, principal: Principal, absolute_expiry: datetime, ttl_s: float) -> None:
        if ttl_s <= 0:
            return
        with self._lock:
            if len(self._items) > 5000:
                self._items.clear()
            self._items[token_hash] = (time.monotonic() + ttl_s, absolute_expiry, principal)

    def invalidate_user(self, user_id: int) -> None:
        with self._lock:
            for k in [k for k, (_, _, p) in self._items.items() if p.id == user_id]:
                del self._items[k]

    def clear(self) -> None:
        with self._lock:
            self._items.clear()


principal_cache = PrincipalCache()


def cached_principal(token: str) -> Principal | None:
    """Fast path: no database access."""
    return principal_cache.get(security.token_hash(token)) if token and len(token) <= 200 else None


def resolve_principal(db: Session, token: str, settings: Settings) -> Principal | None:
    found = resolve_session(db, token, settings)
    if found is None:
        return None
    user, session = found
    principal = Principal(user.id, user.username, user.role, user.must_change_password, session.id)
    principal_cache.put(session.token_hash, principal, _aware(session.expires_at), settings.auth_cache_ttl_s)
    return principal


# ------------------------------------------------------------------ users
def normalize_username(raw: str) -> str:
    name = (raw or "").strip().lower()
    if not security.USERNAME_RE.match(name):
        raise ServiceError("Username must be 3-32 characters: lower-case letters, digits, '.', '_' or '-', starting with a letter or digit.", 422)
    return name


def clean_display_name(raw: str | None, fallback: str) -> str:
    text = "".join(ch for ch in (raw or "") if ch.isprintable()).strip()[:80]
    return text or fallback


def user_to_dict(u: User) -> dict:
    return {"id": u.id, "username": u.username, "display_name": u.display_name, "role": u.role, "is_active": u.is_active,
            "must_change_password": u.must_change_password, "created_at": u.created_at.isoformat() if u.created_at else None,
            "last_login_at": u.last_login_at.isoformat() if u.last_login_at else None}


def me_to_dict(u: User) -> dict:
    return {**user_to_dict(u), "permissions": role_permissions(u.role)}


def get_user(db: Session, user_id: int) -> User:
    u = db.get(User, user_id)
    if u is None:
        raise ServiceError("User not found.", 404)
    return u


def create_user(db: Session, *, username: str, password: str, role: str, display_name: str | None, settings: Settings,
                created_by: User | None = None, must_change_password: bool = False) -> User:
    name = normalize_username(username)
    if role not in ROLES:
        raise ServiceError("Unknown role.", 422)
    problem = security.password_problem(password, name, settings.password_min_length)
    if problem:
        raise ServiceError(problem, 422)
    user = User(username=name, display_name=clean_display_name(display_name, name), password_hash=security.hash_password(password), role=role,
                must_change_password=must_change_password, created_by_id=created_by.id if created_by else None)
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise ServiceError("That username is already taken.", 409) from None
    return user


def count_active_admins(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(User).where(User.role == Role.ADMIN, User.is_active.is_(True))) or 0


def update_user(db: Session, user: User, *, role: str | None, is_active: bool | None, display_name: str | None, acting: User) -> dict:
    """Apply an admin's change. Returns {field: (old, new)} for the audit entry. The last active ADMIN can be neither demoted nor deactivated."""
    changes: dict[str, tuple] = {}
    if role is not None and role != user.role:
        if role not in ROLES:
            raise ServiceError("Unknown role.", 422)
        changes["role"] = (user.role, role)
    if is_active is not None and is_active != user.is_active:
        changes["is_active"] = (user.is_active, is_active)
    if display_name is not None and (new := clean_display_name(display_name, user.username)) != user.display_name:
        changes["display_name"] = (user.display_name, new)
    if user.role == Role.ADMIN and user.is_active and ("role" in changes or changes.get("is_active", (0, True))[1] is False):
        if count_active_admins(db) <= 1:
            raise ServiceError("There must always be at least one active admin.", 409)
    for field, (_, new) in changes.items():
        setattr(user, field, new)
    if changes:
        db.commit()
        principal_cache.invalidate_user(user.id)
    if "is_active" in changes and not changes["is_active"][1] or "role" in changes:
        revoke_user_sessions(db, user.id)             # a deactivated or re-roled account must log in again
    return changes


def set_password(db: Session, user: User, new_password: str, settings: Settings, *, must_change: bool, keep_session_id: int | None = None) -> None:
    problem = security.password_problem(new_password, user.username, settings.password_min_length)
    if problem:
        raise ServiceError(problem, 422)
    user.password_hash = security.hash_password(new_password)
    user.must_change_password = must_change
    db.commit()
    principal_cache.invalidate_user(user.id)
    revoke_user_sessions(db, user.id, except_session_id=keep_session_id)


def bootstrap_admin(db: Session, settings: Settings) -> bool:
    """Create the first ADMIN from the environment, only while the database has no user at all. Returns True if one was created."""
    if not (settings.bootstrap_admin_username and settings.bootstrap_admin_password):
        return False
    if (db.scalar(select(func.count()).select_from(User)) or 0) > 0:
        return False
    create_user(db, username=settings.bootstrap_admin_username, password=settings.bootstrap_admin_password, role=Role.ADMIN,
                display_name="Administrator", settings=settings)
    logger.warning("Bootstrap admin '%s' created from the environment; remove BOOTSTRAP_ADMIN_PASSWORD from the configuration now",
                   settings.bootstrap_admin_username)
    return True


# ------------------------------------------------------------------ login
def _keys(username: str, ip: str | None) -> tuple[str, str]:
    return f"u:{username}|{ip or '-'}", f"i:{ip or '-'}"


def authenticate(db: Session, username: str, password: str, ip: str | None, settings: Settings) -> User:
    """Check credentials. The same message is returned for an unknown user and a wrong password; both cost the same time."""
    name = (username or "").strip().lower()[:64]
    window = settings.login_lockout_minutes * 60
    ukey, ikey = _keys(name, ip)
    wait = max(throttle.retry_after(ukey, window, settings.login_max_failures), throttle.retry_after(ikey, window, settings.login_max_failures * 4))
    if wait:
        raise Throttled(wait)
    user = db.scalar(select(User).where(User.username == name))
    ok = security.verify_password(password or "", user.password_hash) if user else (security.dummy_verify(password or "") or False)
    if not ok:
        throttle.hit(ukey)
        throttle.hit(ikey)
        raise ServiceError("Invalid username or password.", 401)
    if not user.is_active:
        raise ServiceError("This account is deactivated. Contact an administrator.", 403)
    throttle.clear(ukey)
    user.last_login_at = _now()
    db.commit()
    return user


# ------------------------------------------------------------------ sessions
def create_session(db: Session, user: User, ip: str | None, user_agent: str | None, settings: Settings) -> tuple[str, AuthSession]:
    token = security.new_token()
    now = _now()
    row = AuthSession(user_id=user.id, token_hash=security.token_hash(token), created_at=now, last_seen_at=now,
                      expires_at=now + timedelta(hours=settings.session_ttl_hours), ip=ip, user_agent=(user_agent or "")[:200] or None)
    db.add(row)
    db.commit()
    return token, row


def resolve_session(db: Session, token: str, settings: Settings) -> tuple[User, AuthSession] | None:
    """The user and session for a token, or None when it is unknown, revoked, expired, idle too long or the account is inactive."""
    if not token or len(token) > 200:
        return None
    row = db.scalar(select(AuthSession).where(AuthSession.token_hash == security.token_hash(token)))
    if row is None or row.revoked_at is not None:
        return None
    now = _now()
    if _aware(row.expires_at) <= now or now - _aware(row.last_seen_at) > timedelta(minutes=settings.session_idle_minutes):
        return None
    user = db.get(User, row.user_id)
    if user is None or not user.is_active:
        return None
    if (now - _aware(row.last_seen_at)).total_seconds() > _TOUCH_EVERY_S:
        row.last_seen_at = now
        db.commit()
    return user, row


def revoke_session(db: Session, session: AuthSession) -> None:
    if session.revoked_at is None:
        session.revoked_at = _now()
        db.commit()
    principal_cache.invalidate_user(session.user_id)


def revoke_session_id(db: Session, session_id: int) -> None:
    session = db.get(AuthSession, session_id)
    if session is not None:
        revoke_session(db, session)


def revoke_user_sessions(db: Session, user_id: int, except_session_id: int | None = None) -> int:
    q = update(AuthSession).where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
    if except_session_id is not None:
        q = q.where(AuthSession.id != except_session_id)
    n = db.execute(q.values(revoked_at=_now())).rowcount or 0
    db.commit()
    principal_cache.invalidate_user(user_id)
    return n


def purge_old_sessions(db: Session, older_than_days: int = 30) -> int:
    """Housekeeping: delete sessions that ended more than `older_than_days` ago."""
    cutoff = _now() - timedelta(days=older_than_days)
    n = db.execute(AuthSession.__table__.delete().where((AuthSession.expires_at < cutoff) | (AuthSession.revoked_at < cutoff))).rowcount or 0
    db.commit()
    return n


def list_sessions(db: Session, *, active_only: bool = True) -> list[tuple[AuthSession, User]]:
    q = select(AuthSession, User).join(User, User.id == AuthSession.user_id).order_by(AuthSession.id.desc()).limit(200)
    if active_only:
        q = q.where(AuthSession.revoked_at.is_(None), AuthSession.expires_at > _now())
    return [(s, u) for s, u in db.execute(q).all()]


def session_to_dict(s: AuthSession, u: User) -> dict:
    return {"id": s.id, "user_id": u.id, "username": u.username, "created_at": s.created_at.isoformat(), "last_seen_at": s.last_seen_at.isoformat(),
            "expires_at": s.expires_at.isoformat(), "ip": s.ip, "user_agent": s.user_agent}
