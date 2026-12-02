import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../services/api", () => ({ api: {
  listCameras: vi.fn(), liveStatus: vi.fn(), listAlerts: vi.fn(), liveRelated: vi.fn(), relatedForAlert: vi.fn(), getAlert: vi.fn(), alertSummary: vi.fn(),
  cameraFrameUrl: (id, t) => `/api/cameras/${id}/frame?t=${t}`, alertSnapshotUrl: (id) => `/api/alerts/${id}/snapshot`,
} }));
import { api } from "../services/api";
import { alertList, cameraItem, liveAlert, liveStatus, runningCamera } from "../test/fixtures";
import { renderPage } from "../test/render";
import LiveMonitoringPage from "./LiveMonitoringPage";

const CAMS = () => [runningCamera({ id: 1, name: "C01" }), runningCamera({ id: 2, name: "C02", location: "Yard" }), cameraItem({ id: 3, name: "C03", status: "offline" }),
  cameraItem({ id: 4, name: "C04", status: "error", last_error: "boom" }), cameraItem({ id: 5, name: "C05", enabled: false, status: "disabled" })];

beforeEach(() => {
  vi.resetAllMocks();
  localStorage.clear();
  api.listCameras.mockResolvedValue(CAMS());
  api.liveStatus.mockResolvedValue(liveStatus({ cameras: { total: 5, enabled: 4, running: 2, online: 2, connecting: 0, offline: 1, error: 1, disabled: 1 } }));
  api.listAlerts.mockResolvedValue(alertList([liveAlert({ id: 11 }), liveAlert({ id: 12, camera_id: 2, camera_name: "C02", camera_location: "Yard", severity: "normal", alert_type: "line_crossing", kind: "line_cross", source_name: "Gate line", status: "acknowledged" })]));
  api.liveRelated.mockResolvedValue({ pairs: [], total: 0, disclaimer: "Related Activity compares time, class and configured links. It does not confirm that the same individual or vehicle appeared on both cameras." });
  api.alertSummary.mockResolvedValue({});
});

const tiles = async () => await screen.findAllByTestId("camera-tile");

describe("LiveMonitoringPage", () => {
  it("shows one tile per enabled camera with name, location, status, FPS, tracks and a recent-event indicator", async () => {
    renderPage(<LiveMonitoringPage />);
    const all = await tiles();
    expect(all).toHaveLength(4);                                   // default 4-up layout; the disabled camera is not monitored
    const t = within(all[0]);
    expect(t.getByText("C01")).toBeInTheDocument();
    expect(t.getByText(/North perimeter/)).toBeInTheDocument();
    expect(t.getByText("Online")).toBeInTheDocument();
    expect(t.getByText("7.9")).toBeInTheDocument();
    expect(t.getByTestId("tile-recent-event")).toHaveTextContent(/zone enter · person/);
    expect(all[0]).toHaveAttribute("data-status", "online");
    expect(all[2]).toHaveAttribute("data-status", "offline");
    expect(all[3]).toHaveAttribute("data-status", "error");
    expect(within(all[2]).getByText("Not running")).toBeInTheDocument();
    expect(within(all[3]).getByText("Error")).toBeInTheDocument();
  });

  it("switches between 1, 2, 4 and all layouts and remembers the choice", async () => {
    renderPage(<LiveMonitoringPage />);
    await tiles();
    const grid = () => screen.getByTestId("camera-grid");
    fireEvent.click(screen.getByRole("tab", { name: "1" }));
    expect(screen.getAllByTestId("camera-tile")).toHaveLength(1);
    expect(grid()).toHaveAttribute("data-layout", "1");
    fireEvent.click(screen.getByRole("tab", { name: "2" }));
    expect(screen.getAllByTestId("camera-tile")).toHaveLength(2);
    fireEvent.click(screen.getByRole("tab", { name: "All" }));
    expect(screen.getAllByTestId("camera-tile")).toHaveLength(4);
    expect(localStorage.getItem("bordervision.live.layout.v1")).toBe("all");
  });

  it("selecting a tile opens a larger detail view with that camera's own metrics", async () => {
    renderPage(<LiveMonitoringPage />);
    const all = await tiles();
    fireEvent.click(all[1]);
    const d = await screen.findByTestId("camera-detail");
    expect(within(d).getByText("C02")).toBeInTheDocument();
    expect(within(d).getByText("Yard · Main · Gate A · Floor 1 · HTTP (MJPEG)", { exact: false })).toBeInTheDocument();
    expect(within(d).getByText("Latency")).toBeInTheDocument();
    expect(within(d).getByText("95 ms (max 180)")).toBeInTheDocument();
    expect(within(d).getByText("Dropped frames")).toBeInTheDocument();
    expect(within(d).getByTestId("recent-events")).toHaveTextContent(/person #4/);
    expect(all[1]).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(all[1]);                                       // toggles back
    await waitFor(() => expect(screen.queryByTestId("camera-detail")).not.toBeInTheDocument());
  });

  it("a stopped camera's detail explains how to start it and a failed one shows its error", async () => {
    renderPage(<LiveMonitoringPage />, { route: "/live?camera=4" });
    const d = await screen.findByTestId("camera-detail");
    expect(within(d).getByText("boom")).toBeInTheDocument();
    expect(within(d).getByText(/This camera is not running/)).toBeInTheDocument();
  });

  it("summarises how many cameras are in each state", async () => {
    renderPage(<LiveMonitoringPage />);
    expect(await screen.findByTestId("live-summary")).toHaveTextContent("2 online · 0 connecting · 1 offline · 1 error · 1 disabled");
  });

  it("selecting a camera narrows the unified stream to it", async () => {
    renderPage(<LiveMonitoringPage />);
    const all = await tiles();
    await waitFor(() => expect(api.listAlerts).toHaveBeenCalled());
    fireEvent.click(all[1]);
    await waitFor(() => expect(api.listAlerts.mock.calls.at(-1)[0]).toMatchObject({ scope: "live", camera_id: "2" }));
  });

  it("explains an empty state, and a missing camera list", async () => {
    api.listCameras.mockResolvedValue([]);
    renderPage(<LiveMonitoringPage />);
    expect(await screen.findByText("No cameras registered")).toBeInTheDocument();
  });

  it("when every camera is disabled it says so", async () => {
    api.listCameras.mockResolvedValue([cameraItem({ id: 5, name: "C05", enabled: false, status: "disabled" })]);
    renderPage(<LiveMonitoringPage />);
    expect(await screen.findByText("No enabled cameras")).toBeInTheDocument();
  });

  it("shows possible related events for the selected camera with the non-identity disclaimer", async () => {
    api.liveRelated.mockResolvedValue({ total: 1, disclaimer: "Related Activity compares time, class and configured links. It does not confirm that the same individual or vehicle appeared on both cameras.",
      pairs: [{ a: liveAlert({ id: 11 }), b: liveAlert({ id: 12, camera_id: 2, camera_name: "C02" }), gap_s: 12, basis: ["Cameras C01 and C02 are linked by an operator (window 30s)", "Same object class: person"] }] });
    renderPage(<LiveMonitoringPage />, { route: "/live?camera=1" });
    const r = await screen.findByTestId("related-pairs");
    expect(r).toHaveTextContent("Possible Related Event");
    expect(r).toHaveTextContent("12s apart");
    expect(r).toHaveTextContent("Same object class: person");
    expect(r).toHaveTextContent(/does not confirm that the same individual/);
    expect(r.textContent).not.toMatch(/confirmed|same person/i);
    expect(api.liveRelated).toHaveBeenCalledWith({ minutes: 30, camera_id: 1 });
  });
});

describe("unified stream", () => {
  it("lists live alerts with camera, location, type, class, track, severity and status", async () => {
    renderPage(<LiveMonitoringPage />);
    const rows = await screen.findAllByTestId("stream-row");
    expect(rows).toHaveLength(2);
    expect(within(rows[0]).getByText("C01")).toBeInTheDocument();
    expect(within(rows[0]).getByText(/North perimeter · Main/)).toBeInTheDocument();
    expect(within(rows[0]).getByText("Restricted zone entry")).toBeInTheDocument();
    expect(within(rows[0]).getByText("person")).toBeInTheDocument();
    expect(within(rows[0]).getByText("#3")).toBeInTheDocument();
    expect(within(rows[0]).getByText("Warning")).toBeInTheDocument();
    expect(within(rows[1]).getByText("Acknowledged")).toBeInTheDocument();
    expect(within(rows[1]).getByText("C02")).toBeInTheDocument();
    expect(api.listAlerts.mock.calls[0][0]).toMatchObject({ scope: "live", limit: 50 });
  });

  it("filters by camera, event type, severity, status and time through the API", async () => {
    renderPage(<LiveMonitoringPage />);
    await screen.findAllByTestId("stream-row");
    const f = screen.getByTestId("stream-filters");
    const last = () => api.listAlerts.mock.calls.at(-1)[0];
    fireEvent.change(within(f).getByLabelText("Camera"), { target: { value: "2" } });
    await waitFor(() => expect(last()).toMatchObject({ camera_id: "2" }));
    fireEvent.change(within(f).getByLabelText("Event type"), { target: { value: "line_crossing" } });
    await waitFor(() => expect(last()).toMatchObject({ alert_type: "line_crossing" }));
    fireEvent.change(within(f).getByLabelText("Severity"), { target: { value: "warning" } });
    await waitFor(() => expect(last()).toMatchObject({ severity: "warning" }));
    fireEvent.change(within(f).getByLabelText("Status"), { target: { value: "new" } });
    await waitFor(() => expect(last()).toMatchObject({ status: "new" }));
    fireEvent.change(within(f).getByLabelText("Time"), { target: { value: "1" } });
    await waitFor(() => expect(typeof last().created_from).toBe("string"));
    expect(last()).toMatchObject({ scope: "live", camera_id: "2", alert_type: "line_crossing", severity: "warning", status: "new" });
    fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    await waitFor(() => expect(last().camera_id).toBeUndefined());
  });

  it("shows an empty state that distinguishes 'no alerts' from 'nothing matches'", async () => {
    api.listAlerts.mockResolvedValue(alertList([]));
    renderPage(<LiveMonitoringPage />);
    expect(await screen.findByText("No live alerts")).toBeInTheDocument();
    expect(screen.getByText(/Alerts appear here when a running camera/)).toBeInTheDocument();
    fireEvent.change(within(screen.getByTestId("stream-filters")).getByLabelText("Severity"), { target: { value: "critical" } });
    expect(await screen.findByText("Nothing matches these filters.")).toBeInTheDocument();
  });

  it("opens Related Activity for an alert and words it as correlation, never identity", async () => {
    api.relatedForAlert.mockResolvedValue({ alert_id: 11, related: [{ alert: liveAlert({ id: 12, camera_id: 2, camera_name: "C02" }), gap_s: -8, basis: ["Cameras are linked by an operator", "Same object class: person"] }],
      disclaimer: "Related Activity compares time, class and configured links. It does not confirm that the same individual or vehicle appeared on both cameras." });
    renderPage(<LiveMonitoringPage />);
    await screen.findAllByTestId("stream-row");
    fireEvent.click(screen.getByRole("button", { name: "Related activity for alert 11" }));
    const r = await screen.findByTestId("related-activity");
    expect(r).toHaveTextContent("Possible Related Event · C02");
    expect(r).toHaveTextContent("8s before this alert");
    expect(r).toHaveTextContent(/does not confirm/);
    expect(r.textContent).not.toMatch(/same person|confirmed/i);
    expect(api.relatedForAlert).toHaveBeenCalledWith(11);
  });

  it("explains why a camera has no related activity", async () => {
    api.relatedForAlert.mockResolvedValue({ alert_id: 11, related: [], note: "This camera is not linked to another camera, so no related activity is evaluated.", disclaimer: "d" });
    renderPage(<LiveMonitoringPage />);
    await screen.findAllByTestId("stream-row");
    fireEvent.click(screen.getByRole("button", { name: "Related activity for alert 11" }));
    expect(await screen.findByText(/not linked to another camera/)).toBeInTheDocument();
  });

  it("reports an alert API failure", async () => {
    api.listAlerts.mockRejectedValue(new Error("Cannot reach the backend. Is the server running?"));
    renderPage(<LiveMonitoringPage />);
    expect(await screen.findAllByText(/Cannot reach the backend/)).not.toHaveLength(0);
  });
});
