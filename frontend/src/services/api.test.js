import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { api } from "./api";

// Minimal XMLHttpRequest stand-in: tests choose how the "server" answers.
let behaviour;
class FakeXHR {
  constructor() {
    this.upload = {};
  }
  open(method, url) {
    this.method = method;
    this.url = url;
  }
  send(form) {
    this.form = form;
    queueMicrotask(() => {
      if (behaviour.progress) this.upload.onprogress({ lengthComputable: true, loaded: 50, total: 100 });
      if (behaviour.network) return this.onerror();
      this.status = behaviour.status;
      this.statusText = behaviour.statusText || "";
      this.responseText = behaviour.body ?? "";
      this.onload();
    });
  }
}

beforeEach(() => vi.stubGlobal("XMLHttpRequest", FakeXHR));
afterEach(() => vi.unstubAllGlobals());

const file = new File(["x"], "a.mp4");

describe("api.uploadVideo", () => {
  it("resolves with the created video and reports progress", async () => {
    behaviour = { status: 201, body: JSON.stringify({ id: 1 }), progress: true };
    const seen = [];
    await expect(api.uploadVideo(file, (p) => seen.push(p))).resolves.toEqual({ id: 1 });
    expect(seen).toEqual([50]);
  });

  it("surfaces the server's detail message", async () => {
    behaviour = { status: 413, body: JSON.stringify({ detail: "File too large. Maximum allowed size is 1 MB." }) };
    await expect(api.uploadVideo(file)).rejects.toMatchObject({
      message: "File too large. Maximum allowed size is 1 MB.",
      status: 413,
    });
  });

  it("joins FastAPI validation errors", async () => {
    behaviour = { status: 422, body: JSON.stringify({ detail: [{ msg: "Field required" }] }) };
    await expect(api.uploadVideo(file)).rejects.toMatchObject({ message: "Field required" });
  });

  it("explains a proxy 502 caused by an early-closed connection", async () => {
    behaviour = { status: 502, statusText: "Bad Gateway", body: "" };
    await expect(api.uploadVideo(file)).rejects.toThrow(/connection was closed.*maximum size/);
  });

  it("explains a network-level failure", async () => {
    behaviour = { network: true };
    await expect(api.uploadVideo(file)).rejects.toThrow(/connection was closed/);
  });
});

describe("api.request errors", () => {
  it("reports an unreachable backend", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.reject(new Error("down"))));
    await expect(api.listVideos()).rejects.toThrow(/Cannot reach the backend/);
  });

  it("handles 204 No Content on delete", async () => {
    vi.stubGlobal("fetch", vi.fn(() => Promise.resolve({ ok: true, status: 204 })));
    await expect(api.deleteVideo(3)).resolves.toBeNull();
  });

  it("uses the server detail for JSON errors", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(() => Promise.resolve({ ok: false, status: 404, statusText: "Not Found", json: () => Promise.resolve({ detail: "Video not found." }) }))
    );
    await expect(api.listVideos()).rejects.toMatchObject({ message: "Video not found.", status: 404 });
  });
});
