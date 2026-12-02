"""Milestone 12: authentication, sessions, RBAC on every route, admin user management, audit trail and credential protection."""
from __future__ import annotations

import logging
import re
import time
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, text

from app.core import crypto, rbac, security
from app.core.logging import redact
from app.models.camera import Camera
from app.models.user import AuditLog, AuthSession, User
from app.services import audit_service, auth_service
from app.services.errors import ServiceError
from tests.authutil import make_user, sign_in

PW = "correct-horse-battery"


@pytest.fixture(autouse=True)
def _fresh_throttle():
    auth_service.throttle.reset()
    yield
    auth_service.throttle.reset()


@pytest.fixture()
def anon(client):
    """A client with no credentials, talking to the same app and database as `client` (which is signed in as an ADMIN)."""
    return TestClient(client.app)


def as_role(client, role, factory, settings):
    c = TestClient(client.app)
    sign_in(c, factory, settings, role=role, username=f"u-{role}")
    return c


def mk(db, settings, username="alice", role="operator", password=PW, **kw):
    return auth_service.create_user(db, username=username, password=password, role=role, display_name=None, settings=settings, **kw)


def login(c, username, password=PW, **headers):
    return c.post("/api/auth/login", json={"username": username, "password": password}, headers=headers)


def audit_rows(db, action=None):
    q = select(AuditLog).order_by(AuditLog.id)
    if action:
        q = q.where(AuditLog.action == action)
    return list(db.scalars(q))


# ================================================================== passwords and tokens
def test_password_hashes_are_salted_verifiable_and_reject_garbage():
    a, b = security.hash_password(PW), security.hash_password(PW)
    assert a != b and a.startswith("scrypt$") and PW not in a
    assert security.verify_password(PW, a) and not security.verify_password(PW + "x", a)
    for bad in ("", "plain", "scrypt$1$2", "scrypt$x$y$z$!!$!!", "md5$a$b$c$d$e"):
        assert security.verify_password(PW, bad) is False


@pytest.mark.parametrize("pw,fragment", [("short", "at least"), ("password123", "common"), ("alice-alice-alice", "username"), ("aaaaaaaaaaaa", "repetitive"),
                                         (" leading-space-ok", "space"), ("x" * 129, "at most")])
def test_password_policy_rejects_weak_passwords(pw, fragment):
    assert fragment in (security.password_problem(pw, "alice", 10) or "")


def test_tokens_are_random_and_only_their_hash_is_stored(db_session, settings_env):
    u = mk(db_session, settings_env)
    t1, s1 = auth_service.create_session(db_session, u, "1.2.3.4", "ua", settings_env)
    t2, _ = auth_service.create_session(db_session, u, "1.2.3.4", "ua", settings_env)
    assert t1 != t2 and len(t1) >= 40 and s1.token_hash == security.token_hash(t1) and t1 not in s1.token_hash


# ================================================================== login / logout / me
def test_login_sets_an_httponly_cookie_and_does_not_leak_the_token(client, anon, db_session, settings_env):
    mk(db_session, settings_env)
    r = login(anon, "Alice")                                          # usernames are case-insensitive
    assert r.status_code == 200
    body = r.json()
    assert body["user"]["username"] == "alice" and body["user"]["role"] == "operator" and "token" not in body
    assert "password_hash" not in r.text and "scrypt" not in r.text and PW not in r.text
    cookie = r.headers["set-cookie"].lower()
    assert "bv_session=" in cookie and "httponly" in cookie and "samesite=lax" in cookie and "path=/api" in cookie
    assert anon.get("/api/auth/me").json()["username"] == "alice"       # the cookie alone authenticates the browser
    assert "alert.act" in anon.get("/api/auth/me").json()["permissions"]


def test_api_clients_can_opt_in_to_a_bearer_token(client, anon, db_session, settings_env):
    mk(db_session, settings_env)
    token = login(anon, "alice", **{"X-Auth-Mode": "bearer"}).json()["token"]
    fresh = TestClient(client.app)
    assert fresh.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).json()["username"] == "alice"


def test_secure_cookie_flag_follows_the_setting(client, anon, db_session, settings_env):
    mk(db_session, settings_env)
    settings_env.cookie_secure = True
    assert "secure" in login(anon, "alice").headers["set-cookie"].lower()


def test_wrong_password_and_unknown_user_are_indistinguishable_and_audited(anon, db_session, settings_env):
    mk(db_session, settings_env)
    a = login(anon, "alice", "wrong-password-1")
    b = login(anon, "nobody-here", "wrong-password-1")
    assert a.status_code == b.status_code == 401 and a.json() == b.json() == {"detail": "Invalid username or password."}
    rows = audit_rows(db_session, "auth.login_failed")
    assert [r.actor_username for r in rows] == ["alice", ""]            # text typed for an unknown name is never stored
    assert all(r.outcome == "failure" and "wrong-password" not in str(r.detail) for r in rows)


def test_repeated_failures_lock_the_account_and_a_good_password_does_not_bypass_it(anon, db_session, settings_env):
    settings_env.login_max_failures = 3
    mk(db_session, settings_env)
    for _ in range(3):
        assert login(anon, "alice", "wrong-password-1").status_code == 401
    r = login(anon, "alice", PW)
    assert r.status_code == 429 and int(r.headers["retry-after"]) >= 1
    assert audit_rows(db_session, "auth.login_throttled")
    other = login(anon, "someone-else", "wrong-password-1")            # another account from the same address is still answered normally
    assert other.status_code == 401


def test_success_resets_the_failure_count(anon, db_session, settings_env):
    settings_env.login_max_failures = 3
    mk(db_session, settings_env)
    for _ in range(2):
        login(anon, "alice", "wrong-password-1")
    assert login(anon, "alice").status_code == 200
    for _ in range(2):
        assert login(anon, "alice", "wrong-password-1").status_code == 401   # the earlier failures no longer count


def test_inactive_accounts_cannot_log_in(anon, db_session, settings_env):
    u = mk(db_session, settings_env)
    u.is_active = False
    db_session.commit()
    r = login(anon, "alice")
    assert r.status_code == 403 and "deactivated" in r.json()["detail"]


def test_logout_revokes_the_session_server_side(client, anon, db_session, settings_env):
    mk(db_session, settings_env)
    token = login(anon, "alice", **{"X-Auth-Mode": "bearer"}).json()["token"]
    assert anon.post("/api/auth/logout").json() == {"ok": True}
    stolen = TestClient(client.app)
    assert stolen.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401      # the copied token is dead too
    assert audit_rows(db_session, "auth.logout")


def test_expired_idle_and_unknown_sessions_are_refused(client, db_session, settings_env):
    u, token = make_user(client.app.state.camera_manager._session_factory, settings_env, "carol", "viewer")
    h = {"Authorization": f"Bearer {token}"}
    fresh = TestClient(client.app)
    assert fresh.get("/api/auth/me", headers=h).status_code == 200
    row = db_session.scalar(select(AuthSession).where(AuthSession.user_id == u.id))
    row.last_seen_at = datetime.now(timezone.utc) - timedelta(minutes=settings_env.session_idle_minutes + 5)
    db_session.commit()
    auth_service.principal_cache.clear()                                   # a direct database edit is seen once the short cache lapses
    assert fresh.get("/api/auth/me", headers=h).status_code == 401
    row.last_seen_at = datetime.now(timezone.utc)
    row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
    db_session.commit()
    auth_service.principal_cache.clear()
    assert fresh.get("/api/auth/me", headers=h).status_code == 401
    for bad in ("", "x" * 500, "not-a-token"):
        assert fresh.get("/api/auth/me", headers={"Authorization": f"Bearer {bad}"}).status_code == 401


def test_a_cookie_cannot_make_a_cross_site_write(client, anon, db_session, settings_env):
    mk(db_session, settings_env, role="admin", username="boss")
    login(anon, "boss")
    evil = anon.post("/api/incidents", json={"alert_ids": [1]}, headers={"Origin": "https://evil.example"})
    assert evil.status_code == 403 and evil.json()["code"] == "csrf"
    ok = anon.post("/api/incidents", json={"alert_ids": [1]}, headers={"Origin": "http://localhost:5173"})
    assert ok.status_code != 403                                           # a configured front-end origin is accepted (404: no such alert)
    assert any(r.detail.get("reason") == "cross-origin write" for r in audit_rows(db_session, "access.denied"))


# ================================================================== registration
def test_public_registration_creates_only_a_demo_viewer(anon, db_session):
    r = anon.post("/api/auth/register", json={"username": "Visitor1", "password": PW, "display_name": "Vis"})
    assert r.status_code == 201 and r.json()["role"] == "demo_viewer" and r.json()["username"] == "visitor1"
    assert "password_hash" not in r.text and "scrypt" not in r.text and PW not in r.text
    assert db_session.scalar(select(User).where(User.username == "visitor1")).role == "demo_viewer"
    assert audit_rows(db_session, "auth.register")


@pytest.mark.parametrize("extra", [{"role": "admin"}, {"role": "demo_viewer"}, {"is_active": True}, {"must_change_password": False}])
def test_registration_refuses_any_attempt_to_choose_a_role(anon, extra):
    r = anon.post("/api/auth/register", json={"username": "sneaky", "password": PW, **extra})
    assert r.status_code == 422


def test_registration_validation_duplicates_and_switch(anon, db_session, settings_env):
    assert anon.post("/api/auth/register", json={"username": "ab", "password": PW}).status_code == 422
    assert anon.post("/api/auth/register", json={"username": "ok-user", "password": "short"}).status_code == 422
    assert anon.post("/api/auth/register", json={"username": "ok-user", "password": PW}).status_code == 201
    assert anon.post("/api/auth/register", json={"username": "OK-USER", "password": PW}).status_code == 409
    assert anon.get("/api/auth/config").json() == {"registration_enabled": True, "password_min_length": 10, "registration_role": "demo_viewer"}
    settings_env.allow_public_registration = False
    assert anon.post("/api/auth/register", json={"username": "another", "password": PW}).status_code == 403
    assert anon.get("/api/auth/config").json()["registration_enabled"] is False


def test_registration_is_rate_limited_per_address(anon):
    codes = [anon.post("/api/auth/register", json={"username": f"user{i:02d}", "password": PW}).status_code for i in range(12)]
    assert codes[:10] == [201] * 10 and codes[10:] == [429, 429]


# ================================================================== RBAC on every route
def _concrete(path):
    return re.sub(r"\{[^}]+\}", "999999", path)


def test_every_route_has_a_permission_and_the_table_has_no_stale_entries(client):
    spec = client.app.openapi()["paths"]
    actual = {(m.upper(), p) for p, ops in spec.items() for m in ops if m in ("get", "post", "put", "patch", "delete")}
    assert actual - set(rbac.ROUTE_PERMISSIONS) == set(), "routes without a permission entry (they would be refused for everybody)"
    assert set(rbac.ROUTE_PERMISSIONS) - actual == set(), "table entries for routes that do not exist"
    known = set(rbac.PERMISSIONS) | {rbac.PUBLIC, rbac.AUTHENTICATED}
    assert set(rbac.ROUTE_PERMISSIONS.values()) <= known


def test_anonymous_callers_get_401_everywhere_except_public_routes(anon):
    for (method, path), perm in rbac.ROUTE_PERMISSIONS.items():
        r = anon.request(method, _concrete(path), json={} if method in ("POST", "PUT", "PATCH") else None)
        if perm == rbac.PUBLIC:
            assert r.status_code not in (401, 403), (method, path)
        else:
            assert r.status_code == 401, (method, path, r.status_code)


@pytest.mark.parametrize("role", rbac.ROLES)
def test_each_role_can_do_exactly_what_the_matrix_says(client, role):
    factory, settings = client.app.state.camera_manager._session_factory, client.app.state.analysis_manager._settings
    c = as_role(client, role, factory, settings)
    for (method, path), perm in sorted(rbac.ROUTE_PERMISSIONS.items()):
        if perm == rbac.PUBLIC or path in ("/api/auth/logout",):
            continue
        r = c.request(method, _concrete(path), json={} if method in ("POST", "PUT", "PATCH") else None)
        allowed = perm == rbac.AUTHENTICATED or rbac.has_permission(role, perm)
        if allowed:
            assert r.status_code not in (401, 403), (role, method, path, r.status_code, r.text[:100])
        else:
            assert r.status_code == 403 and r.json()["code"] == "forbidden", (role, method, path, r.status_code)
        assert r.status_code < 500, (role, method, path)


def test_role_capabilities_match_the_documented_design():
    p = rbac.has_permission
    assert all(p("admin", x) for x in rbac.PERMISSIONS)
    assert p("operator", "camera.operate") and not p("operator", "camera.manage") and not p("operator", "user.manage") and not p("operator", "audit.view")
    assert p("analyst", "report.export") and not p("analyst", "alert.act") and not p("analyst", "video.manage")
    assert p("viewer", "media.view") and not p("viewer", "report.export") and not p("viewer", "alert.act")
    assert p("demo_viewer", "data.view") and p("demo_viewer", "analytics.view")
    assert not any(p("demo_viewer", x) for x in ("media.view", "report.export", "alert.act", "camera.operate", "camera.manage", "user.manage", "audit.view"))
    assert set(rbac.ROLES) == {"admin", "operator", "analyst", "viewer", "demo_viewer"}


def test_denied_attempts_are_audited_with_the_route(client, db_session):
    factory, settings = client.app.state.camera_manager._session_factory, client.app.state.analysis_manager._settings
    v = as_role(client, "viewer", factory, settings)
    assert v.post("/api/cameras/1/start").status_code == 403
    row = audit_rows(db_session, "access.denied")[-1]
    assert row.outcome == "denied" and row.actor_username == "u-viewer" and row.actor_role == "viewer"
    assert row.detail == {"route": "POST /api/cameras/{camera_id}/start", "needs": "camera.operate"}


def test_unmapped_routes_fail_closed(client):
    @client.app.get("/api/not-in-the-table")
    def sneaky():
        return {"leak": True}
    r = client.get("/api/not-in-the-table")               # even an ADMIN is refused: nobody holds a permission that is not in the table
    assert r.status_code == 403
    assert TestClient(client.app).get("/api/not-in-the-table").status_code == 401


def test_readiness_detail_is_for_admins_only(client, anon, db_session, settings_env):
    thin = anon.get("/api/health/ready").json()
    assert set(thin) == {"status", "version"}
    full = client.get("/api/health/ready").json()
    assert "checks" in full and "problems" in full
    viewer = as_role(client, "viewer", client.app.state.camera_manager._session_factory, settings_env)
    assert set(viewer.get("/api/health/ready").json()) == {"status", "version"}


# ================================================================== must-change-password and password changes
def test_admin_created_accounts_must_change_their_password_first(client, anon, db_session):
    r = client.post("/api/admin/users", json={"username": "newop", "role": "operator", "display_name": "New Op"})
    assert r.status_code == 201
    temp = r.json()["temporary_password"]
    assert len(temp) == 16 and r.json()["must_change_password"] is True and "password_hash" not in r.text
    assert login(anon, "newop", temp).status_code == 200
    blocked = anon.get("/api/alerts")
    assert blocked.status_code == 403 and blocked.json()["code"] == "password_change_required"
    assert anon.get("/api/auth/me").status_code == 200                 # the pages needed to fix it stay open
    bad = anon.post("/api/auth/change-password", json={"current_password": "wrong-wrong-1", "new_password": "a-new-long-password"})
    assert bad.status_code == 403
    same = anon.post("/api/auth/change-password", json={"current_password": temp, "new_password": temp})
    assert same.status_code == 422
    weak = anon.post("/api/auth/change-password", json={"current_password": temp, "new_password": "short"})
    assert weak.status_code == 422
    assert anon.post("/api/auth/change-password", json={"current_password": temp, "new_password": "a-new-long-password"}).status_code == 200
    assert anon.get("/api/alerts").status_code == 200
    assert login(TestClient(client.app), "newop", temp).status_code == 401
    assert login(TestClient(client.app), "newop", "a-new-long-password").status_code == 200
    assert {"auth.password_changed", "auth.password_change_failed"} <= {a.action for a in audit_rows(db_session)}


def test_changing_a_password_ends_the_other_sessions_of_that_account(client, db_session, settings_env):
    mk(db_session, settings_env)
    one, two = TestClient(client.app), TestClient(client.app)
    login(one, "alice"), login(two, "alice")
    assert one.post("/api/auth/change-password", json={"current_password": PW, "new_password": "another-long-pass"}).status_code == 200
    assert one.get("/api/auth/me").status_code == 200 and two.get("/api/auth/me").status_code == 401


def test_the_temporary_password_never_reaches_the_audit_log(client, db_session):
    temp = client.post("/api/admin/users", json={"username": "newop2", "role": "viewer"}).json()["temporary_password"]
    assert temp not in " ".join(str(a.detail) for a in audit_rows(db_session))
    reset = client.post(f"/api/admin/users/{db_session.scalar(select(User.id).where(User.username == 'newop2'))}/reset-password").json()
    assert reset["temporary_password"] not in " ".join(str(a.detail) for a in audit_rows(db_session))


# ================================================================== admin user management
def test_admin_can_create_with_a_chosen_password_and_duplicates_are_refused(client, anon, db_session):
    r = client.post("/api/admin/users", json={"username": "chosen", "role": "analyst", "password": "my-own-long-password"})
    assert r.status_code == 201 and "temporary_password" not in r.json()
    assert login(anon, "chosen", "my-own-long-password").status_code == 200
    assert client.post("/api/admin/users", json={"username": "chosen", "role": "viewer"}).status_code == 409
    assert client.post("/api/admin/users", json={"username": "x", "role": "viewer"}).status_code == 422
    assert client.post("/api/admin/users", json={"username": "okname", "role": "superuser"}).status_code == 422
    assert client.post("/api/admin/users", json={"username": "okname", "role": "viewer", "password": "short"}).status_code == 422
    assert client.post("/api/admin/users", json={"username": "okname", "role": "viewer", "is_admin": True}).status_code == 422


def test_role_change_takes_effect_on_the_next_request_and_is_audited(client, db_session, settings_env):
    op = as_role(client, "operator", client.app.state.camera_manager._session_factory, settings_env)
    uid = op.get("/api/auth/me").json()["id"]
    assert op.post("/api/alerts/999/acknowledge").status_code == 404           # allowed (the alert does not exist)
    assert client.patch(f"/api/admin/users/{uid}", json={"role": "viewer"}).json()["role"] == "viewer"
    assert op.post("/api/alerts/999/acknowledge").status_code == 401           # role change ends the old sessions: sign in again
    row = audit_rows(db_session, "user.role_change")[-1]
    assert row.detail == {"username": "u-operator", "from": "operator", "to": "viewer"} and row.actor_username == "admin-user"


def test_deactivation_blocks_login_and_kills_live_sessions(client, anon, db_session, settings_env):
    u = mk(db_session, settings_env)
    login(anon, "alice")
    assert anon.get("/api/auth/me").status_code == 200
    assert client.patch(f"/api/admin/users/{u.id}", json={"is_active": False}).json()["is_active"] is False
    assert anon.get("/api/auth/me").status_code == 401
    assert login(TestClient(client.app), "alice").status_code == 403
    assert client.patch(f"/api/admin/users/{u.id}", json={"is_active": True}).status_code == 200
    assert login(TestClient(client.app), "alice").status_code == 200
    assert {"user.deactivate", "user.activate"} <= {a.action for a in audit_rows(db_session)}


def test_session_revocation_and_listing(client, db_session, settings_env):
    u = mk(db_session, settings_env)
    a, b = TestClient(client.app), TestClient(client.app)
    login(a, "alice"), login(b, "alice")
    listed = client.get("/api/admin/sessions").json()["items"]
    assert sum(1 for s in listed if s["username"] == "alice") == 2 and "token" not in str(listed)
    assert client.post(f"/api/admin/users/{u.id}/revoke-sessions").json() == {"revoked": 2}
    assert a.get("/api/auth/me").status_code == 401 and b.get("/api/auth/me").status_code == 401
    assert audit_rows(db_session, "user.sessions_revoked")[-1].detail["sessions"] == 2


def test_the_last_active_admin_cannot_be_demoted_or_deactivated(client, db_session):
    me = client.user
    assert client.patch(f"/api/admin/users/{me.id}", json={"role": "viewer"}).status_code == 409
    assert client.patch(f"/api/admin/users/{me.id}", json={"is_active": False}).status_code == 409
    second = client.post("/api/admin/users", json={"username": "admin2", "role": "admin"}).json()
    assert client.patch(f"/api/admin/users/{second['id']}", json={"role": "operator"}).status_code == 200       # another admin remains


def test_user_admin_endpoints_never_return_secrets_and_404_cleanly(client, db_session, settings_env):
    mk(db_session, settings_env)
    body = client.get("/api/admin/users").text
    assert "password" not in body.replace("must_change_password", "") and "scrypt" not in body and "token" not in body
    assert client.get("/api/admin/users/999999").status_code == 404
    assert client.patch("/api/admin/users/999999", json={"is_active": False}).status_code == 404
    assert client.get("/api/admin/users?role=operator").json()["items"][0]["username"] == "alice"


# ================================================================== audit trail
def test_important_operations_are_audited_with_actor_and_request_id(client, db_session):
    cam = client.post("/api/cameras", json={"name": "Gate", "source_type": "http", "source": "http://cam:p4ss@10.0.0.9/stream", "location": "N"},
                      headers={"X-Request-ID": "trace-audit-001"})
    assert cam.status_code == 201
    cid = cam.json()["id"]
    client.put(f"/api/cameras/{cid}", json={"location": "South", "password": "newsecret99"})
    db_session.execute(text("UPDATE cameras SET width=64, height=48 WHERE id=:i"), {"i": cid})
    db_session.commit()
    assert client.post(f"/api/cameras/{cid}/zones", json={"name": "z", "points": [[0, 0], [10, 0], [10, 10], [0, 10]]}).status_code == 201
    client.delete(f"/api/cameras/{cid}")
    got = {a.action: a for a in audit_rows(db_session)}
    for action in ("camera.create", "camera.update", "zone.create", "camera.delete"):
        assert action in got, action
    assert got["camera.create"].actor_username == "admin-user" and got["camera.create"].actor_role == "admin"
    assert got["camera.create"].request_id == "trace-audit-001" and got["camera.create"].target_id == str(cid)
    assert got["camera.update"].detail == {"fields": ["location"], "login_changed": True}
    dump = " ".join(f"{a.detail} {a.action} {a.target_id}" for a in audit_rows(db_session))
    assert "p4ss" not in dump and "newsecret99" not in dump and "10.0.0.9" not in dump


def test_alert_and_incident_actions_are_audited(client, db_session):
    from app.models.alert import Alert
    from app.models.analysis import Analysis
    s = Analysis(video_id=None, camera_id=None, status="stopped", confidence=.3, iou=.5, imgsz=320, frame_skip=1)
    db_session.add(s)
    db_session.flush()
    a = Alert(analysis_id=s.id, event_key="k", source_type="zone", kind="zone_enter", rule_id="r", alert_type="restricted_zone_entry",
              severity="warning", title="t", description="d", track_id=1, class_name="person", frame_index=1, timestamp_s=1.0)
    db_session.add(a)
    db_session.commit()
    assert client.post(f"/api/alerts/{a.id}/acknowledge", json={"note": "seen"}).status_code == 200
    names = [x.action for x in audit_rows(db_session)]
    assert "alert.acknowledge" in names
    entry = audit_rows(db_session, "alert.acknowledge")[0]
    assert entry.detail == {"has_note": True} and entry.target_type == "alert"      # the note text itself is not copied into the audit log


def test_audit_log_endpoint_filters_and_paginates_for_admins_only(client, db_session, settings_env):
    for i in range(4):
        audit_service.record(db_session, action="demo.thing", actor=client.user, detail={"i": i})
    audit_service.record(db_session, action="demo.other", actor=client.user, outcome="denied")
    r = client.get("/api/admin/audit", params={"action": "demo.thing", "limit": 3}).json()
    assert r["total"] == 4 and len(r["items"]) == 3 and r["items"][0]["detail"]["i"] == 3         # newest first
    assert client.get("/api/admin/audit", params={"outcome": "denied"}).json()["total"] == 1
    assert client.get("/api/admin/audit", params={"outcome": "bogus"}).status_code == 422
    assert client.get("/api/admin/audit", params={"actor": "ADMIN-USER", "action": "demo."}).json()["total"] == 5
    assert "demo.thing" in client.get("/api/admin/audit/actions").json()["actions"]
    for role in ("operator", "analyst", "viewer", "demo_viewer"):
        assert as_role(client, role, client.app.state.camera_manager._session_factory, settings_env).get("/api/admin/audit").status_code == 403


def test_the_audit_trail_is_append_only_through_the_api(client):
    for (method, path) in rbac.ROUTE_PERMISSIONS:
        if "/audit" in path:
            assert method == "GET", (method, path)
    assert client.delete("/api/admin/audit").status_code in (404, 405)


def test_audit_rows_keep_the_actor_name_after_the_user_is_deleted(db_session, settings_env):
    db_session.execute(text("PRAGMA foreign_keys=ON"))               # the production engine enforces it; the in-memory test engine must be told
    u = mk(db_session, settings_env, username="temp-user")
    audit_service.record(db_session, action="demo.keep", actor=u)
    db_session.delete(u)
    db_session.commit()
    row = audit_rows(db_session, "demo.keep")[0]
    assert row.actor_id is None and row.actor_username == "temp-user"


def test_clean_detail_masks_secrets_and_limits_size():
    out = audit_service.clean_detail({"password": "x", "Token": "y", "authorization": "Bearer z", "url": "rtsp://u:pw@host/s", "name": "ok",
                                      "nested": {"api_key": "k", "fine": 1}, "long": "a" * 1000})
    assert out["password"] == out["Token"] == out["authorization"] == "[hidden]" and out["nested"] == {"api_key": "[hidden]", "fine": 1}
    assert out["url"] == "rtsp://host/s" and out["name"] == "ok" and len(out["long"]) == 300


def test_a_failing_audit_write_does_not_break_the_operation(client, db_session, monkeypatch, caplog):
    monkeypatch.setattr(audit_service, "AuditLog", lambda **kw: (_ for _ in ()).throw(RuntimeError("disk full")))
    with caplog.at_level(logging.ERROR):
        r = client.post("/api/cameras", json={"name": "Quiet", "source_type": "http", "source": "http://10.0.0.1/s"})
    assert r.status_code == 201 and any("AUDIT WRITE FAILED" in x.getMessage() for x in caplog.records)


# ================================================================== camera credentials
def _raw_camera(db_session, cid):
    return db_session.execute(text("SELECT auth_user, auth_password FROM cameras WHERE id=:i"), {"i": cid}).one()


def test_credentials_are_encrypted_at_rest_but_usable_in_memory(client, db_session):
    r = client.post("/api/cameras", json={"name": "Enc", "source_type": "rtsp", "source": "rtsp://10.0.0.5/s", "username": "operator1", "password": "Tr0ub4dor&3"})
    cid = r.json()["id"]
    raw_user, raw_pw = _raw_camera(db_session, cid)
    assert raw_user.startswith("enc:v1:") and raw_pw.startswith("enc:v1:")
    assert "operator1" not in raw_user and "Tr0ub4dor" not in raw_pw
    db_session.expire_all()
    cam = db_session.get(Camera, cid)
    assert cam.auth_user == "operator1" and cam.auth_password == "Tr0ub4dor&3"


def test_no_response_ever_contains_a_camera_credential(client, db_session):
    cid = client.post("/api/cameras", json={"name": "Leak", "source_type": "rtsp", "source": "rtsp://10.0.0.5/s", "username": "uniqueuser77",
                                            "password": "uniquepass88"}).json()["id"]
    seen = []
    for (method, path), perm in rbac.ROUTE_PERMISSIONS.items():
        if method != "GET" or perm == rbac.PUBLIC or "stream" in path or "frame" in path or "snapshot" in path or "export" in path or "reports" in path:
            continue
        seen.append(client.get(_concrete(path).replace("999999", str(cid))).text)
    seen.append(client.get("/api/admin/audit").text)
    blob = " ".join(seen)
    assert "uniquepass88" not in blob and "uniqueuser77" not in blob and "enc:v1" not in blob


def test_legacy_plaintext_credentials_are_read_then_encrypted_by_the_start_up_migration(client, db_session, test_engine):
    cid = client.post("/api/cameras", json={"name": "Old", "source_type": "rtsp", "source": "rtsp://10.0.0.6/s"}).json()["id"]
    db_session.execute(text("UPDATE cameras SET auth_user='olduser', auth_password='oldpass' WHERE id=:i"), {"i": cid})
    db_session.commit()
    db_session.expire_all()
    assert db_session.get(Camera, cid).auth_password == "oldpass"                 # legacy values still work
    assert crypto.encrypt_legacy_credentials(test_engine) == 1
    assert crypto.encrypt_legacy_credentials(test_engine) == 0                    # idempotent
    raw_user, raw_pw = _raw_camera(db_session, cid)
    assert raw_user.startswith("enc:v1:") and "oldpass" not in raw_pw
    db_session.expire_all()
    assert db_session.get(Camera, cid).auth_password == "oldpass"


def test_a_changed_secret_key_makes_credentials_unreadable_not_leaked(client, db_session, settings_env, caplog):
    cid = client.post("/api/cameras", json={"name": "Key", "source_type": "rtsp", "source": "rtsp://10.0.0.7/s", "username": "u1", "password": "p4ssw0rd!"}).json()["id"]
    settings_env.secret_key = "a-completely-different-secret-key"
    db_session.expire_all()
    with caplog.at_level(logging.ERROR):
        cam = db_session.get(Camera, cid)
        assert cam.auth_password is None and cam.auth_user is None
    assert any("could not be decrypted" in r.getMessage() for r in caplog.records)
    assert crypto.decrypt("enc:v1:garbage") is None and crypto.decrypt("plain") == "plain" and crypto.decrypt(None) is None


def test_encrypt_is_idempotent_and_roundtrips():
    once = crypto.encrypt("secret")
    assert once.startswith("enc:v1:") and crypto.encrypt(once) == once and crypto.decrypt(once) == "secret" and crypto.encrypt(None) is None


def test_secret_key_must_be_long_enough():
    from app.core.config import Settings
    with pytest.raises(ValueError):
        Settings(secret_key="short")
    assert Settings(secret_key="  ").secret_key is None


def test_without_a_secret_key_a_private_key_file_is_generated(monkeypatch, tmp_path, settings_env):
    settings_env.secret_key = None
    monkeypatch.setattr(crypto, "key_file", lambda: tmp_path / "data" / ".secret_key")
    token = crypto.encrypt("x")
    f = tmp_path / "data" / ".secret_key"
    assert f.exists() and (f.stat().st_mode & 0o777) == 0o600 and crypto.decrypt(token) == "x"
    assert crypto.decrypt(token) == "x"                                              # a second read reuses the same file


# ================================================================== logging, bootstrap, start-up
def test_log_redaction_masks_credentials():
    out = redact("GET rtsp://admin:S3cr@t@10.0.0.5/x Authorization: Bearer abcdefgh12345 password=hunter22 token: abc123xyz")
    assert "S3cr" not in out and "abcdefgh12345" not in out and "hunter22" not in out and "abc123xyz" not in out and "10.0.0.5" in out


def test_a_secret_in_a_log_call_is_masked_by_the_filter(caplog):
    from app.core.logging import RedactFilter
    logger = logging.getLogger("t.redact")
    logger.addFilter(RedactFilter())
    with caplog.at_level(logging.INFO, logger="t.redact"):
        logger.info("login password=%s via %s", "hunter22", "rtsp://u:pw@h/s", extra={"fields": {"detail": "token=abc123xyz"}})
    rec = caplog.records[-1]
    assert "hunter22" not in rec.getMessage() and "pw@" not in rec.getMessage() and "abc123xyz" not in rec.fields["detail"]


def test_bootstrap_admin_only_when_no_user_exists(db_session, settings_env):
    settings_env.bootstrap_admin_username, settings_env.bootstrap_admin_password = "root-admin", "bootstrap-long-password"
    assert auth_service.bootstrap_admin(db_session, settings_env) is True
    u = db_session.scalar(select(User).where(User.username == "root-admin"))
    assert u.role == "admin" and security.verify_password("bootstrap-long-password", u.password_hash)
    assert auth_service.bootstrap_admin(db_session, settings_env) is False        # users exist now: never creates a second one
    settings_env.bootstrap_admin_username = None
    assert auth_service.bootstrap_admin(db_session, settings_env) is False


def test_bootstrap_applies_the_password_policy(db_session, settings_env):
    settings_env.bootstrap_admin_username, settings_env.bootstrap_admin_password = "root-admin", "short"
    with pytest.raises(ServiceError):
        auth_service.bootstrap_admin(db_session, settings_env)


def test_runtime_report_warns_about_registration_and_missing_key(settings_env):
    from app.core.startup import check_runtime
    settings_env.allow_public_registration, settings_env.secret_key = True, None
    warnings = " ".join(check_runtime(settings_env, check_disk=False).warnings)
    assert "ALLOW_PUBLIC_REGISTRATION" in warnings and "SECRET_KEY" in warnings


def test_purging_old_sessions_keeps_recent_ones(db_session, settings_env):
    u = mk(db_session, settings_env)
    _, old = auth_service.create_session(db_session, u, None, None, settings_env)
    _, new = auth_service.create_session(db_session, u, None, None, settings_env)
    old.expires_at = datetime.now(timezone.utc) - timedelta(days=40)
    db_session.commit()
    assert auth_service.purge_old_sessions(db_session, 30) == 1
    assert db_session.scalar(select(AuthSession).where(AuthSession.id == new.id)) is not None


def test_username_rules():
    assert auth_service.normalize_username("  Bob.Smith-1 ") == "bob.smith-1"
    for bad in ("ab", "-bad", "has space", "ünïcode", "x" * 33, "", "a/b"):
        with pytest.raises(ServiceError):
            auth_service.normalize_username(bad)


def test_the_throttle_is_bounded_and_forgets():
    t = auth_service.Throttle()
    for i in range(25000):
        t.hit(f"k{i}")
    assert len(t._hits) <= 20001
    t.reset()
    assert t.count("k1", 60) == 0


# ================================================================== camera addresses are for the people who manage cameras
def test_camera_source_addresses_are_hidden_from_roles_that_cannot_manage_cameras(client, db_session, settings_env):
    cid = client.post("/api/cameras", json={"name": "Addr", "source_type": "rtsp", "source": "rtsp://10.9.8.7:554/live"}).json()["id"]
    assert client.get(f"/api/cameras/{cid}").json()["source"] == "rtsp://10.9.8.7:554/live"
    factory = client.app.state.camera_manager._session_factory
    for role in ("operator", "analyst", "viewer", "demo_viewer"):
        c = as_role(client, role, factory, settings_env)
        assert c.get(f"/api/cameras/{cid}").json()["source"] == "", role
        assert "10.9.8.7" not in c.get("/api/cameras").text and "10.9.8.7" not in c.get("/api/live/status").text, role


def test_cached_sessions_are_dropped_the_moment_this_server_changes_them(client, anon, db_session, settings_env):
    admin, atok = make_user(client.app.state.camera_manager._session_factory, settings_env, "boss2", "admin")
    u, token = make_user(client.app.state.camera_manager._session_factory, settings_env, "dave", "operator")
    ah, h = {"Authorization": f"Bearer {atok}"}, {"Authorization": f"Bearer {token}"}
    assert anon.get("/api/auth/me", headers=h).status_code == 200            # now cached
    assert anon.get("/api/auth/me", headers=h).status_code == 200
    assert anon.patch(f"/api/admin/users/{u.id}", json={"role": "viewer"}, headers=ah).status_code == 200
    assert anon.get("/api/auth/me", headers=h).status_code == 401            # role change revokes sessions at once, not after the TTL
    u4, t4 = make_user(client.app.state.camera_manager._session_factory, settings_env, "gina", "operator")
    h4 = {"Authorization": f"Bearer {t4}"}
    assert anon.get("/api/auth/me", headers=h4).status_code == 200
    assert anon.post(f"/api/admin/users/{u4.id}/revoke-sessions", headers=ah).status_code == 200
    assert anon.get("/api/auth/me", headers=h4).status_code == 401
    u2, t2 = make_user(client.app.state.camera_manager._session_factory, settings_env, "erin", "viewer")
    h2 = {"Authorization": f"Bearer {t2}"}
    assert anon.get("/api/auth/me", headers=h2).status_code == 200
    assert anon.post("/api/auth/logout", headers=h2).status_code in (200, 204)
    assert anon.get("/api/auth/me", headers=h2).status_code == 401
    u3, t3 = make_user(client.app.state.camera_manager._session_factory, settings_env, "finn", "viewer")
    h3 = {"Authorization": f"Bearer {t3}"}
    assert anon.get("/api/auth/me", headers=h3).status_code == 200
    assert anon.patch(f"/api/admin/users/{u3.id}", json={"is_active": False}, headers=ah).status_code == 200
    assert anon.get("/api/auth/me", headers=h3).status_code == 401


def test_cache_entry_expires_after_its_ttl():
    c = auth_service.PrincipalCache()
    p = auth_service.Principal(1, "x", "viewer", False, 1)
    far = datetime.now(timezone.utc) + timedelta(hours=1)
    c.put("h", p, far, 0.05)
    assert c.get("h") == p
    time.sleep(0.08)
    assert c.get("h") is None
    c.put("h", p, far, 0)                                                    # ttl 0 disables caching
    assert c.get("h") is None
    c.put("h2", p, datetime.now(timezone.utc) - timedelta(seconds=1), 30)    # never trusted past the absolute expiry
    assert c.get("h2") is None
