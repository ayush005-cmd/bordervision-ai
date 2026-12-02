import { describe, expect, it } from "vitest";
import { formatBytes, formatDuration, validateFile } from "./format";

const limits = { allowed_extensions: [".mp4", ".avi"], max_upload_size_bytes: 1024 * 1024 };
const file = (name, size) => ({ name, size });

describe("formatBytes", () => {
  it("formats units", () => {
    expect(formatBytes(512)).toBe("512 B");
    expect(formatBytes(2048)).toBe("2.0 KB");
    expect(formatBytes(5 * 1024 * 1024)).toBe("5.0 MB");
  });
  it("handles invalid input", () => {
    expect(formatBytes(-1)).toBe("—");
    expect(formatBytes(NaN)).toBe("—");
  });
});

describe("formatDuration", () => {
  it("formats m:ss", () => {
    expect(formatDuration(0)).toBe("0:00");
    expect(formatDuration(65)).toBe("1:05");
  });
  it("handles missing", () => {
    expect(formatDuration(null)).toBe("—");
  });
});

describe("validateFile", () => {
  it("accepts a valid file", () => {
    expect(validateFile(file("a.MP4", 100), limits)).toBeNull();
  });
  it("rejects bad extension", () => {
    expect(validateFile(file("a.txt", 100), limits)).toMatch(/Unsupported/);
    expect(validateFile(file("noext", 100), limits)).toMatch(/Unsupported/);
  });
  it("rejects empty and oversized files", () => {
    expect(validateFile(file("a.mp4", 0), limits)).toMatch(/empty/);
    expect(validateFile(file("a.mp4", 2 * 1024 * 1024), limits)).toMatch(/too large/);
  });
  it("rejects no file", () => {
    expect(validateFile(null, limits)).toBe("No file selected.");
  });
});
