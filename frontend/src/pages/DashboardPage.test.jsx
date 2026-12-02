import { screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../services/api", () => ({ api: { listVideos: vi.fn(), listAllAnalyses: vi.fn() } }));
import { api } from "../services/api";
import { analysis, video } from "../test/fixtures";
import { renderPage } from "../test/render";
import DashboardPage from "./DashboardPage";

const kpi = (label) => within(screen.getByTestId(`kpi-${label.toLowerCase().replace(/\s+/g, "-")}`)).getByTestId("kpi-value");

beforeEach(() => {
  vi.resetAllMocks();
  localStorage.clear();
});

describe("DashboardPage", () => {
  it("computes every KPI from the real analysis records", async () => {
    api.listVideos.mockResolvedValue([video({ id: 1 }), video({ id: 2, original_name: "b.mp4" })]);
    api.listAllAnalyses.mockResolvedValue([
      analysis({ id: 2, video_id: 2, status: "running", active_tracks: 4, total_detections: 50, zone_event_count: 2, line_event_count: 1 }),
      analysis({ id: 1 }),
    ]);
    renderPage(<DashboardPage />);
    await waitFor(() => expect(kpi("Videos Analysed")).toHaveTextContent("1"));
    expect(screen.getByText("of 2 uploaded")).toBeInTheDocument();
    expect(kpi("Active Analyses")).toHaveTextContent("1");
    expect(kpi("Objects Detected")).toHaveTextContent("1,050");
    expect(kpi("Active Tracks")).toHaveTextContent("4");
    expect(kpi("Zone Events")).toHaveTextContent("10");
    expect(kpi("Line Crossings")).toHaveTextContent("6");
  });

  it("shows the real widgets: class bars, direction split, zone/line data and recent analyses", async () => {
    api.listVideos.mockResolvedValue([video()]);
    api.listAllAnalyses.mockResolvedValue([analysis()]);
    renderPage(<DashboardPage />);
    expect(await screen.findByText("Detections by class")).toBeInTheDocument();
    for (const t of ["Line crossings by direction", "Zone entries & exits", "Events per analysis", "Processing performance", "Recent analyses"]) expect(screen.getByText(t)).toBeInTheDocument();
    const legends = screen.getAllByTestId("chart-legend").map((l) => l.textContent);
    expect(legends.some((t) => /A→B\s*3/.test(t) && /B→A\s*2/.test(t))).toBe(true);
    expect(legends.some((t) => /Gate zone · peak occupancy\s*3/.test(t))).toBe(true);
    const table = screen.getByTestId("recent-analyses");
    expect(within(table).getByText("gate.mp4")).toBeInTheDocument();
    expect(within(table).getByText("33.3")).toBeInTheDocument();
    expect(within(table).getByText("completed")).toBeInTheDocument();
  });

  it("shows an honest empty state (and zeros) when nothing has been analysed", async () => {
    api.listVideos.mockResolvedValue([]);
    api.listAllAnalyses.mockResolvedValue([]);
    renderPage(<DashboardPage />);
    expect(await screen.findByText("No analyses yet")).toBeInTheDocument();
    expect(kpi("Objects Detected")).toHaveTextContent("0");
    expect(screen.queryByText("Detections by class")).not.toBeInTheDocument();
  });

  it("shows loading skeletons first and an error with retry when the backend fails", async () => {
    api.listVideos.mockRejectedValue(new Error("Cannot reach the backend. Is the server running?"));
    api.listAllAnalyses.mockRejectedValue(new Error("x"));
    renderPage(<DashboardPage />);
    expect(await screen.findByRole("alert")).toHaveTextContent(/Cannot reach the backend/);
    api.listVideos.mockResolvedValue([video()]);
    api.listAllAnalyses.mockResolvedValue([analysis()]);
    screen.getByRole("button", { name: "Retry" }).click();
    await waitFor(() => expect(kpi("Zone Events")).toHaveTextContent("8"));
  });

  it("tolerates non-array responses without crashing", async () => {
    api.listVideos.mockResolvedValue({ status: "ok" });
    api.listAllAnalyses.mockResolvedValue({ status: "ok" });
    renderPage(<DashboardPage />);
    expect(await screen.findByText("No analyses yet")).toBeInTheDocument();
  });
});
