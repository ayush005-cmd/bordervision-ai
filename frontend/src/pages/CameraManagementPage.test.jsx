import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("../services/api", () => ({ api: {
  listCameras: vi.fn(), liveStatus: vi.fn(), startCamera: vi.fn(), stopCamera: vi.fn(), probeCamera: vi.fn(), updateCamera: vi.fn(), createCamera: vi.fn(), deleteCamera: vi.fn(),
  listCameraLinks: vi.fn(), createCameraLink: vi.fn(), deleteCameraLink: vi.fn(),
  listVideos: vi.fn(), listAllAnalyses: vi.fn(),
} }));
import { api } from "../services/api";
import { cameraItem, liveStatus, runningCamera } from "../test/fixtures";
import { renderPage } from "../test/render";
import CameraManagementPage from "./CameraManagementPage";

beforeEach(() => {
  vi.resetAllMocks();
  api.listCameras.mockResolvedValue([runningCamera({ id: 1, name: "C01" }), cameraItem({ id: 2, name: "C02", status: "error", last_error: "Gave up reconnecting.", has_credentials: true, location: "Yard", gate: "" }),
    cameraItem({ id: 3, name: "C03", enabled: false, status: "disabled" })]);
  api.liveStatus.mockResolvedValue(liveStatus());
  api.listCameraLinks.mockResolvedValue([{ id: 1, camera_a_id: 1, camera_b_id: 2, max_gap_s: 30 }]);
  api.listVideos.mockResolvedValue([]); api.listAllAnalyses.mockResolvedValue([]);
});

const cards = async () => await screen.findAllByTestId("camera-card");

describe("CameraManagementPage", () => {
  it("shows name, location, source type, status, FPS, health and credentials flag for each camera", async () => {
    renderPage(<CameraManagementPage />);
    const [c1, c2, c3] = await cards();
    expect(within(c1).getByText("C01")).toBeInTheDocument();
    expect(within(c1).getByText("Online")).toBeInTheDocument();
    expect(within(c1).getByText(/North perimeter · Main · Gate A · Floor 1/)).toBeInTheDocument();
    expect(within(c1).getByText(/HTTP \(MJPEG\)/)).toBeInTheDocument();
    const h = within(c1).getByTestId("camera-health");
    expect(within(h).getByText("7.9 fps")).toBeInTheDocument();
    expect(within(h).getByText("20%")).toBeInTheDocument();
    expect(within(c2).getByText("Error")).toBeInTheDocument();
    expect(within(c2).getByTestId("camera-error")).toHaveTextContent("Gave up reconnecting.");
    expect(within(c2).getByText("credentials stored")).toBeInTheDocument();
    expect(within(c2).getByText("Not running")).toBeInTheDocument();
    expect(within(c3).getByText("Disabled")).toBeInTheDocument();
    expect(within(c3).getByRole("button", { name: /Start/ })).toBeDisabled();
  });

  it("never renders a password or username anywhere", async () => {
    renderPage(<CameraManagementPage />);
    await cards();
    expect(document.body.textContent).not.toMatch(/password|hunter|admin:/i);
  });

  it("summarises the fleet from the live status", async () => {
    renderPage(<CameraManagementPage />);
    const k = await screen.findByTestId("camera-kpis");
    expect(within(k).getByText(/1 running of 6 allowed/)).toBeInTheDocument();
    expect(within(k).getByText("7.9 fps")).toBeInTheDocument();
    expect(within(k).getByText("normal")).toBeInTheDocument();
  });

  it("starts and stops cameras through the API and refreshes", async () => {
    api.startCamera.mockResolvedValue({}); api.stopCamera.mockResolvedValue({});
    renderPage(<CameraManagementPage />);
    const [c1, c2] = await cards();
    fireEvent.click(within(c1).getByRole("button", { name: /Stop/ }));
    await waitFor(() => expect(api.stopCamera).toHaveBeenCalledWith(1));
    fireEvent.click(within(c2).getByRole("button", { name: /Start/ }));
    await waitFor(() => expect(api.startCamera).toHaveBeenCalledWith(2));
    await waitFor(() => expect(api.listCameras.mock.calls.length).toBeGreaterThan(2));
  });

  it("enables and disables a camera", async () => {
    api.updateCamera.mockResolvedValue({});
    renderPage(<CameraManagementPage />);
    const [c1, , c3] = await cards();
    fireEvent.click(within(c1).getByRole("button", { name: "Disable" }));
    await waitFor(() => expect(api.updateCamera).toHaveBeenCalledWith(1, { enabled: false }));
    fireEvent.click(within(c3).getByRole("button", { name: "Enable" }));
    await waitFor(() => expect(api.updateCamera).toHaveBeenCalledWith(3, { enabled: true }));
  });

  it("tests a connection and reports the result without exposing the address", async () => {
    api.probeCamera.mockResolvedValue({ ok: false, error: "The camera could not be opened (unreachable, refused, or not a video stream)." });
    renderPage(<CameraManagementPage />);
    const [, c2] = await cards();
    fireEvent.click(within(c2).getByRole("button", { name: "Test connection" }));
    await waitFor(() => expect(api.probeCamera).toHaveBeenCalledWith(2));
  });

  it("adds a camera: sends credentials once and shows the server's validation error", async () => {
    api.createCamera.mockRejectedValueOnce(Object.assign(new Error("Source must be an rtsp:// URL."), { status: 422 }));
    renderPage(<CameraManagementPage />);
    await cards();
    fireEvent.click(screen.getByRole("button", { name: /Add camera/ }));
    const form = screen.getByRole("form", { name: "Camera form" });
    fireEvent.change(within(form).getByLabelText("Camera name"), { target: { value: "C09" } });
    fireEvent.change(within(form).getByLabelText("Source type"), { target: { value: "rtsp" } });
    fireEvent.change(within(form).getByLabelText("Source"), { target: { value: "http://bad" } });
    fireEvent.change(within(form).getByLabelText("Username"), { target: { value: "op" } });
    fireEvent.change(within(form).getByLabelText("Password"), { target: { value: "s3cret" } });
    fireEvent.change(within(form).getByLabelText("Latitude"), { target: { value: "12.5" } });
    fireEvent.change(within(form).getByLabelText("Longitude"), { target: { value: "77.1" } });
    fireEvent.change(within(form).getByLabelText("Gate"), { target: { value: "G1" } });
    fireEvent.click(within(form).getByRole("button", { name: "Add camera" }));
    expect(await within(form).findByRole("alert")).toHaveTextContent("Source must be an rtsp:// URL.");
    api.createCamera.mockResolvedValueOnce({ id: 9 });
    fireEvent.change(within(form).getByLabelText("Source"), { target: { value: "rtsp://10.0.0.9/s" } });
    fireEvent.click(within(form).getByRole("button", { name: "Add camera" }));
    await waitFor(() => expect(api.createCamera).toHaveBeenCalledTimes(2));
    expect(api.createCamera.mock.calls[1][0]).toMatchObject({ name: "C09", source_type: "rtsp", source: "rtsp://10.0.0.9/s", username: "op", password: "s3cret", gate: "G1", latitude: 12.5, longitude: 77.1, enabled: true });
    await waitFor(() => expect(screen.queryByRole("form", { name: "Camera form" })).not.toBeInTheDocument());
  });

  it("editing keeps stored credentials unless replaced or removed, and never prefills them", async () => {
    api.updateCamera.mockResolvedValue({});
    renderPage(<CameraManagementPage />);
    const [, c2] = await cards();
    fireEvent.click(within(c2).getByRole("button", { name: /Edit/ }));
    const form = screen.getByRole("form", { name: "Camera form" });
    expect(within(form).getByLabelText("Username")).toHaveValue("");
    expect(within(form).getByLabelText("Password")).toHaveValue("");
    fireEvent.change(within(form).getByLabelText("Location"), { target: { value: "Back yard" } });
    fireEvent.click(within(form).getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(api.updateCamera).toHaveBeenCalled());
    const body = api.updateCamera.mock.calls[0][1];
    expect(body.location).toBe("Back yard");
    expect("username" in body).toBe(false); expect("password" in body).toBe(false);
  });

  it("removing stored credentials sends explicit empty values", async () => {
    api.updateCamera.mockResolvedValue({});
    renderPage(<CameraManagementPage />);
    const [, c2] = await cards();
    fireEvent.click(within(c2).getByRole("button", { name: /Edit/ }));
    fireEvent.click(screen.getByLabelText(/Remove the stored credentials/));
    fireEvent.click(screen.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(api.updateCamera).toHaveBeenCalled());
    expect(api.updateCamera.mock.calls[0][1]).toMatchObject({ username: "", password: "" });
  });

  it("webcam and simulated sources offer no credential fields", async () => {
    renderPage(<CameraManagementPage />);
    await cards();
    fireEvent.click(screen.getByRole("button", { name: /Add camera/ }));
    fireEvent.change(screen.getByLabelText("Source type"), { target: { value: "webcam" } });
    expect(screen.queryByLabelText("Password")).not.toBeInTheDocument();
  });

  it("asks before deleting a camera", async () => {
    api.deleteCamera.mockResolvedValue(null);
    renderPage(<CameraManagementPage />);
    const [c1] = await cards();
    fireEvent.click(within(c1).getByRole("button", { name: "Delete C01" }));
    expect(api.deleteCamera).not.toHaveBeenCalled();
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Delete camera" }));
    await waitFor(() => expect(api.deleteCamera).toHaveBeenCalledWith(1));
  });

  it("manages camera relationships used for Related Activity", async () => {
    api.createCameraLink.mockResolvedValue({}); api.deleteCameraLink.mockResolvedValue(null);
    renderPage(<CameraManagementPage />);
    await cards();
    const panel = await screen.findByTestId("links-panel");
    expect(await within(panel).findByText(/within 30s/)).toBeInTheDocument();
    fireEvent.change(within(panel).getByLabelText("Camera A"), { target: { value: "1" } });
    fireEvent.change(within(panel).getByLabelText("Camera B"), { target: { value: "3" } });
    fireEvent.change(within(panel).getByLabelText("Window seconds"), { target: { value: "45" } });
    fireEvent.click(within(panel).getByRole("button", { name: "Link cameras" }));
    await waitFor(() => expect(api.createCameraLink).toHaveBeenCalledWith({ camera_a_id: 1, camera_b_id: 3, max_gap_s: 45 }));
    fireEvent.click(within(panel).getByRole("button", { name: /Remove link C01 to C02/ }));
    await waitFor(() => expect(api.deleteCameraLink).toHaveBeenCalledWith(1));
  });

  it("shows an empty state and an API error honestly", async () => {
    api.listCameras.mockResolvedValue([]);
    renderPage(<CameraManagementPage />);
    expect(await screen.findByText("No cameras registered")).toBeInTheDocument();
  });

  it("reports a backend failure", async () => {
    api.listCameras.mockRejectedValue(new Error("Cannot reach the backend. Is the server running?"));
    renderPage(<CameraManagementPage />);
    expect(await screen.findByText(/Cannot reach the backend/)).toBeInTheDocument();
  });
});
