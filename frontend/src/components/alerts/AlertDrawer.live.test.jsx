import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../../services/api", () => ({ api: { getAlert: vi.fn(), alertAction: vi.fn(), alertSnapshotUrl: (id) => `/api/alerts/${id}/snapshot` } }));
import { api } from "../../services/api";
import { alertDetail } from "../../test/fixtures";
import AlertDrawer from "./AlertDrawer";

const show = () => render(<MemoryRouter><AlertDrawer alertId={7} onClose={() => {}} /></MemoryRouter>);
beforeEach(() => vi.resetAllMocks());

describe("alert drawer for a live-camera alert", () => {
  it("words the alert as a live event, shows the camera and session time, and has no source video", async () => {
    api.getAlert.mockResolvedValue(alertDetail({ id: 7, video_id: null, camera_id: 2, camera_name: "V02", camera_location: "Position 2 · Test yard",
      evidence: { ...alertDetail().evidence, video_id: null, video_name: null, source_video_url: null, annotated_video_url: null, camera: { name: "V02" } } }));
    show();
    expect(await screen.findByText(/live event/)).toBeInTheDocument();
    expect(screen.getByText("Camera")).toBeInTheDocument();
    expect(screen.getByText("Position 2 · Test yard")).toBeInTheDocument();
    expect(screen.getByText("Session time")).toBeInTheDocument();
    expect(screen.getByText("Live session")).toBeInTheDocument();
    expect(screen.queryByText("Video timestamp")).not.toBeInTheDocument();
    expect(screen.queryByText("Source video")).not.toBeInTheDocument();
    expect(screen.queryByText(/uploaded video/)).not.toBeInTheDocument();
    expect(screen.getByText(/captured from the camera at the moment of the event/)).toBeInTheDocument();
  });

  it("recorded alerts keep their original wording", async () => {
    api.getAlert.mockResolvedValue(alertDetail({ id: 7 }));
    show();
    expect(await screen.findByText(/analysis event/, { selector: "strong" })).toBeInTheDocument();
    expect(screen.getByText("Video timestamp")).toBeInTheDocument();
    expect(screen.getByText("Source video", { selector: "dt" })).toBeInTheDocument();
  });
});
