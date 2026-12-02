// Aggregations over real analysis rows. Nothing here invents data: empty input gives empty output.
const ACTIVE = new Set(["queued", "running", "stopping"]);
const sum = (xs) => xs.reduce((a, b) => a + (Number(b) || 0), 0);

export function mergeCounts(rows, pick) {
  const out = {};
  for (const r of rows) for (const [k, v] of Object.entries(pick(r) || {})) out[k] = (out[k] || 0) + (Number(v) || 0);
  return out;
}
export const toRows = (obj) => Object.entries(obj).map(([name, value]) => ({ name, value })).sort((a, b) => b.value - a.value);

export function computeKpis(analyses, videos) {
  const finished = analyses.filter((a) => !ACTIVE.has(a.status) && a.status !== "failed");
  const active = analyses.filter((a) => ACTIVE.has(a.status));
  return {
    videosUploaded: videos.length,
    videosAnalysed: new Set(finished.map((a) => a.video_id)).size,
    activeAnalyses: active.length,
    objectsDetected: sum(analyses.map((a) => a.total_detections)),
    activeTracks: sum(active.map((a) => a.active_tracks)),
    uniqueTracks: sum(analyses.map((a) => a.total_tracks)),
    zoneEvents: sum(analyses.map((a) => a.zone_event_count)),
    lineCrossings: sum(analyses.map((a) => a.line_event_count)),
  };
}

/** zone_stats / line_stats are keyed by id per analysis; merge by zone/line NAME across analyses. */
export function zoneTotals(analyses) {
  const out = {};
  for (const a of analyses) for (const z of Object.values(a.zone_stats || {})) {
    const t = (out[z.name] ||= { name: z.name, entries: 0, exits: 0, peak: 0 });
    t.entries += z.entries || 0; t.exits += z.exits || 0; t.peak = Math.max(t.peak, z.max_occupancy || 0);
  }
  return Object.values(out);
}
export function lineTotals(analyses) {
  const out = {};
  for (const a of analyses) for (const l of Object.values(a.line_stats || {})) {
    const t = (out[l.name] ||= { name: l.name, a_to_b: 0, b_to_a: 0, total: 0 });
    t.a_to_b += l.a_to_b || 0; t.b_to_a += l.b_to_a || 0; t.total += l.total || 0;
  }
  return Object.values(out);
}

/** One point per analysis, oldest first (what "over time" can honestly mean without wall-clock event timestamps). */
export function perAnalysisSeries(analyses, limit = 20) {
  return [...analyses].slice(0, limit).reverse().map((a) => ({
    label: `#${a.id}`, id: a.id, fps: a.fps != null ? Math.round(a.fps * 10) / 10 : null,
    zone: a.zone_event_count || 0, line: a.line_event_count || 0, events: (a.zone_event_count || 0) + (a.line_event_count || 0),
    detections: a.total_detections || 0, tracks: a.total_tracks || 0, avgInference: a.avg_inference_ms, avgTracking: a.avg_tracking_ms,
  }));
}

/** Events bucketed by video time (seconds) into `bucket`-second bins. */
export function eventHistogram(events, bucket = 10) {
  if (!events.length) return [];
  const max = Math.max(...events.map((e) => e.timestamp || 0));
  const n = Math.floor(max / bucket) + 1;
  const bins = Array.from({ length: n }, (_, i) => ({ x: `${i * bucket}s`, zone: 0, line: 0 }));
  for (const e of events) bins[Math.floor((e.timestamp || 0) / bucket)][e.kind === "line_cross" ? "line" : "zone"] += 1;
  return bins;
}

/** Parse the NDJSON results file into per-frame series (sampled to at most `maxPoints`). */
export function framesFromNdjson(text, maxPoints = 200) {
  const rows = [];
  for (const line of text.split("\n")) {
    if (!line.trim()) continue;
    try {
      const f = JSON.parse(line);
      rows.push({ t: f.t, detections: (f.detections || []).length, tracks: (f.tracks || []).length, occupancy: f.zone_occupancy || null });
    } catch { /* skip a corrupt line rather than failing the whole chart */ }
  }
  const step = Math.max(1, Math.ceil(rows.length / maxPoints));
  return { total: rows.length, points: rows.filter((_, i) => i % step === 0).map((r) => ({ ...r, x: `${Math.round(r.t)}s` })) };
}
