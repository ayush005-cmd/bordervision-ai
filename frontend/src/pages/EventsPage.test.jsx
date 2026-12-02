import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../services/api", () => ({ api: { listVideos: vi.fn(), listAllAnalyses: vi.fn(), getZoneEvents: vi.fn(), getLineEvents: vi.fn() } }));
import { api } from "../services/api";
import { analysis, lineEvents, video, zoneEvents } from "../test/fixtures";
import { renderPage } from "../test/render";
import { filterEvents } from "./EventsPage";
import EventsPage from "./EventsPage";
import { normalizeEvents } from "../hooks/useEvents";

beforeEach(() => {
  vi.resetAllMocks();
  localStorage.clear();
  api.listVideos.mockResolvedValue([video()]);
  api.listAllAnalyses.mockResolvedValue([analysis({ zone_event_count: 3, line_event_count: 2 })]);
  api.getZoneEvents.mockResolvedValue({ total: 3, stored: 3, events: zoneEvents });
  api.getLineEvents.mockResolvedValue({ total: 2, stored: 2, events: lineEvents });
});

const rows = () => screen.getAllByTestId("event-row");
const chip = (name) => screen.getByRole("button", { name: new RegExp(`^${name}`) });

describe("events normalisation and severity rules", () => {
  it("maps real backend events to categories with rule-based severity (no invented threats)", () => {
    const ev = normalizeEvents(analysis(), "gate.mp4", zoneEvents, lineEvents);
    expect(ev).toHaveLength(5);
    expect(ev.filter((e) => e.kind === "zone_enter").every((e) => e.severity === "warning")).toBe(true);
    expect(ev.filter((e) => e.kind !== "zone_enter").every((e) => e.severity === "normal")).toBe(true);
    expect(ev.some((e) => e.severity === "critical")).toBe(false);
    const line = ev.find((e) => e.kind === "line_cross");
    expect(line).toMatchObject({ sourceName: "Fence", direction: "a_to_b", trackId: 3, className: "person", frame: 70, timestamp: 2.8 });
  });
  it("filterEvents combines filters with AND", () => {
    const ev = normalizeEvents(analysis(), "v", zoneEvents, lineEvents);
    const f = { kinds: new Set(), severities: new Set(), source: "", cls: "", analysis: "", direction: "", track: "" };
    expect(filterEvents(ev, { ...f, cls: "car" })).toHaveLength(1);
    expect(filterEvents(ev, { ...f, source: "Fence", direction: "b_to_a" })).toHaveLength(1);
    expect(filterEvents(ev, { ...f, kinds: new Set(["zone_enter", "zone_exit"]), track: "#3" })).toHaveLength(2);
    expect(filterEvents(ev, { ...f, analysis: "99" })).toHaveLength(0);
  });
});

describe("EventsPage", () => {
  it("lists all stored zone and line events with details, newest video-time first", async () => {
    renderPage(<EventsPage />);
    await waitFor(() => expect(rows()).toHaveLength(5));
    expect(screen.getByTestId("event-count")).toHaveTextContent("5 of 5 events");
    expect(within(rows()[0]).getByText("Zone entry")).toBeInTheDocument(); // t=8.0s car entering is the latest
    expect(within(rows()[0]).getByText("#9")).toBeInTheDocument();
  });

  it("filters by event type, severity, direction, class, zone/line, analysis and track ID", async () => {
    renderPage(<EventsPage />);
    await waitFor(() => expect(rows()).toHaveLength(5));
    fireEvent.click(chip("Zone entry"));
    expect(rows()).toHaveLength(2);
    expect(screen.getByTestId("event-count")).toHaveTextContent("2 of 5");
    fireEvent.click(chip("Zone entry")); // toggle off
    fireEvent.click(chip("Line crossing"));
    expect(rows()).toHaveLength(2);
    fireEvent.click(chip("B→A"));
    expect(rows()).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(rows()).toHaveLength(5);
    fireEvent.click(chip("Warning"));
    expect(rows()).toHaveLength(2);
    fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));
    fireEvent.change(screen.getByLabelText("Object class"), { target: { value: "car" } });
    expect(rows()).toHaveLength(1);
    fireEvent.change(screen.getByLabelText("Object class"), { target: { value: "" } });
    fireEvent.change(screen.getByLabelText("Zone / line"), { target: { value: "Fence" } });
    expect(rows()).toHaveLength(2);
    fireEvent.change(screen.getByLabelText("Zone / line"), { target: { value: "" } });
    fireEvent.change(screen.getByLabelText("Track ID"), { target: { value: "3" } });
    expect(rows()).toHaveLength(3);
    fireEvent.change(screen.getByLabelText("Analysis"), { target: { value: "1" } });
    expect(rows()).toHaveLength(3);
  });

  it("'Critical' is shown but disabled: no rule can assign it", async () => {
    renderPage(<EventsPage />);
    await waitFor(() => expect(rows()).toHaveLength(5));
    expect(screen.getByRole("button", { name: /^Critical/ })).toBeDisabled();
    expect(screen.getByText(/not a threat assessment/)).toBeInTheDocument();
  });

  it("shows a no-match state with a way back", async () => {
    renderPage(<EventsPage />);
    await waitFor(() => expect(rows()).toHaveLength(5));
    fireEvent.change(screen.getByLabelText("Track ID"), { target: { value: "999" } });
    expect(screen.getByText("No events match these filters")).toBeInTheDocument();
  });

  it("opens an event detail dialog with track, frame, time, direction and points", async () => {
    renderPage(<EventsPage />);
    await waitFor(() => expect(rows()).toHaveLength(5));
    fireEvent.click(chip("Line crossing"));
    fireEvent.click(chip("A→B"));
    fireEvent.click(rows()[0]);
    const dlg = screen.getByRole("dialog", { name: "Event details" });
    const d = within(dlg);
    expect(d.getByText("#3")).toBeInTheDocument();
    expect(d.getByText("70")).toBeInTheDocument();
    expect(d.getByText("0:02.8")).toBeInTheDocument();
    expect(d.getByText("1.5, 1.5 px")).toBeInTheDocument();
    expect(d.getByText(/Recorded as Normal/)).toBeInTheDocument();
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("explains that a Warning is not a threat determination", async () => {
    renderPage(<EventsPage />);
    await waitFor(() => expect(rows()).toHaveLength(5));
    fireEvent.click(chip("Warning"));
    fireEvent.click(rows()[0]);
    expect(screen.getByText(/not a determination of intent or threat/)).toBeInTheDocument();
  });

  it("switches to a timeline grouped by analysis in video-time order", async () => {
    renderPage(<EventsPage />);
    await waitFor(() => expect(rows()).toHaveLength(5));
    fireEvent.click(screen.getByRole("tab", { name: "Timeline" }));
    const items = screen.getAllByTestId("timeline-item");
    expect(items).toHaveLength(5);
    expect(screen.getByText("Analysis #1")).toBeInTheDocument();
    expect(items[0]).toHaveTextContent("0:02.0"); // earliest first inside the group
    expect(items[4]).toHaveTextContent("0:08.0");
  });

  it("shows an empty state when no analysis produced events, and does not fetch event lists", async () => {
    api.listAllAnalyses.mockResolvedValue([analysis({ zone_event_count: 0, line_event_count: 0 })]);
    renderPage(<EventsPage />);
    expect(await screen.findByText("No events recorded yet")).toBeInTheDocument();
    expect(api.getZoneEvents).not.toHaveBeenCalled();
    expect(api.getLineEvents).not.toHaveBeenCalled();
  });

  it("reports an event-loading failure", async () => {
    api.getZoneEvents.mockRejectedValue(new Error("boom"));
    renderPage(<EventsPage />);
    expect(await screen.findByRole("alert")).toHaveTextContent("boom");
  });
});
