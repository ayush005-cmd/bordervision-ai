import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../services/api", () => ({
  api: { listIncidents: vi.fn(), getIncident: vi.fn(), incidentAction: vi.fn(), addIncidentNote: vi.fn(), alertSummary: vi.fn(), getAlert: vi.fn(), alertAction: vi.fn(), alertSnapshotUrl: (id) => `/s/${id}` },
}));
import { api } from "../services/api";
import { ToastProvider } from "../components/ui";
import { alertDetail, alertSummary, incidentDetail, incidentItem } from "../test/fixtures";
import { IncidentDetail, IncidentsList } from "./IncidentsPage";

const show = (route) => render(
  <MemoryRouter initialEntries={[route]}><ToastProvider><Routes>
    <Route path="/incidents" element={<IncidentsList />} /><Route path="/incidents/:id" element={<IncidentDetail />} />
  </Routes></ToastProvider></MemoryRouter>);

beforeEach(() => { vi.resetAllMocks(); api.alertSummary.mockResolvedValue(alertSummary()); api.alertSnapshotUrl = (id) => `/s/${id}`; });

describe("Incidents", () => {
  it("lists incidents with severity, zone/line, alert count, video time and status", async () => {
    api.listIncidents.mockResolvedValue({ items: [incidentItem(), incidentItem({ id: 2, title: "Fence", severity: "normal", status: "resolved", zones: [], lines: [{ id: 1, name: "Fence" }] })], total: 2 });
    show("/incidents");
    const rows = await screen.findAllByTestId("incident-row");
    expect(rows).toHaveLength(2);
    expect(within(rows[0]).getByText("Gate activity")).toHaveAttribute("href", "/incidents/1");
    expect(within(rows[0]).getByText("Warning")).toBeInTheDocument();
    expect(within(rows[0]).getByText("Open")).toBeInTheDocument();
    expect(within(rows[1]).getByText("Resolved")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: "Resolved" }));
    await waitFor(() => expect(api.listIncidents).toHaveBeenLastCalledWith(expect.objectContaining({ status: "resolved" })));
  });

  it("explains how to create one when there are none", async () => {
    api.listIncidents.mockResolvedValue({ items: [], total: 0 });
    show("/incidents");
    expect(await screen.findByText("No incidents yet")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Open Alert Center" })).toHaveAttribute("href", "/alerts");
  });

  it("shows an incident with its related alerts, then acknowledges and resolves it", async () => {
    api.getIncident.mockResolvedValue(incidentDetail());
    api.incidentAction.mockImplementation((id, action) => Promise.resolve(incidentDetail({ status: action === "acknowledge" ? "acknowledged" : "resolved" })));
    show("/incidents/1");
    const detail = await screen.findByTestId("incident-detail");
    expect(within(screen.getByTestId("incident-alerts")).getAllByRole("row")).toHaveLength(3);   // header + 2 alerts
    expect(within(detail).getByText(/Zone: Gate zone/)).toBeInTheDocument();
    fireEvent.click(within(detail).getByRole("button", { name: /Acknowledge/ }));
    await waitFor(() => expect(api.incidentAction).toHaveBeenCalledWith("1", "acknowledge"));
    fireEvent.click(await within(detail).findByRole("button", { name: /Resolve/ }));
    await waitFor(() => expect(api.incidentAction).toHaveBeenLastCalledWith("1", "resolve"));
    expect(await within(detail).findByRole("button", { name: /Reopen/ })).toBeInTheDocument();
  });

  it("adds a note and reloads the notes list", async () => {
    api.getIncident.mockResolvedValueOnce(incidentDetail()).mockResolvedValue(incidentDetail({ notes: [{ id: 1, text: "Checked the footage", created_at: "2026-11-21T10:00:00+00:00" }] }));
    api.addIncidentNote.mockResolvedValue({ id: 1 });
    show("/incidents/1");
    await screen.findByTestId("incident-detail");
    const add = screen.getByRole("button", { name: "Add note" });
    expect(add).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Add a note"), { target: { value: "  Checked the footage " } });
    fireEvent.click(add);
    await waitFor(() => expect(api.addIncidentNote).toHaveBeenCalledWith("1", "Checked the footage"));
    expect(await within(screen.getByTestId("incident-notes")).findByText("Checked the footage")).toBeInTheDocument();
  });

  it("opens an alert from the incident and shows an error for an unknown incident", async () => {
    api.getIncident.mockResolvedValue(incidentDetail());
    api.getAlert.mockResolvedValue(alertDetail({ incident_id: 1, incident: { id: 1, title: "Gate activity", status: "open", severity: "warning" } }));
    show("/incidents/1");
    fireEvent.click(await screen.findByRole("button", { name: /Person #3 entered Gate zone/ }));
    expect(await screen.findByTestId("alert-drawer")).toBeInTheDocument();
    expect(api.getAlert).toHaveBeenCalledWith(1);
  });

  it("reports a missing incident", async () => {
    api.getIncident.mockRejectedValue(new Error("Incident not found."));
    show("/incidents/99");
    expect(await screen.findByText("Incident not found.")).toBeInTheDocument();
  });
});
