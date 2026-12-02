import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../services/api", () => ({
  api: { listVideos: vi.fn(), listAllAnalyses: vi.fn(), getZoneEvents: vi.fn(), getLineEvents: vi.fn(), getAnalysisResultsText: vi.fn(), analytics: vi.fn(), compareAnalyses: vi.fn(), report: vi.fn(),
    reportUrl: (id, f) => `/api/reports/${id}?format=${f}`, analyticsExportUrl: (f) => `/api/analytics/export?format=${f}`, alertSnapshotUrl: (id) => `/s/${id}` },
}));
import { api } from "../services/api";
import { analysis, lineEvents, video, zoneEvents } from "../test/fixtures";
import { renderPage } from "../test/render";
import AnalyticsPage from "./AnalyticsPage";

const a1 = analysis({ id: 1, zone_event_count: 3, line_event_count: 2 });
const a2 = analysis({ id: 2, counts: { person: 100 }, track_counts: { person: 7 }, zone_stats: {}, zone_event_count: 0, zone_monitoring: false, line_stats: { 1: { name: "Fence", total: 4, a_to_b: 1, b_to_a: 3, by_class: {} } }, line_event_count: 0, fps: 20 });
const legendText = () => screen.getAllByTestId("chart-legend").map((l) => l.textContent.replace(/\s+/g, " "));

beforeEach(() => {
  vi.resetAllMocks();
  localStorage.clear();
  api.listVideos.mockResolvedValue([video()]);
  api.listAllAnalyses.mockResolvedValue([a2, a1]);
  api.getZoneEvents.mockResolvedValue({ total: 3, stored: 3, events: zoneEvents });
  api.getLineEvents.mockResolvedValue({ total: 2, stored: 2, events: lineEvents });
  api.analytics.mockResolvedValue({ kpis: { analyses: 0 } });          // M9 console: not under test here (see AnalyticsConsole.test.jsx)
});

describe("AnalyticsPage", () => {
  it("renders every requested chart from real stored data (all analyses)", async () => {
    renderPage(<AnalyticsPage />);
    for (const t of ["Detections by class", "Track counts by class", "Zone entries & exits", "Zone occupancy", "Line crossings", "A→B vs B→A", "Events over video time", "Analysis FPS"])
      expect(await screen.findByText(t)).toBeInTheDocument();
    const l = legendText();
    expect(l.some((t) => /person\s*17/.test(t) && /car\s*2/.test(t))).toBe(true); // tracks: 10 + 7, 2
    expect(l.some((t) => /A→B\s*4/.test(t) && /B→A\s*5/.test(t))).toBe(true); // lines: 3+1, 2+3
  });

  it("narrows every chart to one analysis and shows events by video time", async () => {
    renderPage(<AnalyticsPage />);
    await screen.findByText("Detections by class");
    fireEvent.change(screen.getByLabelText("Analysis scope"), { target: { value: "2" } });
    await waitFor(() => expect(legendText().some((t) => /person\s*7/.test(t) && !/car/.test(t))).toBe(true));
    expect(legendText().some((t) => /A→B\s*1/.test(t) && /B→A\s*3/.test(t))).toBe(true);
    fireEvent.change(screen.getByLabelText("Analysis scope"), { target: { value: "1" } });
    expect(await screen.findByText(/Analysis #1, bucketed by video time/)).toBeInTheDocument();
  });

  it("loads the frame-level timeline only on request, from the real results file", async () => {
    api.getAnalysisResultsText.mockResolvedValue(["", ...[0, 1, 2].map((i) => JSON.stringify({ frame: i, t: i, detections: [1, 2], tracks: [1], zone_occupancy: { 1: i } }))].join("\n"));
    renderPage(<AnalyticsPage />);
    await screen.findByText("Detections by class");
    fireEvent.change(screen.getByLabelText("Analysis scope"), { target: { value: "1" } });
    const btn = await screen.findByRole("button", { name: "Load timeline" });
    expect(api.getAnalysisResultsText).not.toHaveBeenCalled();
    fireEvent.click(btn);
    const box = await screen.findByTestId("frame-timeline");
    expect(within(box).getByText(/3 processed frames/)).toBeInTheDocument();
    expect(api.getAnalysisResultsText).toHaveBeenCalledWith(1);
  });

  it("shows an error if the results file cannot be loaded", async () => {
    api.getAnalysisResultsText.mockRejectedValue(new Error("No results file for this analysis."));
    renderPage(<AnalyticsPage />);
    await screen.findByText("Detections by class");
    fireEvent.change(screen.getByLabelText("Analysis scope"), { target: { value: "1" } });
    fireEvent.click(await screen.findByRole("button", { name: "Load timeline" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/No results file/);
  });

  it("is honest about what history the backend cannot provide", async () => {
    renderPage(<AnalyticsPage />);
    expect(await screen.findByText(/needs an event table with wall-clock timestamps/)).toBeInTheDocument();
  });

  it("shows an empty state without analyses instead of invented charts", async () => {
    api.listAllAnalyses.mockResolvedValue([]);
    renderPage(<AnalyticsPage />);
    expect(await screen.findByText("No analysis data yet")).toBeInTheDocument();
    expect(screen.queryByText("Detections by class")).not.toBeInTheDocument();
  });
});
