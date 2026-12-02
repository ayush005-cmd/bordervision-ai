import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "./api";

let calls;
beforeEach(() => {
  calls = [];
  vi.stubGlobal("fetch", vi.fn(async (url, opts = {}) => { calls.push({ url, ...opts }); return { ok: true, status: opts.method === "DELETE" ? 204 : 200, json: async () => ({ ok: true }) }; }));
});
afterEach(() => vi.unstubAllGlobals());

describe("camera API client (Milestone 10)", () => {
  it("builds the camera, lifecycle, zone, line and link requests", async () => {
    await api.listCameras();
    await api.createCamera({ name: "C", source_type: "rtsp", source: "rtsp://h/x", password: "p" });
    await api.updateCamera(4, { enabled: false });
    await api.startCamera(4); await api.stopCamera(4); await api.probeCamera(4);
    await api.deleteCamera(4);
    await api.listCameraZones(4); await api.createCameraZone(4, { name: "z", points: [] });
    await api.listCameraLines(4); await api.createCameraLine(4, { name: "l", points: [] });
    await api.liveStatus(); await api.listCameraLinks(); await api.createCameraLink({ camera_a_id: 1, camera_b_id: 2 }); await api.deleteCameraLink(3);
    await api.relatedForAlert(8); await api.liveRelated({ minutes: 15, camera_id: 2, empty: "" });
    expect(calls.map((c) => `${c.method || "GET"} ${c.url}`)).toEqual([
      "GET /api/cameras", "POST /api/cameras", "PUT /api/cameras/4", "POST /api/cameras/4/start", "POST /api/cameras/4/stop", "POST /api/cameras/4/probe", "DELETE /api/cameras/4",
      "GET /api/cameras/4/zones", "POST /api/cameras/4/zones", "GET /api/cameras/4/lines", "POST /api/cameras/4/lines", "GET /api/live/status", "GET /api/camera-links",
      "POST /api/camera-links", "DELETE /api/camera-links/3", "GET /api/alerts/8/related", "GET /api/live/related?minutes=15&camera_id=2",
    ]);
    expect(JSON.parse(calls[1].body).password).toBe("p");
  });
  it("frame and snapshot URLs bust the cache with a tick and carry no credentials", () => {
    expect(api.cameraFrameUrl(2, 5)).toBe("/api/cameras/2/frame?t=5");
    expect(api.cameraSnapshotUrl(2, 6)).toBe("/api/cameras/2/snapshot?t=6");
  });
  it("alerts accept camera and live scope filters", async () => {
    await api.listAlerts({ scope: "live", camera_id: 3 });
    expect(calls[0].url).toBe("/api/alerts?scope=live&camera_id=3");
  });
});
