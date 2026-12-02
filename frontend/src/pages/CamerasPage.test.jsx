import { screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../services/api", () => ({ api: { listVideos: vi.fn(), listAllAnalyses: vi.fn(), listZones: vi.fn(), listLines: vi.fn() } }));
import { api } from "../services/api";
import { analysis, video } from "../test/fixtures";
import { renderPage } from "../test/render";
import CamerasPage from "./CamerasPage";

beforeEach(() => {
  vi.resetAllMocks();
  localStorage.clear();
  api.listVideos.mockResolvedValue([video({ id: 1 }), video({ id: 2, original_name: "yard.avi", width: 768, height: 576, duration_s: 79.5 })]);
  api.listAllAnalyses.mockResolvedValue([analysis({ id: 5, video_id: 1, finished_at: new Date(Date.now() - 3 * 3600e3).toISOString() })]);
  api.listZones.mockImplementation(async (id) => (id === 1 ? [{ id: 1 }, { id: 2 }] : []));
  api.listLines.mockImplementation(async (id) => (id === 1 ? [{ id: 1 }] : []));
});

describe("CamerasPage (video sources)", () => {
  it("shows source name, type, duration, resolution, status, last analysed, zones and lines", async () => {
    renderPage(<CamerasPage />);
    const cards = await screen.findAllByTestId("source-card");
    expect(cards).toHaveLength(2);
    const c1 = within(cards[0]);
    expect(c1.getByText("gate.mp4")).toBeInTheDocument();
    expect(c1.getByText(/File upload/)).toBeInTheDocument();
    expect(c1.getByText("1280×720")).toBeInTheDocument();
    expect(c1.getByText("0:20")).toBeInTheDocument();
    expect(c1.getByText("completed")).toBeInTheDocument();
    expect(c1.getByText(/Last analysed 3 h ago/)).toBeInTheDocument();
    await waitFor(() => expect(c1.getByText("2 zones")).toBeInTheDocument());
    expect(c1.getByText("1 line")).toBeInTheDocument();
    const c2 = within(cards[1]);
    expect(c2.getByText("yard.avi")).toBeInTheDocument();
    expect(c2.getByText("not analysed")).toBeInTheDocument();
    expect(c2.getByText("Never analysed")).toBeInTheDocument();
    await waitFor(() => expect(c2.getByText("0 zones")).toBeInTheDocument());
    expect(c2.getByRole("link", { name: "Open in Video Analysis" })).toHaveAttribute("href", "/analysis?video=2");
  });

  it("points to the Cameras page for live sources instead of claiming they are unavailable", async () => {
    renderPage(<CamerasPage />);
    expect(await screen.findByText(/For RTSP \/ IP cameras, webcams and live monitoring/)).toBeInTheDocument();
    expect(screen.queryByText(/not implemented yet/)).not.toBeInTheDocument();
    const card = screen.getByTestId("live-cameras-card");
    expect(within(card).getByRole("link", { name: "Manage cameras" })).toHaveAttribute("href", "/cameras");
  });

  it("shows an empty state with no videos", async () => {
    api.listVideos.mockResolvedValue([]);
    api.listAllAnalyses.mockResolvedValue([]);
    renderPage(<CamerasPage />);
    expect(await screen.findByText("No video sources yet")).toBeInTheDocument();
  });
});
