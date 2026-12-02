import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../../services/api", () => ({ api: { alertSummary: vi.fn(), systemSettings: vi.fn() } }));
import { api } from "../../services/api";
import { AlertsProvider } from "../../hooks/useAlerts";
import Layout from "../Layout";
import { ToastProvider } from "../ui";
import { THEMES } from "../../theme/themes";
import { ThemeProvider } from "../../theme/ThemeProvider";
import SettingsPage from "../../pages/SettingsPage";
import { alertSummary } from "../../test/fixtures";
import { AlertStatusBadge, SeverityBadge } from "./AlertBadges";

const css = readFileSync(resolve(process.cwd(), "src/theme/themes.css"), "utf8");   // the real token file
const block = (id) => css.match(new RegExp(`\\[data-theme="${id}"\\]\\s*\\{([^}]*)\\}`))?.[1] || "";
const token = (b, name) => b.match(new RegExp(`--${name}:\\s*(#[0-9a-fA-F]{6})`))?.[1];
const lum = (hex) => { const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4)); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
const contrast = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };

describe("severity presentation across all themes", () => {
  it.each(THEMES.map((t) => t.id))("%s: severity badges carry an icon AND text, and warning differs from critical", (id) => {
    document.documentElement.setAttribute("data-theme", id);
    const { container } = render(<><SeverityBadge severity="normal" /><SeverityBadge severity="warning" /><SeverityBadge severity="critical" /></>);
    const badges = [...container.querySelectorAll("[data-severity]")];
    expect(badges.map((b) => b.textContent)).toEqual(["Normal", "Warning", "Critical"]);
    badges.forEach((b) => expect(b.querySelector("svg")).not.toBeNull());
    const icons = badges.map((b) => b.querySelector("svg").getAttribute("class"));
    expect(new Set(icons).size).toBe(3);                                   // three distinct shapes, not three colours
    expect(new Set(badges.map((b) => b.className)).size).toBe(3);
    const b = block(id);
    const [warn, danger] = [token(b, "warning"), token(b, "danger")];
    expect(warn && danger && warn.toLowerCase() !== danger.toLowerCase()).toBe(true);   // warning must not look like the emergency colour
  });

  it.each(THEMES.map((t) => t.id))("%s: severity tones have enough contrast against the surface (>= 3:1 for UI components)", (id) => {
    const b = block(id);
    const surface = token(b, "card-solid") || token(b, "surface") || token(b, "bg");
    expect(surface, `no surface token found for ${id}`).toBeTruthy();
    for (const t of ["info", "warning", "danger"]) {
      const c = token(b, t);
      expect(c).toBeTruthy();
      expect(contrast(c, surface), `${id} ${t} on ${surface}`).toBeGreaterThanOrEqual(3);
    }
  });

  it("status badges show text labels", () => {
    render(<><AlertStatusBadge status="new" /><AlertStatusBadge status="acknowledged" /><AlertStatusBadge status="resolved" /></>);
    ["New", "Acknowledged", "Resolved"].forEach((t) => expect(screen.getByText(t)).toBeInTheDocument());
  });
});

describe("navigation badge", () => {
  beforeEach(() => { vi.resetAllMocks(); localStorage.clear(); vi.stubGlobal("fetch", vi.fn(() => Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve([]) }))); });
  afterEach(() => vi.unstubAllGlobals());
  const shell = () => render(<MemoryRouter><ThemeProvider><ToastProvider><AlertsProvider><Layout /></AlertsProvider></ToastProvider></ThemeProvider></MemoryRouter>);

  it("shows the active alert count next to Alerts and links the Alerts and Incidents pages", async () => {
    api.alertSummary.mockResolvedValue(alertSummary({ active: 12 }));
    shell();
    const badge = (await screen.findAllByTestId("nav-alert-badge"))[0];
    expect(badge).toHaveTextContent("12");
    expect(badge).toHaveAccessibleName("12 active alerts");
    expect(screen.getAllByRole("link", { name: /^Alerts/ })[0]).toHaveAttribute("href", "/alerts");
    expect(screen.getAllByRole("link", { name: "Incidents" })[0]).toHaveAttribute("href", "/incidents");
  });

  it("shows no badge when nothing is active", async () => {
    api.alertSummary.mockResolvedValue(alertSummary({ active: 0 }));
    shell();
    await waitFor(() => expect(api.alertSummary).toHaveBeenCalled());
    expect(screen.queryByTestId("nav-alert-badge")).toBeNull();
  });
});

describe("browser notifications (real polling, opt-in)", () => {
  class FakeNotification {
    static permission = "granted";
    static requestPermission = vi.fn(() => Promise.resolve("granted"));
    static shown = [];
    constructor(title, opts) { FakeNotification.shown.push({ title, ...opts }); }
  }
  beforeEach(() => {
    vi.resetAllMocks(); localStorage.clear(); FakeNotification.shown = []; FakeNotification.permission = "granted";
    FakeNotification.requestPermission = vi.fn(() => Promise.resolve("granted"));
    vi.stubGlobal("Notification", FakeNotification);
    api.systemSettings.mockResolvedValue({ alerts: { min_severity: "normal", max_incident_alerts: 200, rules: [{ id: "restricted_zone_entry", event: "zone_enter", title: "Restricted Zone Entry", severity: "warning", summary: "x" }] } });
  });
  afterEach(() => vi.unstubAllGlobals());

  it("is off by default; once enabled it notifies only when polling sees MORE new alerts", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    try {
      api.alertSummary.mockResolvedValue(alertSummary({ new: 1 }));
      render(<MemoryRouter><ThemeProvider><ToastProvider><AlertsProvider><SettingsPage /></AlertsProvider></ToastProvider></ThemeProvider></MemoryRouter>);
      await act(async () => { await vi.advanceTimersByTimeAsync(50); });
      fireEvent.click(screen.getByRole("tab", { name: "Alerts" }));
      const box = await screen.findByLabelText(/Notify me when new alerts/);
      expect(box).not.toBeChecked();
      expect(screen.getByTestId("alert-rules")).toHaveTextContent("Restricted Zone Entry");
      await act(async () => { await vi.advanceTimersByTimeAsync(10000); });
      expect(FakeNotification.shown).toHaveLength(0);                 // disabled: nothing shown
      fireEvent.click(box);
      await act(async () => { await vi.advanceTimersByTimeAsync(10000); });
      expect(box).toBeChecked();
      expect(localStorage.getItem("bordervision.notifications.v1")).toBe("1");
      expect(FakeNotification.shown).toHaveLength(0);                 // same count as before: no notification
      api.alertSummary.mockResolvedValue(alertSummary({ new: 3 }));
      await act(async () => { await vi.advanceTimersByTimeAsync(10000); });
      expect(FakeNotification.shown).toHaveLength(1);
      expect(FakeNotification.shown[0].title).toBe("Alert generated");
      expect(FakeNotification.shown[0].body).toMatch(/2 new alerts/);
      expect(FakeNotification.shown[0].body).not.toMatch(/live|CCTV/i);
    } finally { vi.useRealTimers(); }
  });

  it("explains when notifications are blocked or unsupported and cannot be enabled", async () => {
    FakeNotification.permission = "denied";
    api.alertSummary.mockResolvedValue(alertSummary());
    render(<MemoryRouter><ThemeProvider><ToastProvider><AlertsProvider><SettingsPage /></AlertsProvider></ToastProvider></ThemeProvider></MemoryRouter>);
    fireEvent.click(screen.getByRole("tab", { name: "Alerts" }));
    expect(await screen.findByLabelText(/Notify me when new alerts/)).toBeDisabled();
    expect(screen.getByTestId("notification-status")).toHaveTextContent(/blocked/);
  });
});
