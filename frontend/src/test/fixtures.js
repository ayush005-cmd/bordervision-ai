// Realistic API-shaped fixtures for page tests (shapes copied from the backend's AnalysisOut / VideoOut).
export const video = (o = {}) => ({ id: 1, original_name: "gate.mp4", size_bytes: 5_000_000, width: 1280, height: 720, fps: 25, frame_count: 500, duration_s: 20, created_at: "2026-11-20T10:00:00Z", ...o });

export const analysis = (o = {}) => ({
  id: 1, video_id: 1, status: "completed", model_name: "yolo11n.pt", device: "cpu", confidence: 0.35, iou: 0.5, imgsz: 320, frame_skip: 1,
  processed_frames: 500, skipped_frames: 0, total_frames: 500, progress: 100, elapsed_s: 15, fps: 33.3, avg_inference_ms: 24, total_detections: 1000, frames_with_detections: 400, max_in_frame: 6,
  counts: { person: 800, car: 200 }, tracking_enabled: true, tracker_name: "ByteTrack", active_tracks: 0, total_tracks: 12, max_active_tracks: 5, track_counts: { person: 10, car: 2 }, avg_tracking_ms: 1.2,
  zone_monitoring: true, zones_used: [{ id: 1, name: "Gate zone", points: [] }], zone_stats: { 1: { name: "Gate zone", occupancy: 0, max_occupancy: 3, entries: 4, exits: 4, entries_by_class: { person: 4 } } }, zone_event_count: 8,
  line_monitoring: true, lines_used: [{ id: 1, name: "Fence", points: [] }], line_stats: { 1: { name: "Fence", total: 5, a_to_b: 3, b_to_a: 2, by_class: { person: { a_to_b: 3, b_to_a: 2 } } } }, line_event_count: 5,
  error: null, has_output: true, has_results: true, created_at: "2026-11-21T08:00:00", started_at: "2026-11-21T08:00:01", finished_at: "2026-11-21T08:00:20", ...o,
});

export const zoneEvents = [
  { type: "enter", zone_id: 1, zone_name: "Gate zone", track_id: 3, class_name: "person", frame_index: 50, timestamp_s: 2.0, since_frame_index: 47, reason: "debounced", point: [100, 200] },
  { type: "exit", zone_id: 1, zone_name: "Gate zone", track_id: 3, class_name: "person", frame_index: 120, timestamp_s: 4.8, since_frame_index: 117, reason: "debounced", point: [120, 210] },
  { type: "enter", zone_id: 1, zone_name: "Gate zone", track_id: 9, class_name: "car", frame_index: 200, timestamp_s: 8.0, since_frame_index: 197, reason: "debounced", point: [300, 220] },
];
export const lineEvents = [
  { type: "line_cross", line_id: 1, line_name: "Fence", track_id: 3, class_name: "person", direction: "a_to_b", frame_index: 70, timestamp_s: 2.8, from_frame_index: 66, from_point: [1, 1], point: [2, 2], crossing_point: [1.5, 1.5] },
  { type: "line_cross", line_id: 1, line_name: "Fence", track_id: 4, class_name: "person", direction: "b_to_a", frame_index: 90, timestamp_s: 3.6, from_frame_index: 86, from_point: [1, 1], point: [2, 2], crossing_point: [1.5, 1.5] },
];

// ---- Alerts & incidents (shapes copied from the backend's alert_to_dict / incident_to_dict)
export const alertItem = (o = {}) => ({
  id: 1, analysis_id: 1, video_id: 1, event_key: "1:z:1:3:enter:50", source_type: "zone", kind: "zone_enter", rule_id: "restricted_zone_entry",
  alert_type: "restricted_zone_entry", severity: "warning", title: "Restricted Zone Entry", description: "Person #3 entered Gate zone", status: "new",
  zone_id: 1, line_id: null, source_name: "Gate zone", track_id: 3, class_name: "person", direction: null, frame_index: 50, timestamp_s: 2.0, incident_id: null,
  created_at: "2026-11-21T08:00:20+00:00", acknowledged_at: null, resolved_at: null, ...o,
});
export const alertList = (items, total = items.length) => ({ items, total, limit: 25, offset: 0 });
export const alertDetail = (o = {}) => ({
  ...alertItem(), history: [{ from_status: null, to_status: "new", at: "2026-11-21T08:00:20+00:00", note: "Alert generated" }], event_data: {}, incident: null,
  evidence: { alert_id: 1, analysis_id: 1, video_id: 1, video_name: "gate.mp4", frame_index: 50, timestamp_s: 2.0, class_name: "person", track_id: 3, source_type: "zone", source_name: "Gate zone",
    metadata: {}, analysis: { status: "completed", model: "yolo11n.pt", confidence: 0.35, tracking: true }, snapshot_url: "/api/alerts/1/snapshot",
    annotated_video_url: "/api/analyses/1/output", annotated_video_start_s: 0, source_video_url: "/api/videos/1/stream" }, ...o,
});
export const alertSummary = (o = {}) => ({ total: 3, new: 2, acknowledged: 1, resolved: 0, active: 3, warning: 1, critical: 0, normal: 2, active_warning: 1, active_critical: 0, open_incidents: 1, incidents_total: 1,
  alert_types: ["line_crossing", "restricted_zone_entry", "zone_exit"], ...o });
export const incidentItem = (o = {}) => ({ id: 1, analysis_id: 1, video_id: 1, title: "Gate activity", severity: "warning", status: "open", alert_count: 2, start_timestamp_s: 2.0, latest_timestamp_s: 4.8,
  latest_alert: { id: 2, title: "Zone Exit", description: "Person #3 left Gate zone" }, zones: [{ id: 1, name: "Gate zone" }], lines: [], created_at: "2026-11-21T09:00:00+00:00", updated_at: "2026-11-21T09:00:00+00:00",
  acknowledged_at: null, resolved_at: null, note_count: 0, ...o });
export const incidentDetail = (o = {}) => ({ ...incidentItem(), alerts: [alertItem({ incident_id: 1 }), alertItem({ id: 2, kind: "zone_exit", alert_type: "zone_exit", severity: "normal", title: "Zone Exit", description: "Person #3 left Gate zone", timestamp_s: 4.8, incident_id: 1 })],
  notes: [], ...o });

// ---- Analytics (shape copied from backend analytics_service.compute for the hand-built test analysis)
export const analyticsData = (o = {}) => ({
  scope: { analysis_ids: [1], count: 1, single_analysis_id: 1, filters: { analysis_id: 1 }, time_basis: { timelines: "video time" } },
  kpis: { analyses: 1, detections: 90, unique_tracks: 4, zone_events: 7, line_crossings: 4, alerts: 11, incidents: 1 },
  detections: { total: 90, frames_processed: 100, per_frame_avg: 0.9, max_in_frame: 2, frames_with_detections: 80, by_class: [{ name: "person", count: 70, percent: 77.8 }, { name: "car", count: 20, percent: 22.2 }] },
  tracking: { analyses_with_tracking: 1, total_unique: 4, by_class: [{ name: "person", count: 3, percent: 75 }, { name: "car", count: 1, percent: 25 }], detail_available: true, avg_duration_s: 2.15, longest_track: { track_id: 2, class_name: "person", duration_s: 3.9 }, avg_active_per_frame: 0.9, max_active: 2, note: "n" },
  zones: { rows: [{ name: "Gate", entries: 3, exits: 2, events: 5, entry_exit_ratio: 1.5, peak_occupancy: 2, by_class: {} }, { name: "Yard", entries: 1, exits: 1, events: 2, entry_exit_ratio: 1, peak_occupancy: 1, by_class: {} }], total_entries: 4, total_exits: 3, per_class_from_stored_events: false, note: null },
  lines: { rows: [{ name: "Fence", total: 4, a_to_b: 3, b_to_a: 1, a_to_b_percent: 75, by_class: {} }], total: 4, a_to_b: 3, b_to_a: 1, a_to_b_percent: 75, by_class: [{ name: "person", count: 3, percent: 75 }, { name: "car", count: 1, percent: 25 }], note: null },
  alerts: { total: 11, by_status: { new: 10, acknowledged: 0, resolved: 1 }, by_severity: { normal: 7, warning: 4, critical: 0 }, by_type: [{ name: "line_crossing", count: 4, percent: 36.4 }, { name: "restricted_zone_entry", count: 4, percent: 36.4 }, { name: "zone_exit", count: 3, percent: 27.3 }],
    by_zone: [{ name: "Gate", count: 5, percent: 45.5 }, { name: "Yard", count: 2, percent: 18.2 }], by_line: [{ name: "Fence", count: 4, percent: 36.4 }], by_class: [{ name: "person", count: 9, percent: 81.8 }, { name: "car", count: 2, percent: 18.2 }],
    response: { basis: "wall-clock", time_to_acknowledge: { count: 1, mean_s: 4, median_s: 4, max_s: 4 }, time_to_resolve: { count: 1, mean_s: 9, median_s: 9, max_s: 9 } } },
  incidents: { total: 1, by_status: { open: 1, acknowledged: 0, resolved: 0 }, by_severity: { normal: 0, warning: 1, critical: 0 }, alerts_per_incident: { mean: 3, max: 3 }, duration: { resolved_count: 0, mean_s: null, median_s: null, max_s: null }, video_span: {}, by_zone: [], by_line: [],
    items: [{ id: 1, analysis_id: 1, title: "Gate activity", severity: "warning", status: "open", alert_count: 3, start_s: 1, end_s: 5 }] },
  performance: { rows: [{ analysis_id: 1, video_id: 1, video_name: "gate.mp4", fps: 30, elapsed_s: 3.3, processed_frames: 100, total_frames: 100, video_duration_s: 10, resolution: "64x48", model: "yolo11n.pt", imgsz: 320, confidence: 0.35, frame_skip: 1, tracking: true, tracker: "ByteTrack" }], weighted_fps: 30, total_processed_frames: 100, total_processing_s: 3.3 },
  timeline: { analysis_id: 1, basis: "video time", bucket_s: 5, duration_s: 10, events_from_stored_events: false, buckets: [
    { start_s: 0, label: "0:00", frames: 50, detections: 50, avg_detections_per_frame: 1, avg_active_tracks: 1, new_tracks: 2, zone_entries: 2, zone_exits: 1, line_crossings: 2, alerts: 5, events: 5 },
    { start_s: 5, label: "0:05", frames: 50, detections: 40, avg_detections_per_frame: 0.8, avg_active_tracks: 0.8, new_tracks: 2, zone_entries: 2, zone_exits: 2, line_crossings: 2, alerts: 6, events: 6 }] },
  insights: [{ id: "top_class", text: "Person was the most frequently detected class: 70 of 90 detections (77.8%).", basis: {} }, { id: "warning_alerts", text: "Warning alerts accounted for 4 of 11 generated alerts.", basis: {} }],
  limitations: ["Timelines use video time."], notes: [], results_file: { available: true, bad_lines: 0 }, ...o,
});
export const compareData = () => ({
  a: { analysis_id: 1 }, b: { analysis_id: 2 },
  rows: [{ key: "detections", label: "Total detections", unit: null, a: 82, b: 104, difference: 22, percent: 26.8, comparable: true, percent_note: null },
    { key: "unique_tracks", label: "Unique tracks", unit: null, a: 4, b: 2, difference: null, percent: null, comparable: false, percent_note: null },
    { key: "incidents", label: "Incidents", unit: null, a: 0, b: 1, difference: 1, percent: null, comparable: true, percent_note: "Not defined: Analysis A is 0." }],
  normalised_rows: [{ key: "detections_per_min", label: "Detections per minute", unit: "/min", a: 540, b: 360, difference: -180, percent: -33.3, comparable: true, percent_note: null }],
  notes: ["The analyses are of different videos, so differences reflect different footage as well as different results."], basis: "difference = B − A",
});
export const reportData = () => ({
  report: { title: "Analysis Report: gate.mp4 (analysis #1)", generated_at: "2026-11-23T05:00:00+00:00" },
  header: { analysis_id: 1, source_video: "gate.mp4", resolution: "64x48", video_duration_s: 10, analysis_created_at: "2026-11-21T08:00:00+00:00" },
  summary: { detections: 90, unique_tracks: 4, zone_events: 7, line_crossings: 4, alerts: 11, incidents: 1, processing_fps: 30 },
  key_findings: analyticsData().insights, limitations: ["Analyses are run on uploaded files; there is no live CCTV/RTSP alerting."],
  evidence: [{ alert_id: 3, severity: "warning", description: "Person #1 entered Gate", timestamp_s: 1, frame_index: 10 }],
});

// ---- Milestone 10: live cameras
export const cameraItem = (o = {}) => ({
  id: 1, name: "C01", location: "North perimeter", building: "Main", gate: "Gate A", floor: "1", latitude: null, longitude: null, source_type: "http", source: "http://10.0.0.5/stream.mjpg",
  has_credentials: false, enabled: true, status: "offline", running: false, width: 640, height: 480, settings: {}, last_seen_at: null, last_error: null,
  created_at: "2026-11-24T08:00:00Z", updated_at: "2026-11-24T08:00:00Z", zone_count: 1, line_count: 0, ...o,
});
export const cameraRuntime = (o = {}) => ({
  status: "online", uptime_s: 30, processing_fps: 7.9, capture_fps: 9.8, target_fps: 8, frame_age_s: 0.1, last_seen_at: new Date().toISOString(), captured_frames: 300, processed_frames: 240,
  dropped_frames: 60, drop_ratio: 0.2, active_tracks: 2, total_tracks: 5, inference_ms: 48.2, tracking_ms: 1.1, latency_ms: 95, latency_max_ms: 180, reconnect_attempts: 0, total_reconnects: 1,
  processing_errors: 0, last_error: null, events: 3, alerts: 3, alerts_suppressed: 0, recent_events: [{ kind: "zone_enter", source: "Yard", class_name: "person", track_id: 4, at: new Date().toISOString(), timestamp_s: 12.3 }],
  zone_occupancy: { Yard: 1 }, frame_size: [640, 480], ...o,
});
export const runningCamera = (o = {}) => cameraItem({ status: "online", running: true, runtime: cameraRuntime(), last_seen_at: new Date().toISOString(), ...o });
export const liveStatus = (o = {}) => ({
  cameras: { total: 2, enabled: 2, running: 1, online: 1, connecting: 0, offline: 1, error: 0, disabled: 0 },
  aggregate: { processing_fps: 7.9, processed_frames: 240, dropped_frames: 60, active_tracks: 2, alerts: 3, reconnects: 1 },
  limits: { max_live_cameras: 6, default_max_fps: 8 }, resources: { cpu_count: 2, load_avg_1m: 0.8, process_rss_mb: 640.5 }, pressure: { level: "normal", falling_behind: [], basis: "x" }, ...o,
});
export const liveAlert = (o = {}) => alertItem({ camera_id: 1, camera_name: "C01", camera_location: "North perimeter · Main", video_id: null, ...o });
