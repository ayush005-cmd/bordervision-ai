import { render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../services/api", () => ({
  api: { listAnalyses: vi.fn(), getAnalysis: vi.fn(), startAnalysis: vi.fn(), stopAnalysis: vi.fn(), analysisOutputUrl: (id) => `/o/${id}`,
    getZoneEvents: vi.fn(), getLineEvents: vi.fn(), listAlerts: vi.fn(), syncAnalysisAlerts: vi.fn() },
}));
import { api } from "../services/api";
import { ToastProvider } from "./ui";
import { alertItem, alertList, analysis, lineEvents, zoneEvents } from "../test/fixtures";
import AnalysisPanel from "./AnalysisPanel";

const ZE = { total: 3, stored: 3, events: zoneEvents };
const LE = { total: 2, stored: 2, events: lineEvents };
const show = () => render(<MemoryRouter><ToastProvider><AnalysisPanel video={{ id: 1, original_name: "gate.mp4" }} /></ToastProvider></MemoryRouter>);

beforeEach(() => {
  vi.resetAllMocks();
  api.analysisOutputUrl = (id) => `/o/${id}`;
  api.listAnalyses.mockResolvedValue([analysis({ zone_event_count: 3, line_event_count: 2 })]);
  api.getZoneEvents.mockResolvedValue(ZE);
  api.getLineEvents.mockResolvedValue(LE);
});

describe("Recent Events ↔ alerts", () => {
  it("marks exactly the events that have an alert, with severity, and links to the alert", async () => {
    api.listAlerts.mockResolvedValue(alertList([
      alertItem({ id: 11, event_key: "1:z:1:3:enter:50" }),                                                             // first zone event (enter)
      alertItem({ id: 12, event_key: "1:l:1:3:a_to_b:70", severity: "normal", source_type: "line", kind: "line_cross" }), // first line crossing
    ]));
    show();
    const box = await screen.findByTestId("recent-events");
    await waitFor(() => expect(within(box).getAllByTestId("event-alert")).toHaveLength(2));
    const marks = within(box).getAllByTestId("event-alert");
    expect(marks.map((m) => m.dataset.alertId).sort()).toEqual(["11", "12"]);
    expect(within(marks.find((m) => m.dataset.alertId === "11")).getByText("Warning")).toBeInTheDocument();
    expect(within(marks.find((m) => m.dataset.alertId === "11")).getByRole("link", { name: /Alert #11/ })).toHaveAttribute("href", "/alerts?alert=11");
    expect(api.listAlerts).toHaveBeenCalledWith({ analysis_id: 1, limit: 200 });
    expect(within(box).getByTestId("event-alert-note")).toHaveTextContent("2 alerts generated");
    // events without an alert are still listed, unmarked; existing content is preserved
    expect(within(box).getAllByText(/Gate zone/).length).toBeGreaterThanOrEqual(3);
    expect(within(box).getByText(/Recent crossings/)).toBeInTheDocument();
  });

  it("offers to generate alerts for an analysis that has events but no alerts, and reloads after", async () => {
    api.listAlerts.mockResolvedValueOnce(alertList([])).mockResolvedValue(alertList([alertItem({ id: 5, event_key: "1:z:1:3:enter:50" })]));
    api.syncAnalysisAlerts.mockResolvedValue({ analysis_id: 1, created: 5 });
    show();
    const btn = await screen.findByRole("button", { name: /Generate alerts from its events/ });
    btn.click();
    await waitFor(() => expect(api.syncAnalysisAlerts).toHaveBeenCalledWith(1));
    await waitFor(() => expect(screen.getAllByTestId("event-alert")).toHaveLength(1));
  });

  it("still renders every event when the alerts request fails", async () => {
    api.listAlerts.mockRejectedValue(new Error("boom"));
    show();
    const box = await screen.findByTestId("recent-events");
    await waitFor(() => expect(within(box).getByText(/Recent crossings/)).toBeInTheDocument());
    expect(screen.queryByTestId("event-alert")).toBeNull();
    expect(screen.queryByTestId("event-alert-note")).toBeNull();
  });
});
