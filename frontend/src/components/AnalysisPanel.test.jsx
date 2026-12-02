import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../services/api", () => ({
  api: {
    listAnalyses: vi.fn(),
    getAnalysis: vi.fn(),
    startAnalysis: vi.fn(),
    stopAnalysis: vi.fn(),
    analysisOutputUrl: (id) => `/api/analyses/${id}/output`,
    getZoneEvents: vi.fn(),
    getLineEvents: vi.fn(),
  },
}));

import { api } from "../services/api";
import AnalysisPanel from "./AnalysisPanel";

const VIDEO = { id: 7, original_name: "gate.mp4" };

const queued = { id: 1, video_id: 7, status: "queued", model_name: "yolo11n.pt", device: "cpu",
  confidence: 0.35, iou: 0.5, imgsz: 640, frame_skip: 1, processed_frames: 0, skipped_frames: 0,
  total_frames: 20, progress: 0, elapsed_s: 0, fps: null, avg_inference_ms: null, counts: {},
  total_detections: 0, frames_with_detections: 0, max_in_frame: 0, error: null,
  tracking_enabled: false, tracker_name: null, active_tracks: 0, total_tracks: 0, max_active_tracks: 0,
  track_counts: {}, avg_tracking_ms: null,
  zone_monitoring: false, zones_used: [], zone_stats: {}, zone_event_count: 0,
  line_monitoring: false, lines_used: [], line_stats: {}, line_event_count: 0,
  has_output: false, has_results: false, created_at: "t", started_at: null, finished_at: null };

const running = { ...queued, status: "running", processed_frames: 8, progress: 40 };
const completed = { ...queued, status: "completed", processed_frames: 20, progress: 100, fps: 12.3,
  avg_inference_ms: 81, counts: { person: 14, car: 3 }, total_detections: 17, frames_with_detections: 10,
  max_in_frame: 3, has_output: true, has_results: true };
const failed = { ...queued, status: "failed", processed_frames: 5, error: "Detection failed: boom" };

beforeEach(() => {
  vi.resetAllMocks();
  vi.useFakeTimers({ shouldAdvanceTime: true });
  api.listAnalyses.mockResolvedValue([]);
});

afterEach(() => vi.useRealTimers());

async function tick(ms = 1000) {
  await vi.advanceTimersByTimeAsync(ms);
}

describe("AnalysisPanel", () => {
  it("shows Start analysis with no prior run", async () => {
    render(<AnalysisPanel video={VIDEO} />);
    expect(await screen.findByRole("button", { name: /Start analysis/ })).toBeInTheDocument();
    expect(screen.queryByText(/queued|running|completed/)).not.toBeInTheDocument();
  });

  it("starts an analysis and polls until completion, then shows results and the annotated video", async () => {
    api.startAnalysis.mockResolvedValue(queued);
    api.getAnalysis.mockResolvedValueOnce(running).mockResolvedValue(completed);

    render(<AnalysisPanel video={VIDEO} />);
    fireEvent.click(await screen.findByRole("button", { name: /Start analysis/ }));

    await waitFor(() => expect(api.startAnalysis).toHaveBeenCalledWith(7, { confidence: 0.35, tracking: true }));
    expect(await screen.findByText("queued")).toBeInTheDocument();

    await tick(1000);
    expect(await screen.findByText("running")).toBeInTheDocument();
    expect(screen.getByText(/40% · frame 8 \/ 20/)).toBeInTheDocument();

    await tick(1000);
    expect(await screen.findByText("completed")).toBeInTheDocument();
    expect(screen.getByText("12.3 fps (CPU)")).toBeInTheDocument();
    expect(screen.getByText(/person/)).toBeInTheDocument();
    expect(screen.getByText(/car/)).toBeInTheDocument();
    const video = document.querySelector("video");
    expect(video).toHaveAttribute("src", "/api/analyses/1/output");

    // polling stops once a final status is reached
    const callsAfterDone = api.getAnalysis.mock.calls.length;
    await tick(3000);
    expect(api.getAnalysis.mock.calls.length).toBe(callsAfterDone);
  });

  it("shows tracking stats, unique track counts and the tracked video when tracking is enabled", async () => {
    const tracked = { ...completed, tracking_enabled: true, tracker_name: "bytetrack", active_tracks: 2,
      total_tracks: 5, max_active_tracks: 3, track_counts: { person: 4, car: 1 }, avg_tracking_ms: 1.234 };
    api.listAnalyses.mockResolvedValue([tracked]);
    render(<AnalysisPanel video={VIDEO} />);
    expect(await screen.findByTestId("tracking-badge")).toHaveTextContent("Tracking enabled");
    expect(screen.getByText("Active tracks (latest frame)").nextSibling).toHaveTextContent("2");
    expect(screen.getByText("Total tracks (unique objects)").nextSibling).toHaveTextContent("5");
    expect(screen.getByText("1.2 ms/frame")).toBeInTheDocument();
    expect(screen.getByText(/Unique tracked objects by class/)).toBeInTheDocument();
    expect(screen.getByText(/Tracked annotated video/)).toBeInTheDocument();
    expect(screen.getByText(/see unique tracks below/)).toBeInTheDocument();
  });

  it("shows tracking off for a detection-only analysis and hides track stats", async () => {
    api.listAnalyses.mockResolvedValue([completed]);
    render(<AnalysisPanel video={VIDEO} />);
    expect(await screen.findByTestId("tracking-badge")).toHaveTextContent("Tracking off");
    expect(screen.queryByText(/Total tracks/)).not.toBeInTheDocument();
    expect(screen.getByText("Annotated result")).toBeInTheDocument();
  });

  it("the tracking checkbox controls what is sent when starting", async () => {
    api.startAnalysis.mockResolvedValue(queued);
    api.getAnalysis.mockResolvedValue(queued);
    render(<AnalysisPanel video={VIDEO} />);
    fireEvent.click(await screen.findByLabelText(/Track objects/));
    fireEvent.click(screen.getByRole("button", { name: /Start analysis/ }));
    await waitFor(() => expect(api.startAnalysis).toHaveBeenCalledWith(7, { confidence: 0.35, tracking: false }));
  });

  it("shows per-zone counts and ENTER/EXIT events for an analysis that monitored zones", async () => {
    const zoned = { ...completed, tracking_enabled: true, zone_monitoring: true, zone_event_count: 2,
      zones_used: [{ id: 4, name: "Gate", points: [] }],
      zone_stats: { 4: { name: "Gate", occupancy: 0, max_occupancy: 3, entries: 5, exits: 4, entries_by_class: { person: 5 } } } };
    api.listAnalyses.mockResolvedValue([zoned]);
    api.getZoneEvents.mockResolvedValue({ total: 2, stored: 2, zone_monitoring: true, events: [
      { type: "enter", zone_name: "Gate", track_id: 12, class_name: "person", frame_index: 10, timestamp_s: 1.0, reason: "debounced" },
      { type: "exit", zone_name: "Gate", track_id: 12, class_name: "person", frame_index: 90, timestamp_s: 75.5, reason: "track_ended" },
    ] });
    render(<AnalysisPanel video={VIDEO} />);
    const results = await screen.findByTestId("zone-results");
    expect(results).toHaveTextContent("Gate");
    expect(results).toHaveTextContent(/Max inside/);
    expect(await screen.findByText(/Events \(2 total\)/)).toBeInTheDocument();
    expect(screen.getByText("enter")).toBeInTheDocument();
    expect(screen.getByText("exit")).toBeInTheDocument();
    expect(screen.getAllByText("person #12")).toHaveLength(2);
    expect(screen.getByText(/1:15.5/)).toBeInTheDocument();
    expect(screen.getByText(/track ended/)).toBeInTheDocument();
    expect(api.getZoneEvents).toHaveBeenCalledWith(1);
  });

  it("does not fetch zone events while the analysis is running or when there were none", async () => {
    const base = { tracking_enabled: true, zone_monitoring: true, zones_used: [{ id: 4, name: "Gate", points: [] }],
      zone_stats: { 4: { name: "Gate", occupancy: 1, max_occupancy: 1, entries: 1, exits: 0, entries_by_class: {} } } };
    api.listAnalyses.mockResolvedValue([{ ...running, ...base, zone_event_count: 1 }]);
    api.getAnalysis.mockResolvedValue({ ...running, ...base, zone_event_count: 1 });
    const { unmount } = render(<AnalysisPanel video={VIDEO} />);
    expect(await screen.findByTestId("zone-results")).toBeInTheDocument();
    expect(api.getZoneEvents).not.toHaveBeenCalled();
    unmount();
    api.listAnalyses.mockResolvedValue([{ ...completed, ...base, zone_event_count: 0 }]);
    render(<AnalysisPanel video={VIDEO} />);
    expect(await screen.findByTestId("zone-results")).toBeInTheDocument();
    expect(api.getZoneEvents).not.toHaveBeenCalled();
  });

  it("hides the zone section when no zones were monitored", async () => {
    api.listAnalyses.mockResolvedValue([completed]);
    render(<AnalysisPanel video={VIDEO} />);
    await screen.findByText("completed");
    expect(screen.queryByTestId("zone-results")).not.toBeInTheDocument();
  });

  it("shows line-crossing totals, per-line counts and recent crossings", async () => {
    const lined = { ...completed, tracking_enabled: true, line_monitoring: true, line_event_count: 3,
      lines_used: [{ id: 1, name: "Gate", points: [] }, { id: 2, name: "Fence", points: [] }],
      line_stats: {
        1: { name: "Gate", total: 2, a_to_b: 1, b_to_a: 1, by_class: { person: { a_to_b: 1, b_to_a: 1 } } },
        2: { name: "Fence", total: 1, a_to_b: 1, b_to_a: 0, by_class: { car: { a_to_b: 1, b_to_a: 0 } } },
      } };
    api.listAnalyses.mockResolvedValue([lined]);
    api.getLineEvents.mockResolvedValue({ total: 3, stored: 3, line_monitoring: true, events: [
      { type: "line_cross", line_id: 1, line_name: "Gate", track_id: 4, class_name: "person", direction: "a_to_b", frame_index: 10, timestamp_s: 1.0 },
      { type: "line_cross", line_id: 2, line_name: "Fence", track_id: 7, class_name: "car", direction: "a_to_b", frame_index: 40, timestamp_s: 4.0 },
      { type: "line_cross", line_id: 1, line_name: "Gate", track_id: 4, class_name: "person", direction: "b_to_a", frame_index: 90, timestamp_s: 75.5 },
    ] });
    render(<AnalysisPanel video={VIDEO} />);
    const results = await screen.findByTestId("line-results");
    expect(screen.getByText("Total crossings").nextSibling).toHaveTextContent("3");
    expect(within(results).getAllByText("A→B").length).toBeGreaterThan(1);
    expect(within(results).getAllByText("Gate").length).toBeGreaterThan(0);
    expect(within(results).getAllByText("Fence").length).toBeGreaterThan(0);
    expect(screen.getByText("person 1/1")).toBeInTheDocument();
    expect(await screen.findByText(/Recent crossings \(3 total\)/)).toBeInTheDocument();
    const items = screen.getAllByRole("listitem").filter((li) => li.textContent.includes("frame"));
    expect(items[0]).toHaveTextContent("B→A"); // newest first
    expect(items[0]).toHaveTextContent("1:15.5");
    expect(api.getLineEvents).toHaveBeenCalledWith(1);
  });

  it("does not fetch line events while running or when there were none, and hides the section without lines", async () => {
    const base = { tracking_enabled: true, line_monitoring: true, lines_used: [{ id: 1, name: "Gate", points: [] }],
      line_stats: { 1: { name: "Gate", total: 1, a_to_b: 1, b_to_a: 0, by_class: {} } } };
    api.listAnalyses.mockResolvedValue([{ ...running, ...base, line_event_count: 1 }]);
    api.getAnalysis.mockResolvedValue({ ...running, ...base, line_event_count: 1 });
    const first = render(<AnalysisPanel video={VIDEO} />);
    expect(await screen.findByTestId("line-results")).toBeInTheDocument();
    expect(api.getLineEvents).not.toHaveBeenCalled();
    first.unmount();
    api.listAnalyses.mockResolvedValue([{ ...completed, ...base, line_event_count: 0 }]);
    const second = render(<AnalysisPanel video={VIDEO} />);
    expect(await screen.findByTestId("line-results")).toBeInTheDocument();
    expect(api.getLineEvents).not.toHaveBeenCalled();
    second.unmount();
    api.listAnalyses.mockResolvedValue([completed]);
    render(<AnalysisPanel video={VIDEO} />);
    await screen.findByText("completed");
    expect(screen.queryByTestId("line-results")).not.toBeInTheDocument();
  });

  it("resumes polling an analysis that was already running for this video", async () => {
    api.listAnalyses.mockResolvedValue([running]);
    api.getAnalysis.mockResolvedValue(completed);
    render(<AnalysisPanel video={VIDEO} />);
    expect(await screen.findByText("running")).toBeInTheDocument();
    await tick(1000);
    expect(await screen.findByText("completed")).toBeInTheDocument();
  });

  it("stops a running analysis", async () => {
    api.listAnalyses.mockResolvedValue([running]);
    api.stopAnalysis.mockResolvedValue({ ...running, status: "stopping" });
    render(<AnalysisPanel video={VIDEO} />);
    fireEvent.click(await screen.findByRole("button", { name: /Stop/ }));
    await waitFor(() => expect(api.stopAnalysis).toHaveBeenCalledWith(1));
    expect(await screen.findByText("stopping")).toBeInTheDocument();
  });

  it("shows the failure message and no annotated video on a failed run", async () => {
    api.listAnalyses.mockResolvedValue([failed]);
    render(<AnalysisPanel video={VIDEO} />);
    expect(await screen.findByText("failed")).toBeInTheDocument();
    expect(screen.getByText(/Detection failed: boom/)).toBeInTheDocument();
    expect(document.querySelector("video")).toBeNull();
    expect(await screen.findByRole("button", { name: /Start analysis/ })).toBeInTheDocument();
  });

  it("shows a clear message when starting is rejected (e.g. another job running)", async () => {
    api.startAnalysis.mockRejectedValue(new Error("Another analysis is already running."));
    render(<AnalysisPanel video={VIDEO} />);
    fireEvent.click(await screen.findByRole("button", { name: /Start analysis/ }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/already running/);
  });

  it("switching to a different video resets the panel", async () => {
    api.listAnalyses.mockResolvedValueOnce([completed]);
    const { rerender } = render(<AnalysisPanel video={VIDEO} />);
    expect(await screen.findByText("completed")).toBeInTheDocument();

    api.listAnalyses.mockResolvedValueOnce([]);
    rerender(<AnalysisPanel video={{ id: 9, original_name: "other.mp4" }} />);
    await waitFor(() => expect(screen.queryByText("completed")).not.toBeInTheDocument());
    expect(await screen.findByRole("button", { name: /Start analysis/ })).toBeInTheDocument();
  });
});
