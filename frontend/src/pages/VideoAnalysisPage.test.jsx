import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../services/api", () => ({
  api: {
    uploadLimits: vi.fn(),
    listVideos: vi.fn(),
    uploadVideo: vi.fn(),
    deleteVideo: vi.fn(),
    videoStreamUrl: (id) => `/api/videos/${id}/stream`,
    listAnalyses: vi.fn(),
    getAnalysis: vi.fn(),
    startAnalysis: vi.fn(),
    stopAnalysis: vi.fn(),
    analysisOutputUrl: (id) => `/api/analyses/${id}/output`,
    getZoneEvents: vi.fn(),
    videoFrameUrl: (id) => `/api/videos/${id}/frame?index=0`,
    listZones: vi.fn(),
    createZone: vi.fn(),
    updateZone: vi.fn(),
    deleteZone: vi.fn(),
    getLineEvents: vi.fn(),
    listLines: vi.fn(),
    createLine: vi.fn(),
    updateLine: vi.fn(),
    deleteLine: vi.fn(),
  },
}));

import { api } from "../services/api";
import { analysis as makeAnalysis } from "../test/fixtures";
import VideoAnalysisPage from "./VideoAnalysisPage";

const LIMITS = { allowed_extensions: [".mp4", ".avi"], max_upload_size_bytes: 1024 * 1024 };
const VIDEO = {
  id: 7, original_name: "gate.mp4", size_bytes: 2048, width: 640, height: 480,
  fps: 25, frame_count: 250, duration_s: 10, created_at: "2026-11-18T05:00:00Z",
};

beforeEach(() => {
  vi.resetAllMocks();
  api.uploadLimits.mockResolvedValue(LIMITS);
  api.listVideos.mockResolvedValue([]);
  api.listAnalyses.mockResolvedValue([]);
  api.listZones.mockResolvedValue([]);
  api.listLines.mockResolvedValue([]);
  api.videoFrameUrl = (id) => `/api/videos/${id}/frame?index=0`;
  api.videoStreamUrl = (id) => `/api/videos/${id}/stream`;
  api.analysisOutputUrl = (id) => `/api/analyses/${id}/output`;
});

const pick = (file) =>
  fireEvent.change(screen.getByTestId("file-input"), { target: { files: [file] } });

describe("VideoAnalysisPage", () => {
  it("shows an empty state when there are no videos", async () => {
    render(<VideoAnalysisPage />);
    expect(await screen.findByText(/No videos yet/)).toBeInTheDocument();
    expect(screen.getByText(/Select or upload a video/)).toBeInTheDocument();
  });

  it("shows the allowed formats and size limit from the server", async () => {
    render(<VideoAnalysisPage />);
    expect(await screen.findByText(/\.mp4, \.avi · up to 1\.0 MB/)).toBeInTheDocument();
  });

  it("selecting a video shows the player, metadata and an enabled Start button", async () => {
    api.listVideos.mockResolvedValue([VIDEO]);
    const { container } = render(<VideoAnalysisPage />);
    fireEvent.click(await screen.findByText("gate.mp4"));

    const player = container.querySelector("video");
    expect(player).toHaveAttribute("src", "/api/videos/7/stream");
    expect(screen.getByText("640×480", { selector: "dd" })).toBeInTheDocument();
    expect(screen.getByText("25 fps")).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: /Start analysis/ })).toBeEnabled();
  });

  it("selecting a video loads that video's zones into the zone editor", async () => {
    api.listVideos.mockResolvedValue([VIDEO]);
    api.listZones.mockResolvedValue([{ id: 1, video_id: 7, name: "North fence", enabled: true, points: [[1, 1], [9, 1], [5, 9]] }]);
    render(<VideoAnalysisPage />);
    fireEvent.click(await screen.findByText("gate.mp4"));
    expect(await screen.findByText("North fence")).toBeInTheDocument();
    expect(api.listZones).toHaveBeenCalledWith(7);
    expect(screen.getByTestId("zone-editor")).toBeInTheDocument();
  });

  it("selecting a video loads that video's lines into the line editor", async () => {
    api.listVideos.mockResolvedValue([VIDEO]);
    api.listLines.mockResolvedValue([{ id: 1, video_id: 7, name: "East gate", enabled: true, points: [[1, 1], [9, 9]] }]);
    render(<VideoAnalysisPage />);
    fireEvent.click(await screen.findByText("gate.mp4"));
    expect(await screen.findByText("East gate")).toBeInTheDocument();
    expect(api.listLines).toHaveBeenCalledWith(7);
    expect(screen.getByTestId("line-editor")).toBeInTheDocument();
    expect(screen.getByTestId("zone-editor")).toBeInTheDocument(); // the zone editor is still there
  });

  it("the workspace shows a status strip, sectioned results and switches to the annotated output", async () => {
    api.listVideos.mockResolvedValue([VIDEO]);
    api.listAnalyses.mockResolvedValue([makeAnalysis({ id: 4, video_id: 7, zone_event_count: 0, line_event_count: 0 })]);
    render(<VideoAnalysisPage />);
    fireEvent.click(await screen.findByText("gate.mp4"));
    const strip = await screen.findByTestId("status-strip");
    expect(within(strip).getByText("completed")).toBeInTheDocument();
    expect(within(strip).getByText("Tracking on")).toBeInTheDocument();
    expect(within(strip).getByText("1 zone monitored")).toBeInTheDocument();
    expect(within(strip).getByText("1 line monitored")).toBeInTheDocument();
    expect(within(strip).getByText("33.3 fps")).toBeInTheDocument();
    for (const t of ["Detection Summary", "Tracking Summary", "Restricted Zones", "Virtual Lines", "Recent Events", "Performance"]) expect(screen.getByText(t)).toBeInTheDocument();
    expect(screen.queryByTestId("output-video")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: "Annotated output" }));
    expect(screen.getByTestId("output-video")).toHaveAttribute("src", "/api/analyses/4/output");
    expect(screen.getByRole("tab", { name: "Source video" })).toBeInTheDocument();
  });

  it("without an analysis the strip says so and there is no annotated-output tab", async () => {
    api.listVideos.mockResolvedValue([VIDEO]);
    render(<VideoAnalysisPage />);
    fireEvent.click(await screen.findByText("gate.mp4"));
    expect(await screen.findByText("not analysed")).toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: "Annotated output" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Start analysis/ })).toBeInTheDocument();
  });

  it("shows a playback warning when the browser cannot play the file", async () => {
    api.listVideos.mockResolvedValue([VIDEO]);
    const { container } = render(<VideoAnalysisPage />);
    fireEvent.click(await screen.findByText("gate.mp4"));
    fireEvent.error(container.querySelector("video"));
    expect(await screen.findByText(/cannot play this file/)).toBeInTheDocument();
  });

  it("rejects a wrong file type without calling the server", async () => {
    render(<VideoAnalysisPage />);
    await screen.findByText(/No videos yet/);
    pick(new File(["x"], "notes.txt", { type: "text/plain" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/Unsupported file type/);
    expect(api.uploadVideo).not.toHaveBeenCalled();
  });

  it("rejects an oversized file without calling the server", async () => {
    render(<VideoAnalysisPage />);
    await screen.findByText(/No videos yet/);
    const big = new File([new Uint8Array(2 * 1024 * 1024)], "big.mp4");
    pick(big);
    expect(await screen.findByRole("alert")).toHaveTextContent(/too large/);
    expect(api.uploadVideo).not.toHaveBeenCalled();
  });

  it("uploads a valid file, adds it to the list and selects it", async () => {
    api.uploadVideo.mockResolvedValue(VIDEO);
    const { container } = render(<VideoAnalysisPage />);
    await screen.findByText(/No videos yet/);
    pick(new File(["data"], "gate.mp4", { type: "video/mp4" }));

    expect(await screen.findByText('Uploaded "gate.mp4".')).toBeInTheDocument();
    expect(api.uploadVideo).toHaveBeenCalledTimes(1);
    expect(container.querySelector("video")).toHaveAttribute("src", "/api/videos/7/stream");
    expect(screen.queryByText(/No videos yet/)).not.toBeInTheDocument();
  });

  it("shows the server's error message when the upload is rejected", async () => {
    api.uploadVideo.mockRejectedValue(new Error("Invalid video: The file contains no readable video frames."));
    render(<VideoAnalysisPage />);
    await screen.findByText(/No videos yet/);
    pick(new File(["data"], "fake.mp4"));
    expect(await screen.findByRole("alert")).toHaveTextContent(/Invalid video/);
  });

  it("deletes a video after confirmation", async () => {
    api.listVideos.mockResolvedValue([VIDEO]);
    api.deleteVideo.mockResolvedValue(null);
    vi.spyOn(window, "confirm").mockReturnValue(true);
    render(<VideoAnalysisPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Delete gate.mp4" }));
    await waitFor(() => expect(api.deleteVideo).toHaveBeenCalledWith(7));
    await waitFor(() => expect(screen.queryByText("gate.mp4")).not.toBeInTheDocument());
  });

  it("does not delete when confirmation is declined", async () => {
    api.listVideos.mockResolvedValue([VIDEO]);
    vi.spyOn(window, "confirm").mockReturnValue(false);
    render(<VideoAnalysisPage />);
    fireEvent.click(await screen.findByRole("button", { name: "Delete gate.mp4" }));
    expect(api.deleteVideo).not.toHaveBeenCalled();
    expect(screen.getByText("gate.mp4")).toBeInTheDocument();
  });

  it("shows an error with a working Retry when loading fails", async () => {
    api.uploadLimits.mockRejectedValueOnce(new Error("Cannot reach the backend. Is the server running?"));
    render(<VideoAnalysisPage />);
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(/Cannot reach the backend/);

    api.uploadLimits.mockResolvedValue(LIMITS);
    api.listVideos.mockResolvedValue([VIDEO]);
    fireEvent.click(within(alert).getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("gate.mp4")).toBeInTheDocument();
  });
});
