import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../services/api", () => ({
  api: {
    listVideos: vi.fn(), listAllAnalyses: vi.fn(), listAlerts: vi.fn(), alertSummary: vi.fn(), getAlert: vi.fn(), alertAction: vi.fn(), createIncident: vi.fn(),
    alertSnapshotUrl: (id) => `/api/alerts/${id}/snapshot`,
  },
}));
import { api } from "../services/api";
import { alertDetail, alertItem, alertList, alertSummary, analysis, video } from "../test/fixtures";
import { renderPage } from "../test/render";
import AlertsPage from "./AlertsPage";

const items = [
  alertItem({ id: 1 }),
  alertItem({ id: 2, kind: "zone_exit", alert_type: "zone_exit", severity: "normal", title: "Zone Exit", description: "Person #3 left Gate zone", timestamp_s: 4.8, status: "acknowledged" }),
  alertItem({ id: 3, source_type: "line", kind: "line_cross", alert_type: "line_crossing", severity: "normal", title: "Line Crossing", source_name: "Fence", zone_id: null, line_id: 1, direction: "a_to_b", class_name: "car", track_id: 9, timestamp_s: 2.8, status: "resolved" }),
];
const show = (route = "/alerts") => renderPage(<AlertsPage />, { route, alerts: true });

beforeEach(() => {
  vi.resetAllMocks();
  localStorage.clear();
  api.alertSnapshotUrl = (id) => `/api/alerts/${id}/snapshot`;
  api.listVideos.mockResolvedValue([video()]);
  api.listAllAnalyses.mockResolvedValue([analysis()]);
  api.alertSummary.mockResolvedValue(alertSummary({ new: 1, acknowledged: 1, resolved: 1, warning: 1, critical: 0 }));
  api.listAlerts.mockResolvedValue(alertList(items));
});

describe("Alert Center", () => {
  it("shows the real summary counts and one row per alert with severity, type, zone/line, class, track, time and status", async () => {
    show();
    const rows = await screen.findAllByTestId("alert-row");
    expect(rows).toHaveLength(3);
    const s = within(screen.getByTestId("alert-summary"));
    for (const [label, n] of [["New", "1"], ["Acknowledged", "1"], ["Resolved", "1"], ["Warning", "1"], ["Critical", "0"]]) {
      await waitFor(() => expect(within(s.getByTestId(`kpi-${label.toLowerCase()}`)).getByTestId("kpi-value")).toHaveTextContent(n));
    }
    const first = within(rows[0]);
    expect(first.getByText("Warning")).toBeInTheDocument();            // severity as text, not colour only
    expect(first.getByText("Restricted zone entry")).toBeInTheDocument();
    expect(first.getByText("Gate zone")).toBeInTheDocument();
    expect(first.getByText("#3")).toBeInTheDocument();
    expect(first.getByText("New")).toBeInTheDocument();
    expect(within(rows[2]).getByText(/A→B/)).toBeInTheDocument();
    expect(screen.getByTestId("alert-count")).toHaveTextContent("3 alerts");
  });

  it("sends filters to the API and resets to the first page", async () => {
    show();
    await screen.findAllByTestId("alert-row");
    fireEvent.change(screen.getByLabelText("Severity"), { target: { value: "warning" } });
    await waitFor(() => expect(api.listAlerts).toHaveBeenLastCalledWith(expect.objectContaining({ severity: "warning", offset: 0, limit: 25 })));
    fireEvent.change(screen.getByLabelText("Status"), { target: { value: "new" } });
    fireEvent.change(screen.getByLabelText("Type"), { target: { value: "zone_exit" } });
    fireEvent.change(screen.getByLabelText("Zone"), { target: { value: "1" } });
    fireEvent.change(screen.getByLabelText("Line"), { target: { value: "1" } });
    fireEvent.change(screen.getByLabelText("Class"), { target: { value: "person" } });
    fireEvent.change(screen.getByLabelText("Analysis"), { target: { value: "1" } });
    fireEvent.change(screen.getByLabelText("Generated"), { target: { value: "24" } });
    await waitFor(() => {
      const q = api.listAlerts.mock.lastCall[0];
      expect(q).toMatchObject({ severity: "warning", status: "new", alert_type: "zone_exit", zone_id: "1", line_id: "1", class_name: "person", analysis_id: "1" });
      expect(Date.parse(q.created_from)).toBeLessThan(Date.now());
    });
    fireEvent.click(screen.getByText("Clear filters"));
    await waitFor(() => expect(api.listAlerts.mock.lastCall[0]).not.toHaveProperty("severity"));
  });

  it("shows an empty state with guidance, and a different one when filters match nothing", async () => {
    api.listAlerts.mockResolvedValue(alertList([]));
    show();
    expect(await screen.findByText("No alerts yet")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Severity"), { target: { value: "critical" } });
    expect(await screen.findByText("No alerts match these filters")).toBeInTheDocument();
  });

  it("shows an error with retry when the API fails", async () => {
    api.listAlerts.mockRejectedValueOnce(new Error("Cannot reach the backend. Is the server running?"));
    show();
    expect(await screen.findByText(/Cannot reach the backend/)).toBeInTheDocument();
    api.listAlerts.mockResolvedValue(alertList(items));
    fireEvent.click(screen.getByRole("button", { name: /retry/i }));
    expect(await screen.findAllByTestId("alert-row")).toHaveLength(3);
  });

  it("paginates with Previous/Next", async () => {
    api.listAlerts.mockResolvedValue(alertList(items, 60));
    show();
    await screen.findAllByTestId("alert-row");
    expect(screen.getByText("1–25 of 60")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Next" }));
    await waitFor(() => expect(api.listAlerts).toHaveBeenLastCalledWith(expect.objectContaining({ offset: 25 })));
  });

  it("opens the detail drawer with event info, evidence, source video and incident relation, then acknowledges and resolves", async () => {
    api.getAlert.mockResolvedValue(alertDetail());
    api.alertAction.mockImplementation((id, action) => Promise.resolve({ ...alertDetail(), status: action === "acknowledge" ? "acknowledged" : "resolved", history: [], evidence: alertDetail().evidence }));
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Restricted Zone Entry" }));
    const drawer = await screen.findByTestId("alert-drawer");
    await waitFor(() => expect(api.getAlert).toHaveBeenCalledWith(1));
    const d = within(drawer);
    expect(await screen.findByRole("dialog", { name: "Alert #1" })).toBeInTheDocument();
    expect(await d.findByText("Video timestamp")).toBeInTheDocument();
    expect(d.getByText("Video timestamp")).toBeInTheDocument();
    expect(d.getByText("Gate zone")).toBeInTheDocument();
    expect(d.getByText("person")).toBeInTheDocument();
    expect(d.getByText(/gate\.mp4/)).toBeInTheDocument();
    expect(d.getByRole("img")).toHaveAttribute("src", "/api/alerts/1/snapshot");
    expect(d.getByRole("link", { name: /Annotated video/ })).toHaveAttribute("href", "/api/analyses/1/output#t=0");
    expect(d.getByRole("link", { name: /Source video/ })).toHaveAttribute("href", expect.stringContaining("/api/videos/1/stream"));
    expect(d.getByText(/Not part of an incident/)).toBeInTheDocument();
    expect(d.getByText(/not a threat assessment/)).toBeInTheDocument();
    expect(d.queryByRole("button", { name: "Reopen" })).toBeNull();

    fireEvent.click(d.getByRole("button", { name: /Acknowledge/ }));
    await waitFor(() => expect(api.alertAction).toHaveBeenCalledWith(1, "acknowledge"));
    await waitFor(() => expect(d.queryByRole("button", { name: /Acknowledge/ })).toBeNull());
    fireEvent.click(d.getByRole("button", { name: /Resolve/ }));
    await waitFor(() => expect(api.alertAction).toHaveBeenLastCalledWith(1, "resolve"));
    expect(await d.findByRole("button", { name: /Reopen/ })).toBeInTheDocument();
    expect(api.alertSummary.mock.calls.length).toBeGreaterThan(1);            // summary refreshed after a change
  });

  it("falls back to the video link when the evidence frame cannot be rendered", async () => {
    api.getAlert.mockResolvedValue(alertDetail());
    show("/alerts?alert=1");
    const img = await screen.findByRole("img");
    fireEvent.error(img);
    expect(await screen.findByText(/evidence frame could not be rendered/)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Annotated video/ })).toBeInTheDocument();
  });

  it("shows the incident relation of an alert", async () => {
    api.getAlert.mockResolvedValue(alertDetail({ incident_id: 4, incident: { id: 4, title: "Gate activity", status: "open", severity: "warning" } }));
    show("/alerts?alert=1");
    expect(await screen.findByRole("link", { name: /#4 Gate activity/ })).toHaveAttribute("href", "/incidents/4");
  });

  it("creates an incident from selected alerts of the same analysis", async () => {
    api.createIncident.mockResolvedValue({ id: 9 });
    show();
    await screen.findAllByTestId("alert-row");
    const create = screen.getByRole("button", { name: /Create incident/ });
    expect(create).toBeDisabled();
    fireEvent.click(screen.getByLabelText("Select alert 1"));
    fireEvent.click(screen.getByLabelText("Select alert 2"));
    fireEvent.click(screen.getByRole("button", { name: /Create incident \(2\)/ }));
    fireEvent.change(screen.getByPlaceholderText(/north gate/), { target: { value: "Gate activity" } });
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Create incident" }));
    await waitFor(() => expect(api.createIncident).toHaveBeenCalledWith({ alert_ids: [1, 2], title: "Gate activity" }));
  });

  it("blocks incident creation across analyses", async () => {
    api.listAlerts.mockResolvedValue(alertList([alertItem({ id: 1, analysis_id: 1 }), alertItem({ id: 2, analysis_id: 2 })]));
    show();
    await screen.findAllByTestId("alert-row");
    fireEvent.click(screen.getByLabelText("Select alert 1"));
    fireEvent.click(screen.getByLabelText("Select alert 2"));
    expect(screen.getByRole("button", { name: /Create incident/ })).toBeDisabled();
  });

  it("the filter bar can be collapsed on small screens (toggle present and reflects state)", async () => {
    show();
    await screen.findAllByTestId("alert-row");
    const toggle = screen.getByRole("button", { name: /Filters/ });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(screen.getByTestId("alert-filters")).toHaveClass("hidden", "lg:grid");
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByTestId("alert-filters")).toHaveClass("grid");
  });
});
