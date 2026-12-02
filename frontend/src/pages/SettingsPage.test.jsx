import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../services/api", () => ({ api: { systemSettings: vi.fn() } }));
import { api } from "../services/api";
import { STORAGE_KEY, THEMES } from "../theme/themes";
import { ThemeProvider } from "../theme/ThemeProvider";
import SettingsPage from "./SettingsPage";

const SETTINGS = {
  app: { name: "AI Video Analytics Platform", version: "0.1.0", log_format: "text" },
  analysis: { model: "yolo11n.pt", model_present: true, confidence_threshold: 0.35, iou_threshold: 0.5, inference_size: 640, frame_skip: 1, device: "cpu", allowed_classes: ["person", "car"] },
  tracking: { enabled_by_default: true, tracker: "ByteTrack", track_high_thresh: 0.5, track_low_thresh: 0.1, new_track_thresh: 0.6, track_buffer: 30, match_thresh: 0.8, fuse_score: true, duplicate_iou: 0.7, history_length: 30 },
  zones: { enter_frames: 3, exit_frames: 3, max_zones_per_video: 20, max_stored_zone_events: 1000 },
  lines: { margin_px: 4, highlight_frames: 10, max_lines_per_video: 10, max_stored_line_events: 1000 },
  system: { max_upload_size_mb: 500, database: "sqlite", cors_origins: ["http://localhost:5173"] },
};
const renderSettings = () => render(<ThemeProvider><SettingsPage /></ThemeProvider>);

beforeEach(() => {
  vi.resetAllMocks();
  localStorage.clear();
  api.systemSettings.mockResolvedValue(SETTINGS);
});

describe("SettingsPage", () => {
  it("offers all seven themes with previews and marks the active one", () => {
    renderSettings();
    const group = screen.getByRole("radiogroup", { name: "Theme" });
    expect(within(group).getAllByRole("radio")).toHaveLength(7);
    expect(screen.getByRole("radio", { name: "Classic Dark" })).toBeChecked();
    expect(screen.getByText("Active")).toBeInTheDocument();
  });

  it("switching the theme applies it to the document and persists it", () => {
    renderSettings();
    for (const t of THEMES) {
      fireEvent.click(screen.getByRole("radio", { name: t.label }));
      expect(document.documentElement).toHaveAttribute("data-theme", t.id);
      expect(screen.getByRole("radio", { name: t.label })).toBeChecked();
    }
    expect(JSON.parse(localStorage.getItem(STORAGE_KEY)).theme).toBe("high-contrast");
  });

  it("changes density and animation preference", () => {
    renderSettings();
    fireEvent.click(screen.getByRole("tab", { name: "Compact" }));
    expect(document.documentElement).toHaveAttribute("data-density", "compact");
    fireEvent.click(screen.getByRole("tab", { name: "Reduced" }));
    expect(document.documentElement).toHaveAttribute("data-motion", "reduced");
    expect(JSON.parse(localStorage.getItem(STORAGE_KEY))).toMatchObject({ density: "compact", motion: "reduced" });
  });

  it("shows the real server configuration per section, read-only", async () => {
    renderSettings();
    fireEvent.click(screen.getByRole("tab", { name: "Analysis" }));
    const vals = await screen.findByTestId("settings-values");
    expect(within(vals).getByText("yolo11n.pt")).toBeInTheDocument();
    expect(within(vals).getByText("0.35")).toBeInTheDocument();
    expect(within(vals).getByText("person, car")).toBeInTheDocument();
    expect(screen.getByText(/Read-only/)).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: "Tracking" }));
    expect(within(screen.getByTestId("settings-values")).getByText("ByteTrack")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: "Zones" }));
    expect(within(screen.getByTestId("settings-values")).getByText("Enter debounce")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: "Lines" }));
    expect(within(screen.getByTestId("settings-values")).getByText("Side margin (px)")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("tab", { name: "System" }));
    const sys = within(screen.getByTestId("settings-values"));
    expect(sys.getByText("sqlite")).toBeInTheDocument();
    expect(sys.queryByText(/password|secret|api[_ ]key|sqlite:/i)).not.toBeInTheDocument();
  });

  it("shows an error with retry when settings cannot be loaded", async () => {
    api.systemSettings.mockRejectedValueOnce(new Error("Cannot reach the backend. Is the server running?"));
    renderSettings();
    fireEvent.click(screen.getByRole("tab", { name: "Tracking" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/Cannot reach the backend/);
    fireEvent.click(screen.getByRole("button", { name: "Retry" }));
    await waitFor(() => expect(screen.getByTestId("settings-values")).toBeInTheDocument());
  });
});
