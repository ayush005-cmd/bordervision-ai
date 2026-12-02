import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import Root from "./Root";
import LiveFrame from "./components/live/LiveFrame";
import { AuthProvider } from "./hooks/useAuth";
import { json, makeUser, stubApi } from "./authTestUtils";

const renderRoot = (path) => render(<MemoryRouter initialEntries={[path]}><Root /></MemoryRouter>);
beforeEach(() => localStorage.clear());
afterEach(() => vi.restoreAllMocks());

const CAMERA = { id: 1, name: "Gate", location: "North", building: "", gate: "", floor: "", source_type: "http", source: "http://10.0.0.5/s", has_credentials: false,
  enabled: true, status: "offline", running: false, width: 640, height: 480, settings: {}, zone_count: 0, line_count: 0, last_seen_at: null, last_error: null };
const LIVE = { cameras: { total: 1, enabled: 1, running: 0, online: 0 }, aggregate: {}, limits: { max_live_cameras: 6 }, pressure: { level: "normal" }, resources: {} };

async function cameraPageAs(role) {
  stubApi({ "GET /auth/me": () => json(makeUser(role)), "GET /cameras": [CAMERA], "GET /live/status": LIVE, "GET /camera-links": [] });
  renderRoot("/cameras");
  return screen.findByTestId("camera-card");
}

describe("camera page offers only what the role may do", () => {
  it("admin: add, edit, delete, start, test, zones", async () => {
    await cameraPageAs("admin");
    expect(screen.getByRole("button", { name: /Add camera/ })).toBeInTheDocument();
    for (const name of ["Start", "Test connection", "Zones and lines", "Edit", "Disable"]) expect(screen.getByRole("button", { name })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Delete Gate" })).toBeInTheDocument();
  });
  it("operator: start/test/zones but no add, edit, disable, delete", async () => {
    await cameraPageAs("operator");
    for (const name of ["Start", "Test connection", "Zones and lines"]) expect(screen.getByRole("button", { name })).toBeInTheDocument();
    for (const name of [/Add camera/, "Edit", "Disable", "Delete Gate"]) expect(screen.queryByRole("button", { name })).not.toBeInTheDocument();
  });
  it.each(["analyst", "viewer", "demo_viewer"])("%s: read-only, no camera buttons at all", async (role) => {
    await cameraPageAs(role);
    const card = screen.getByTestId("camera-card");
    expect(within(card).queryAllByRole("button")).toHaveLength(0);
    expect(screen.queryByRole("button", { name: /Add camera/ })).not.toBeInTheDocument();
  });
  it("viewers cannot link or unlink cameras", async () => {
    stubApi({ "GET /auth/me": () => json(makeUser("viewer")), "GET /cameras": [CAMERA, { ...CAMERA, id: 2, name: "Yard" }], "GET /live/status": LIVE,
      "GET /camera-links": [{ id: 1, camera_a_id: 1, camera_b_id: 2, max_gap_s: 30 }] });
    renderRoot("/cameras");
    await screen.findByTestId("links-panel");
    expect(screen.queryByRole("form", { name: "Link cameras" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Remove link/ })).not.toBeInTheDocument();
  });
});

describe("alerts and incidents", () => {
  const ALERT = { id: 5, analysis_id: 1, severity: "warning", status: "new", alert_type: "restricted_zone_entry", title: "Zone entry", description: "Person entered", class_name: "person",
    track_id: 3, source_type: "zone", source_name: "yard", frame_index: 4, timestamp_s: 2, created_at: "2026-01-01T00:00:00Z", incident: null, history: [], evidence: { annotated_video_url: "/api/analyses/1/output" },
    video_id: 1, incident_id: null };
  const alertRoutes = (role) => ({ "GET /auth/me": () => json(makeUser(role)), "GET /alerts": { items: [ALERT], total: 1, limit: 50, offset: 0 }, "GET /alerts/5": ALERT });

  it("an operator can acknowledge and sees the evidence frame", async () => {
    stubApi(alertRoutes("operator"));
    renderRoot("/alerts?alert=5");
    expect(await screen.findByRole("button", { name: /Acknowledge/ })).toBeInTheDocument();
    expect(screen.getByTestId("evidence").querySelector("img")).toBeTruthy();
  });
  it("a viewer sees the evidence but has no action buttons or incident button", async () => {
    stubApi(alertRoutes("viewer"));
    renderRoot("/alerts?alert=5");
    await screen.findByTestId("alert-drawer");
    await screen.findByRole("heading", { name: "Zone entry" });
    expect(screen.queryByRole("button", { name: /Acknowledge|Resolve|Reopen/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Create incident/ })).not.toBeInTheDocument();
    expect(screen.getByTestId("evidence").querySelector("img")).toBeTruthy();
  });
  it("a demo viewer gets no evidence image, no annotated-video link and no actions", async () => {
    stubApi(alertRoutes("demo_viewer"));
    renderRoot("/alerts?alert=5");
    await screen.findByTestId("alert-drawer");
    expect(await screen.findByTestId("no-media")).toHaveTextContent(/not available for your role/);
    expect(screen.getByTestId("evidence").querySelector("img")).toBeNull();
    expect(screen.queryByText("Annotated video")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Acknowledge|Resolve|Reopen/ })).not.toBeInTheDocument();
  });
  it("an operator sees the Create incident button, an analyst does not", async () => {
    stubApi(alertRoutes("operator"));
    const first = renderRoot("/alerts");
    expect(await screen.findByRole("button", { name: /Create incident/ })).toBeInTheDocument();
    first.unmount();
    stubApi(alertRoutes("analyst"));
    renderRoot("/alerts");
    await screen.findByTestId("alert-count");
    expect(screen.queryByRole("button", { name: /Create incident/ })).not.toBeInTheDocument();
  });
});

describe("video analysis and analytics", () => {
  const VIDEO = { id: 1, original_name: "yard.mp4", size_bytes: 1000, width: 64, height: 48, fps: 10, frame_count: 20, duration_s: 2, created_at: "2026-01-01T00:00:00Z" };
  const base = (role) => ({ "GET /auth/me": () => json(makeUser(role)), "GET /videos": [VIDEO], "GET /videos/limits": { allowed_extensions: [".mp4"], max_upload_size_bytes: 1e6 }, "GET /analyses": [] });

  it("an operator can upload and delete; the player is shown", async () => {
    stubApi(base("operator"));
    renderRoot("/analysis");
    expect(await screen.findByRole("button", { name: "Delete yard.mp4" })).toBeInTheDocument();
    expect(screen.getAllByText(/Upload/i).length).toBeGreaterThan(0);
  });
  it("a viewer cannot upload or delete, and sees no zone editor", async () => {
    stubApi(base("viewer"));
    renderRoot("/analysis");
    fireEvent.click(await screen.findByText("yard.mp4"));
    await screen.findByText(/Resolution/);
    expect(screen.queryByRole("button", { name: "Delete yard.mp4" })).not.toBeInTheDocument();
    expect(screen.queryByText("Save zone")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Start analysis/ })).not.toBeInTheDocument();
  });
  it("a demo viewer never gets a request for the video file", async () => {
    const fetch = stubApi(base("demo_viewer"));
    renderRoot("/analysis");
    fireEvent.click(await screen.findByText("yard.mp4"));
    expect(await screen.findByTestId("no-media")).toBeInTheDocument();
    expect(document.querySelector("video")).toBeNull();
    expect(fetch.calls.some((c) => c.url.includes("/stream") || c.url.includes("/frame"))).toBe(false);
  });
});

describe("live frames", () => {
  it("are not requested for a role without media access", () => {
    const created = [];
    const Real = globalThis.Image;
    globalThis.Image = class { set src(v) { created.push(v); } };
    stubApi({ "GET /auth/me": () => json(makeUser("demo_viewer")) });
    render(<AuthProvider><LiveFrame cameraId={1} active label="Gate" /></AuthProvider>);
    // the provider is still loading the user, so nothing may be requested before the role is known
    expect(created).toEqual([]);
    globalThis.Image = Real;
  });
  it("show a clear message for demo viewers once the role is known", async () => {
    stubApi({ "GET /auth/me": () => json(makeUser("demo_viewer")) });
    render(<AuthProvider><LiveFrame cameraId={1} active label="Gate" /></AuthProvider>);
    expect(await screen.findByText(/not available for your role/i)).toBeInTheDocument();
  });
});

describe("admin pages", () => {
  const USERS = { items: [makeUser("admin", { id: 1, username: "root" }), { ...makeUser("viewer"), id: 2, username: "vera", display_name: "Vera" }],
    roles: [{ value: "admin", label: "Admin" }, { value: "operator", label: "Operator" }, { value: "analyst", label: "Analyst" }, { value: "viewer", label: "Viewer" }, { value: "demo_viewer", label: "Demo viewer" }] };

  it("creates a user and shows the temporary password once", async () => {
    const fetch = stubApi({ "GET /auth/me": () => json(makeUser("admin", { id: 1, username: "root" })), "GET /admin/users": USERS,
      "POST /admin/users": { id: 3, username: "newop", role: "operator", temporary_password: "Abcd1234Efgh5678" } });
    renderRoot("/admin/users");
    await screen.findByLabelText("Users");
    fireEvent.change(screen.getByLabelText("Username"), { target: { value: "newop" } });
    fireEvent.change(screen.getByLabelText("Role"), { target: { value: "operator" } });
    fireEvent.click(screen.getByRole("button", { name: "Create user" }));
    expect(await screen.findByTestId("temp-password")).toHaveTextContent("Abcd1234Efgh5678");
    expect(fetch.calls.find((c) => c.key === "POST /admin/users").body).toEqual({ username: "newop", role: "operator" });
    fireEvent.click(screen.getByRole("button", { name: "Done" }));
    expect(screen.queryByTestId("temp-password")).not.toBeInTheDocument();
  });

  it("changes a role, deactivates and ends sessions through the API", async () => {
    const fetch = stubApi({ "GET /auth/me": () => json(makeUser("admin", { id: 1, username: "root" })), "GET /admin/users": USERS,
      "PATCH /admin/users/2": { ...USERS.items[1], role: "operator" }, "POST /admin/users/2/revoke-sessions": { revoked: 1 } });
    renderRoot("/admin/users");
    const row = await screen.findByTestId("user-row-vera");
    fireEvent.change(within(row).getByLabelText("Role of vera"), { target: { value: "operator" } });
    await waitFor(() => expect(fetch.calls.some((c) => c.key === "PATCH /admin/users/2" && c.body.role === "operator")).toBe(true));
    fireEvent.click(within(row).getByRole("button", { name: "Deactivate" }));
    await waitFor(() => expect(fetch.calls.some((c) => c.key === "PATCH /admin/users/2" && c.body.is_active === false)).toBe(true));
    fireEvent.click(within(row).getByRole("button", { name: /End sessions/ }));
    await waitFor(() => expect(fetch.calls.some((c) => c.key === "POST /admin/users/2/revoke-sessions")).toBe(true));
  });

  it("shows the server's refusal (e.g. the last admin) instead of pretending it worked", async () => {
    stubApi({ "GET /auth/me": () => json(makeUser("admin", { id: 1, username: "root" })), "GET /admin/users": USERS,
      "PATCH /admin/users/1": () => json({ detail: "There must always be at least one active admin." }, 409) });
    renderRoot("/admin/users");
    const row = await screen.findByTestId("user-row-root");
    fireEvent.click(within(row).getByRole("button", { name: "Deactivate" }));
    expect(await screen.findByText("There must always be at least one active admin.")).toBeInTheDocument();
  });

  it("audit log lists entries and filters by outcome", async () => {
    const entries = [{ id: 2, ts: "2026-01-01T10:00:00Z", actor: "root", role: "admin", action: "user.create", target_type: "user", target_id: "3", outcome: "success", detail: { role: "operator" } },
      { id: 1, ts: "2026-01-01T09:00:00Z", actor: "vera", role: "viewer", action: "access.denied", target_type: "", target_id: "", outcome: "denied", detail: { needs: "camera.operate" } }];
    const fetch = stubApi({ "GET /auth/me": () => json(makeUser("admin")), "GET /admin/audit": (url) => ({ items: url.includes("outcome=denied") ? [entries[1]] : entries, total: 2, limit: 25, offset: 0 }),
      "GET /admin/audit/actions": { actions: ["access.denied", "user.create"] } });
    renderRoot("/admin/audit");
    const table = await screen.findByRole("table", { name: "Audit log" });
    expect(within(table).getByText("user.create")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Outcome"), { target: { value: "denied" } });
    await waitFor(() => expect(within(screen.getByRole("table", { name: "Audit log" })).queryByText("user.create")).not.toBeInTheDocument());
    expect(within(screen.getByRole("table", { name: "Audit log" })).getByText("access.denied")).toBeInTheDocument();
    expect(fetch.calls.some((c) => c.url.includes("outcome=denied"))).toBe(true);
  });
});
