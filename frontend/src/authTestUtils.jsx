// Helpers for the Milestone 12 tests: a fetch stub that behaves like the auth API, and a way to render with a given role.
import { vi } from "vitest";

export const PERMS = {
  admin: ["alert.act", "analysis.run", "analytics.view", "audit.view", "camera.manage", "camera.operate", "data.view", "incident.manage", "media.view", "report.export", "user.manage", "video.manage", "zone.manage"],
  operator: ["alert.act", "analysis.run", "analytics.view", "camera.operate", "data.view", "incident.manage", "media.view", "report.export", "video.manage", "zone.manage"],
  analyst: ["analytics.view", "data.view", "media.view", "report.export"],
  viewer: ["analytics.view", "data.view", "media.view"],
  demo_viewer: ["analytics.view", "data.view"],
};

export const makeUser = (role = "admin", extra = {}) => ({
  id: 1, username: `${role}-user`, display_name: `${role} user`, role, is_active: true, must_change_password: false,
  created_at: "2026-01-01T00:00:00Z", last_login_at: null, permissions: PERMS[role], ...extra,
});

export const json = (body, status = 200) => Promise.resolve({ ok: status < 400, status, statusText: String(status), json: () => Promise.resolve(body), text: () => Promise.resolve(JSON.stringify(body)) });

/** routes: { "GET /auth/me": body | (url, init) => body, ... }. Unlisted GETs return [] so pages render empty. */
export function stubApi(routes = {}) {
  const calls = [];
  const fn = vi.fn((url, init = {}) => {
    const path = String(url).replace(/^\/api/, "").split("?")[0];
    const key = `${(init.method || "GET").toUpperCase()} ${path}`;
    calls.push({ key, url: String(url), body: init.body ? JSON.parse(init.body) : undefined });
    const hit = routes[key];
    if (hit !== undefined) {
      const r = typeof hit === "function" ? hit(String(url), init) : hit;
      return r && typeof r.then === "function" ? r : json(r);
    }
    if (key === "GET /health") return json({ status: "ok", version: "0.1.0", model_present: true });
    if (key === "GET /alerts/summary") return json({ total: 0, active: 0, open_incidents: 0, by_severity: {}, by_status: {}, alert_types: [] });
    return json([]);
  });
  vi.stubGlobal("fetch", fn);
  fn.calls = calls;
  return fn;
}
