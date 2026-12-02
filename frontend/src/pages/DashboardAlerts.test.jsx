import { screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../services/api", () => ({ api: { listVideos: vi.fn(), listAllAnalyses: vi.fn(), alertSummary: vi.fn(), listAlerts: vi.fn() } }));
import { api } from "../services/api";
import { alertItem, alertList, alertSummary, analysis, video } from "../test/fixtures";
import { renderPage } from "../test/render";
import DashboardPage from "./DashboardPage";

const kpi = (label) => within(screen.getByTestId(`kpi-${label.toLowerCase().replace(/\s+/g, "-")}`)).getByTestId("kpi-value");
beforeEach(() => {
  vi.resetAllMocks();
  localStorage.clear();
  api.listVideos.mockResolvedValue([video()]);
  api.listAllAnalyses.mockResolvedValue([analysis()]);
});

describe("Dashboard alert widgets", () => {
  it("shows real alert KPIs from the alert summary", async () => {
    api.alertSummary.mockResolvedValue(alertSummary({ active: 7, active_warning: 3, active_critical: 0, open_incidents: 2 }));
    api.listAlerts.mockResolvedValue(alertList([alertItem()]));
    renderPage(<DashboardPage />, { alerts: true });
    await waitFor(() => expect(kpi("Active Alerts")).toHaveTextContent("7"));
    expect(kpi("Warnings")).toHaveTextContent("3");
    expect(kpi("Critical Alerts")).toHaveTextContent("0");
    expect(kpi("Open Incidents")).toHaveTextContent("2");
    expect(screen.getByText("none are auto-assigned")).toBeInTheDocument();
  });

  it("lists the most recent alerts with severity text, video timestamp and a link to the alert", async () => {
    api.alertSummary.mockResolvedValue(alertSummary());
    api.listAlerts.mockResolvedValue(alertList([alertItem(), alertItem({ id: 2, severity: "normal", title: "Zone Exit", alert_type: "zone_exit", status: "acknowledged" })]));
    renderPage(<DashboardPage />, { alerts: true });
    const box = within(await screen.findByTestId("recent-alerts"));
    expect(await box.findByRole("link", { name: "Restricted Zone Entry" })).toHaveAttribute("href", "/alerts?alert=1");
    expect(box.getByText("Warning")).toBeInTheDocument();
    expect(box.getByText("Acknowledged")).toBeInTheDocument();
    expect(api.listAlerts).toHaveBeenCalledWith({ limit: 5, sort: "newest" });
  });

  it("shows an empty state when no alerts exist (and zero KPIs, not invented numbers)", async () => {
    api.alertSummary.mockResolvedValue(alertSummary({ total: 0, new: 0, acknowledged: 0, active: 0, active_warning: 0, warning: 0, open_incidents: 0 }));
    api.listAlerts.mockResolvedValue(alertList([]));
    renderPage(<DashboardPage />, { alerts: true });
    expect(await screen.findByTestId("recent-alerts-empty")).toHaveTextContent(/No alerts yet/);
    expect(kpi("Active Alerts")).toHaveTextContent("0");
  });

  it("hides the alert widgets entirely when the alert summary is unavailable", async () => {
    api.alertSummary.mockRejectedValue(new Error("down"));
    renderPage(<DashboardPage />, { alerts: true });
    await screen.findByTestId("kpi-grid");
    expect(screen.queryByTestId("alert-kpi-grid")).toBeNull();
  });
});
