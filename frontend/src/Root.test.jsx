import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import Root from "./Root";
import { json, makeUser, stubApi } from "./authTestUtils";

const renderRoot = (path = "/") => render(<MemoryRouter initialEntries={[path]}><Root /></MemoryRouter>);
const notSignedIn = () => json({ detail: "Authentication required.", code: "not_authenticated" }, 401);

beforeEach(() => localStorage.clear());
afterEach(() => vi.restoreAllMocks());

describe("sign-in gate", () => {
  it("shows a checking state first and requests nothing but the session check", async () => {
    let release;
    const fetch = stubApi({ "GET /auth/me": () => new Promise((r) => { release = () => r({ ok: true, status: 200, json: async () => makeUser("admin") }); }) });
    renderRoot();
    expect(screen.getByText(/Checking session/)).toBeInTheDocument();
    expect(fetch.calls.map((c) => c.key)).toEqual(["GET /auth/me"]);       // no data requests before the user is known
    release();
    await waitFor(() => expect(screen.getByTestId("user-menu")).toBeInTheDocument());
  });

  it("signed-out visitors see the login page and no application data is requested", async () => {
    const fetch = stubApi({ "GET /auth/me": notSignedIn, "GET /auth/config": { registration_enabled: true, password_min_length: 10 } });
    renderRoot("/alerts");
    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeInTheDocument();
    expect(screen.queryByText("Live Monitoring")).not.toBeInTheDocument();
    expect(fetch.calls.some((c) => c.key === "GET /alerts" || c.key === "GET /cameras")).toBe(false);
  });

  it("logs in with the typed credentials and shows the app with the role badge", async () => {
    const fetch = stubApi({
      "GET /auth/me": notSignedIn, "GET /auth/config": { registration_enabled: false, password_min_length: 10 },
      "POST /auth/login": { user: makeUser("operator"), expires_at: "x" },
    });
    renderRoot();
    await screen.findByRole("heading", { name: "Sign in" });
    fireEvent.change(screen.getByLabelText("Username"), { target: { value: "operator-user" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "a-long-password" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => expect(screen.getByTestId("role-badge")).toHaveTextContent("Operator"));
    expect(fetch.calls.find((c) => c.key === "POST /auth/login").body).toEqual({ username: "operator-user", password: "a-long-password" });
  });

  it("shows the server's message for a wrong password and stays on the form", async () => {
    stubApi({ "GET /auth/me": notSignedIn, "GET /auth/config": { registration_enabled: false }, "POST /auth/login": () => json({ detail: "Invalid username or password." }, 401) });
    renderRoot();
    await screen.findByRole("heading", { name: "Sign in" });
    fireEvent.change(screen.getByLabelText("Username"), { target: { value: "x-user" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "wrong-password" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid username or password.");
    expect(screen.getByRole("heading", { name: "Sign in" })).toBeInTheDocument();
  });

  it("public registration offers only the demo viewer and sends no role", async () => {
    const fetch = stubApi({
      "GET /auth/me": notSignedIn, "GET /auth/config": { registration_enabled: true, password_min_length: 10 },
      "POST /auth/register": { id: 9, username: "visitor", role: "demo_viewer" },
      "POST /auth/login": { user: makeUser("demo_viewer"), expires_at: "x" },
    });
    renderRoot();
    fireEvent.click(await screen.findByRole("button", { name: "Create a demo account" }));
    expect(screen.getByText(/read-only/i)).toBeInTheDocument();
    expect(screen.queryByLabelText("Role")).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Username"), { target: { value: "visitor" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "a-long-password" } });
    fireEvent.click(screen.getByRole("button", { name: "Create account" }));
    await waitFor(() => expect(screen.getByTestId("role-badge")).toHaveTextContent("Demo viewer"));
    const body = fetch.calls.find((c) => c.key === "POST /auth/register").body;
    expect(Object.keys(body).sort()).toEqual(["password", "username"]);
  });

  it("hides the sign-up button when registration is disabled", async () => {
    stubApi({ "GET /auth/me": notSignedIn, "GET /auth/config": { registration_enabled: false } });
    renderRoot();
    await screen.findByRole("heading", { name: "Sign in" });
    expect(screen.queryByRole("button", { name: "Create a demo account" })).not.toBeInTheDocument();
  });

  it("an account that must change its password sees only that form until it does", async () => {
    let user = makeUser("operator", { must_change_password: true });
    const fetch = stubApi({ "GET /auth/me": () => json(user), "POST /auth/change-password": () => { user = makeUser("operator"); return json({ ok: true }); } });
    renderRoot();
    expect(await screen.findByRole("heading", { name: /Choose a new password/ })).toBeInTheDocument();
    expect(screen.queryByText("Live Monitoring")).not.toBeInTheDocument();
    expect(fetch.calls.some((c) => c.key === "GET /cameras")).toBe(false);
    fireEvent.change(screen.getByLabelText("Temporary password"), { target: { value: "temp-password-1" } });
    fireEvent.change(screen.getByLabelText("New password"), { target: { value: "a-new-long-password" } });
    fireEvent.change(screen.getByLabelText("Repeat new password"), { target: { value: "a-new-long-password" } });
    fireEvent.click(screen.getByRole("button", { name: "Change password" }));
    await waitFor(() => expect(screen.getByTestId("user-menu")).toBeInTheDocument());
    expect(fetch.calls.find((c) => c.key === "POST /auth/change-password").body).toEqual({ current_password: "temp-password-1", new_password: "a-new-long-password" });
  });

  it("refuses mismatching new passwords without calling the server", async () => {
    const fetch = stubApi({ "GET /auth/me": () => json(makeUser("viewer", { must_change_password: true })) });
    renderRoot();
    await screen.findByRole("heading", { name: /Choose a new password/ });
    fireEvent.change(screen.getByLabelText("Temporary password"), { target: { value: "temp-password-1" } });
    fireEvent.change(screen.getByLabelText("New password"), { target: { value: "a-new-long-password" } });
    fireEvent.change(screen.getByLabelText("Repeat new password"), { target: { value: "different-password" } });
    fireEvent.click(screen.getByRole("button", { name: "Change password" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("do not match");
    expect(fetch.calls.some((c) => c.key === "POST /auth/change-password")).toBe(false);
  });

  it("when the session ends mid-use (a 401 from any call) the login page returns with an explanation", async () => {
    let expired = false;
    stubApi({ "GET /auth/me": () => json(makeUser("admin")), "GET /cameras": () => (expired ? json({ detail: "Authentication required." }, 401) : json([])),
      "GET /auth/config": { registration_enabled: false } });
    renderRoot("/cameras");
    await screen.findByTestId("user-menu");
    expired = true;
    const { api } = await import("./services/api");
    await api.listCameras().catch(() => {});
    expect(await screen.findByText(/session ended/i)).toBeInTheDocument();
  });

  it("signing out calls the server and returns to the login page", async () => {
    const fetch = stubApi({ "GET /auth/me": () => json(makeUser("analyst")), "POST /auth/logout": { ok: true }, "GET /auth/config": { registration_enabled: false } });
    renderRoot();
    fireEvent.click(await screen.findByRole("button", { name: "Sign out" }));
    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeInTheDocument();
    expect(fetch.calls.some((c) => c.key === "POST /auth/logout")).toBe(true);
  });
});

describe("navigation follows the role", () => {
  const nav = () => within(screen.getAllByRole("navigation", { name: "Main" })[0]);
  it.each([
    ["admin", true], ["operator", false], ["analyst", false], ["viewer", false], ["demo_viewer", false],
  ])("%s %s see the admin pages", async (role, sees) => {
    stubApi({ "GET /auth/me": () => json(makeUser(role)) });
    renderRoot();
    await screen.findByTestId("user-menu");
    expect(nav().queryByText("Users") !== null).toBe(sees);
    expect(nav().queryByText("Audit log") !== null).toBe(sees);
    expect(nav().getByText("Dashboard")).toBeInTheDocument();
  });

  it("a non-admin who opens an admin URL sees an explanation and nothing is requested", async () => {
    const fetch = stubApi({ "GET /auth/me": () => json(makeUser("operator")) });
    renderRoot("/admin/users");
    expect(await screen.findByText("Your role cannot open this page")).toBeInTheDocument();
    expect(fetch.calls.some((c) => c.key.startsWith("GET /admin"))).toBe(false);
  });
});
