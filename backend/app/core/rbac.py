"""Roles, permissions and the route-to-permission table (Milestone 12).

Every API route must appear in `ROUTE_PERMISSIONS`. A route that is missing is refused for everybody (fail closed), and a test fails
if one is missing, so a new endpoint can never be reachable by accident.

Roles
  ADMIN        everything, plus users, sessions and the audit log
  OPERATOR     runs the system: uploads, analyses, zones/lines, starts/stops cameras, handles alerts and incidents
  ANALYST      read-only on operations; analytics, comparison and report/export
  VIEWER       read-only, including live frames, evidence and video
  DEMO_VIEWER  what public self-registration creates: read-only lists and aggregates, no media (frames, video, evidence) and no export
"""
from __future__ import annotations

from enum import StrEnum


class Role(StrEnum):
    ADMIN = "admin"
    OPERATOR = "operator"
    ANALYST = "analyst"
    VIEWER = "viewer"
    DEMO_VIEWER = "demo_viewer"


ROLES = tuple(r.value for r in Role)
ROLE_LABELS = {"admin": "Admin", "operator": "Operator", "analyst": "Analyst", "viewer": "Viewer", "demo_viewer": "Demo viewer"}

API_PREFIX = "/api"
PUBLIC = "public"                 # no login needed
AUTHENTICATED = "authenticated"   # any logged-in user

_ALL = set(ROLES)
_NOT_DEMO = _ALL - {"demo_viewer"}
_OPS = {"admin", "operator"}

PERMISSIONS: dict[str, set[str]] = {
    "data.view": set(_ALL),                      # lists, status, alerts, incidents, results
    "analytics.view": set(_ALL),                 # aggregated analytics
    "media.view": set(_NOT_DEMO),                # frames, snapshots, video, annotated output
    "report.export": {"admin", "operator", "analyst"},
    "video.manage": set(_OPS),
    "analysis.run": set(_OPS),
    "zone.manage": set(_OPS),
    "alert.act": set(_OPS),
    "incident.manage": set(_OPS),
    "camera.operate": set(_OPS),                 # start, stop, probe
    "camera.manage": {"admin"},                  # register, edit (incl. credentials), delete, link
    "user.manage": {"admin"},
    "audit.view": {"admin"},
}


def role_permissions(role: str) -> list[str]:
    return sorted(p for p, roles in PERMISSIONS.items() if role in roles)


def has_permission(role: str, permission: str) -> bool:
    return role in PERMISSIONS.get(permission, set())


_R = ROUTE_PERMISSIONS = {}


def _add(perm: str, *routes: str) -> None:
    for r in routes:
        method, path = r.split(" ", 1)
        _R[(method, API_PREFIX + path)] = perm


_add(PUBLIC, "GET /health", "GET /health/live", "GET /health/ready", "POST /auth/login", "POST /auth/register", "GET /auth/config")
_add(AUTHENTICATED, "POST /auth/logout", "GET /auth/me", "POST /auth/change-password")
_add("data.view",
     "GET /alerts", "GET /alerts/rules", "GET /alerts/summary", "GET /alerts/{alert_id}", "GET /alerts/{alert_id}/related",
     "GET /analyses", "GET /analyses/{analysis_id}", "GET /analyses/{analysis_id}/line-events", "GET /analyses/{analysis_id}/zone-events",
     "GET /analyses/{analysis_id}/results",
     "GET /camera-links", "GET /cameras", "GET /cameras/{camera_id}", "GET /cameras/{camera_id}/lines", "GET /cameras/{camera_id}/zones",
     "GET /incidents", "GET /incidents/{incident_id}", "GET /lines/{line_id}", "GET /live/related", "GET /live/status",
     "GET /system/settings", "GET /videos", "GET /videos/limits", "GET /videos/{video_id}", "GET /videos/{video_id}/analyses",
     "GET /videos/{video_id}/lines", "GET /videos/{video_id}/zones", "GET /zones/{zone_id}")
_add("analytics.view", "GET /analytics", "GET /analytics/compare")
_add("media.view", "GET /alerts/{alert_id}/snapshot", "GET /analyses/{analysis_id}/output", "GET /cameras/{camera_id}/frame",
     "GET /cameras/{camera_id}/snapshot", "GET /videos/{video_id}/frame", "GET /videos/{video_id}/stream")
_add("report.export", "GET /analytics/export", "GET /reports/{analysis_id}")
_add("video.manage", "POST /videos", "DELETE /videos/{video_id}")
_add("analysis.run", "POST /videos/{video_id}/analyses", "POST /analyses/{analysis_id}/stop", "POST /analyses/{analysis_id}/alerts/sync")
_add("zone.manage",
     "POST /videos/{video_id}/zones", "POST /videos/{video_id}/lines", "POST /cameras/{camera_id}/zones", "POST /cameras/{camera_id}/lines",
     "PUT /zones/{zone_id}", "DELETE /zones/{zone_id}", "PUT /lines/{line_id}", "DELETE /lines/{line_id}")
_add("alert.act", "POST /alerts/{alert_id}/acknowledge", "POST /alerts/{alert_id}/resolve", "POST /alerts/{alert_id}/reopen")
_add("incident.manage", "POST /incidents", "POST /incidents/{incident_id}/acknowledge", "POST /incidents/{incident_id}/resolve",
     "POST /incidents/{incident_id}/reopen", "POST /incidents/{incident_id}/notes")
_add("camera.operate", "POST /cameras/{camera_id}/start", "POST /cameras/{camera_id}/stop", "POST /cameras/{camera_id}/probe")
_add("camera.manage", "POST /cameras", "PUT /cameras/{camera_id}", "DELETE /cameras/{camera_id}", "POST /camera-links",
     "DELETE /camera-links/{link_id}")
_add("user.manage", "GET /admin/users", "POST /admin/users", "GET /admin/users/{user_id}", "PATCH /admin/users/{user_id}",
     "POST /admin/users/{user_id}/reset-password", "POST /admin/users/{user_id}/revoke-sessions", "GET /admin/sessions")
_add("audit.view", "GET /admin/audit", "GET /admin/audit/actions")

# Routes that may be used while the account still has to choose a new password.
ALLOWED_WHILE_PASSWORD_CHANGE_REQUIRED = {("GET", "/api/auth/me"), ("POST", "/api/auth/logout"), ("POST", "/api/auth/change-password")}


def permission_for(method: str, path_format: str) -> str | None:
    return ROUTE_PERMISSIONS.get((method.upper(), path_format))
