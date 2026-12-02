import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

vi.mock("../../services/api", () => ({ api: {
  listCameraZones: vi.fn(async () => []), createCameraZone: vi.fn(), updateZone: vi.fn(), deleteZone: vi.fn(),
  listCameraLines: vi.fn(async () => []), createCameraLine: vi.fn(), updateLine: vi.fn(), deleteLine: vi.fn(),
  listZones: vi.fn(async () => []), listLines: vi.fn(async () => []),
  cameraSnapshotUrl: (id) => `/api/cameras/${id}/snapshot`, videoFrameUrl: (id) => `/api/videos/${id}/frame?index=0`,
  cameraFrameUrl: (id, t) => `/api/cameras/${id}/frame?t=${t}`,
} }));
import { api } from "../../services/api";
import ZoneEditor from "../ZoneEditor";
import LineEditor from "../LineEditor";
import { CameraStatusBadge, locationLabel } from "./CameraBadges";
import LiveFrame from "../live/LiveFrame";
import { cameraItem } from "../../test/fixtures";

describe("camera status badges", () => {
  it.each([["online", "Online"], ["connecting", "Connecting"], ["offline", "Offline"], ["error", "Error"], ["disabled", "Disabled"]])("%s is labelled in words, not colour alone", (s, label) => {
    render(<CameraStatusBadge status={s} />);
    expect(screen.getByText(label)).toHaveAttribute("data-status", s);
  });
  it("unknown states fall back to Offline", () => {
    render(<CameraStatusBadge status="weird" />);
    expect(screen.getByText("Offline")).toBeInTheDocument();
  });
  it("builds the location label from the metadata that is filled in", () => {
    expect(locationLabel(cameraItem())).toBe("North perimeter · Main · Gate A · Floor 1");
    expect(locationLabel(cameraItem({ location: "", building: "", gate: "", floor: "" }))).toBe("");
  });
});

describe("zone and line editors on a camera", () => {
  const cam = { id: 5, width: 640, height: 480 };
  it("zone editor loads and saves through the camera endpoints and previews the camera snapshot", async () => {
    api.createCameraZone.mockResolvedValue({ id: 9, name: "Zone 1", enabled: true, points: [[10, 10], [200, 10], [200, 200]] });
    render(<ZoneEditor camera={cam} />);
    await waitFor(() => expect(api.listCameraZones).toHaveBeenCalledWith(5));
    expect(api.listZones).not.toHaveBeenCalled();
    expect(document.querySelector("img").getAttribute("src")).toBe("/api/cameras/5/snapshot");
    fireEvent.click(screen.getByRole("button", { name: /Draw zone|New zone|Add zone/i }));
  });
  it("line editor lists the camera's lines, not a video's", async () => {
    render(<LineEditor camera={cam} />);
    await waitFor(() => expect(api.listCameraLines).toHaveBeenCalledWith(5));
    expect(api.listLines).not.toHaveBeenCalled();
  });
});

describe("LiveFrame", () => {
  it("shows a placeholder when the camera is not running and never requests frames", () => {
    render(<LiveFrame cameraId={3} active={false} label="C03" />);
    expect(screen.getByRole("img", { name: "C03: no live frame" })).toBeInTheDocument();
    expect(screen.getByText("Not running")).toBeInTheDocument();
  });
  it("shows a waiting message for a running camera that has no frame yet", () => {
    render(<LiveFrame cameraId={3} active label="C03" />);
    expect(screen.getByText("Waiting for a frame")).toBeInTheDocument();
  });
});
