import { describe, expect, it } from "vitest";
import { analysis } from "../test/fixtures";
import { computeKpis, eventHistogram, framesFromNdjson, lineTotals, mergeCounts, perAnalysisSeries, toRows, zoneTotals } from "./stats";

describe("stats", () => {
  const a1 = analysis({ id: 1 });
  const a2 = analysis({ id: 2, video_id: 2, status: "running", total_detections: 50, active_tracks: 4, zone_event_count: 2, line_event_count: 1, counts: { person: 10, truck: 5 } });
  const failed = analysis({ id: 3, video_id: 3, status: "failed", total_detections: 0, zone_event_count: 0, line_event_count: 0 });

  it("computes KPIs only from real rows", () => {
    const k = computeKpis([a2, a1, failed], [{ id: 1 }, { id: 2 }, { id: 3 }, { id: 4 }]);
    expect(k).toMatchObject({ videosUploaded: 4, videosAnalysed: 1, activeAnalyses: 1, objectsDetected: 1050, activeTracks: 4, zoneEvents: 10, lineCrossings: 6 });
  });
  it("is all zeros for no data", () => {
    expect(computeKpis([], [])).toMatchObject({ videosAnalysed: 0, activeAnalyses: 0, objectsDetected: 0, activeTracks: 0, zoneEvents: 0, lineCrossings: 0 });
  });
  it("merges class counts and sorts descending", () => {
    expect(toRows(mergeCounts([a1, a2], (a) => a.counts))).toEqual([{ name: "person", value: 810 }, { name: "car", value: 200 }, { name: "truck", value: 5 }]);
  });
  it("merges zones and lines by name across analyses", () => {
    expect(zoneTotals([a1, a1])).toEqual([{ name: "Gate zone", entries: 8, exits: 8, peak: 3 }]);
    expect(lineTotals([a1, a1])).toEqual([{ name: "Fence", a_to_b: 6, b_to_a: 4, total: 10 }]);
  });
  it("builds a chronological per-analysis series (oldest first)", () => {
    const s = perAnalysisSeries([a2, a1]);
    expect(s.map((x) => x.label)).toEqual(["#1", "#2"]);
    expect(s[0]).toMatchObject({ fps: 33.3, events: 13, zone: 8, line: 5 });
  });
  it("buckets events by video time", () => {
    const ev = [{ timestamp: 1, kind: "zone_enter" }, { timestamp: 12, kind: "line_cross" }, { timestamp: 14, kind: "line_cross" }];
    expect(eventHistogram(ev, 10)).toEqual([{ x: "0s", zone: 1, line: 0 }, { x: "10s", zone: 0, line: 2 }]);
    expect(eventHistogram([], 10)).toEqual([]);
  });
  it("parses the NDJSON results file, skipping corrupt lines and sampling", () => {
    const lines = Array.from({ length: 400 }, (_, i) => JSON.stringify({ frame: i, t: i / 10, detections: [1, 2], tracks: [1], zone_occupancy: { 1: i % 3 } }));
    const out = framesFromNdjson(["not json", ...lines, ""].join("\n"), 100);
    expect(out.total).toBe(400);
    expect(out.points.length).toBeLessThanOrEqual(200);
    expect(out.points[0]).toMatchObject({ detections: 2, tracks: 1, occupancy: { 1: 0 } });
  });
});
