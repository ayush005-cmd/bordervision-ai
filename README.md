# AI-Based Intelligent Video Analytics Platform for Border Surveillance

A software prototype that applies computer vision to video from existing CCTV-style
sources: object detection, multi-object tracking, restricted-zone monitoring,
line-crossing counts, alerts, event history and an analytics dashboard.

> **Prototype notice.** This is an academic project, not a certified security or
> military system. It performs **no facial recognition and no identity recognition**;
> it only reasons about object classes (person, vehicle) and track IDs.

## Status

| Milestone | Feature | State |
|---|---|---|
| 1 | Project skeleton, API, DB, dashboard shell | Done |
| 2 | Video upload, validation, storage, playback | Done |
| 3 | YOLO object detection (pretrained, CPU), background jobs, annotated output | Done |
| 4 | ByteTrack tracking, track IDs in annotated video | Done |
| 5 | Restricted zones (polygon, ENTER/EXIT events, occupancy) | Done |
| 6 | Virtual line crossing (A→B / B→A counts, crossing events) | Done |
| 7 | BorderVision UI: 7 themes, dashboard, events, analytics, sources, settings | Done |
| 8 | Alerts and incident management (rule engine, lifecycle, evidence, Alert Center) | Done |
| 9 | Advanced analytics, comparison and reports (JSON / CSV / PDF) | Done |
| 10 | Live + multi-camera operations (camera registry, continuous pipeline, live monitoring, unified alert stream, Related Activity) | Done |
| 11 | Production hardening (watchdog, health/readiness, request ids, safe errors, storage upkeep, graceful shutdown, soak/recovery validation) | Done |
| 12 | Authentication, RBAC, audit log, encrypted camera credentials, final integration/QA | Done |

## Architecture

```
frontend/  React + Vite + Tailwind   (UI only, no CV logic)
backend/
  app/     FastAPI: api/ core/ models/ schemas/ services/ database/
  cv/      detector, tracker, zone_monitor, line_monitor, geometry, annotate, video_writer, pipeline - pure CV, no DB/UI
data/      uploaded videos, annotated output + per-frame results, event snapshots, SQLite file
models/    YOLO weights (downloaded, not committed to git)
```

Dependency direction: `frontend -> api -> services -> cv`; `cv` never imports from `app`.

`cv/pipeline.py`'s `DetectionPipeline` is `FileVideoSource -> detector -> FrameResult` and is deliberately
generic over the detector. Milestone 4's `TrackingPipeline` wraps that same `pipe.run()` generator and
adds a tracker: `FileVideoSource -> YOLO detector -> ByteTrack -> TrackedFrameResult`. The detection
pipeline and detector contract are unchanged, and `AnalysisManager` uses one job system for both (tracking
is optional per job).

## Setup

Requirements: Python 3.11+, Node 20+.

```bash
cp .env.example .env

# Backend
cd backend
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
python3 ../scripts/download_model.py     # fetches models/yolo11n.pt (~5.6 MB, pretrained, not trained here)
.venv/bin/uvicorn app.main:app --reload --port 8000

# Frontend (new terminal)
cd frontend
npm install
npm run dev          # http://localhost:5173
```

## Tests

```bash
cd backend && .venv/bin/python -m pytest -q     # 622 tests; includes 6 tests against the REAL model (slower; skipped if weights absent)
cd frontend && npm test                          # 292 tests
```

Real-model tests are marked `real_model` and run by default when the weights are present
(`scripts/download_model.py` has been run); they are skipped, not faked, otherwise.
Run only the fast tests with `pytest -q -m "not real_model"`.

## Configuration

All settings are environment variables; see `.env.example`.

## Video upload (Milestone 2)

Open **Video Analysis**, drop a file (`.mp4 .avi .mov .mkv .webm`, default limit 500 MB,
set `MAX_UPLOAD_SIZE_MB`), and it is validated, stored and previewed.

Validation: extension whitelist, size enforced while streaming, and the file must
actually decode as video (OpenCV reads a first frame). Files are stored under random
UUID names, never the client's filename. A rejected upload leaves nothing behind.

API: `GET /api/videos/limits`, `POST /api/videos`, `GET /api/videos`,
`GET /api/videos/{id}`, `GET /api/videos/{id}/stream` (HTTP Range supported),
`DELETE /api/videos/{id}`.

## Object detection (Milestone 3)

Select an uploaded video, optionally adjust confidence, and click **Start analysis**. A
pretrained YOLO11-nano model (`yolo11n.pt`, COCO weights, not trained in this project)
detects `person, car, motorcycle, bus, truck` frame by frame on the CPU, in a background
thread. The page polls progress every second and shows an annotated result video
(boxes, class, confidence, a per-frame header) once finished.

Only one analysis runs at a time (a second request gets `409` with a clear message) - on a
2-CPU machine, running two YOLO jobs concurrently would roughly halve each one's speed
with no net benefit. If the server restarts while a job is "running", it is marked
`failed` on the next startup rather than left stuck forever.

API: `POST /api/videos/{id}/analyses` (body: `confidence`, `iou`, `imgsz`, `frame_skip`,
`device`, all optional), `GET /api/videos/{id}/analyses`, `GET /api/analyses/{id}`,
`POST /api/analyses/{id}/stop`, `GET /api/analyses/{id}/output` (annotated video, Range
supported), `GET /api/analyses/{id}/results` (newline-delimited JSON, one line per
processed frame: class, confidence, box).

### Performance (measured, not claimed)

This machine has **2 CPUs and no GPU**. Measured with the real model on real 768x576
video frames (`backend/scripts/benchmark_cpu.py`):

| Inference size | FPS | Avg. time/frame |
|---|---|---|
| 320px | 45.97 | 21.8 ms |
| 480px | 28.24 | 35.4 ms |
| 640px (YOLO default) | 16.35 | 61.2 ms |

With tracking enabled, measured on the full 795-frame `vtest.avi` at 320px through the real HTTP API: **30.3 fps**
end to end with tracking vs **34.9 fps** without (tracking itself costs about 1.3 ms/frame, max 3.5 ms; the rest is
drawing and encoding). With `frame_skip=3` the same video ran at 26.9 fps over 265 processed frames.

Higher resolution video, a larger model, or a busier frame (more objects) will be slower.
These numbers are not a general real-time guarantee; `INFERENCE_SIZE` and `FRAME_SKIP`
are the two settings to trade accuracy for speed on constrained hardware.

## Multi-object tracking (Milestone 4)

Tracking is on by default (checkbox **Track objects (ByteTrack)** in the analysis panel, `tracking` in the
start request, `TRACKING_ENABLED` for the server default). YOLO detections are passed to the ByteTrack
implementation bundled in Ultralytics (used standalone, not through `model.track()`), which gives each object a
persistent track ID. The annotated video shows boxes labelled `person #12` / `car #4`, a short trail of each
object's ground point, and a header with the active and total track counts.

`cv/tracker.py` is pure CV: `ByteTrackTracker.update(detections, frame_index, timestamp_s)` returns
`TrackedObject`s (track ID, stable class, confidence, box, centre, bottom-centre `reference_point` for later
zone/line logic, first-seen and last-seen frame, trail). `TrackRegistry` keeps per-track lifetime, class votes
and state (active / lost / ended), which is where "unique tracks" come from.

Behaviour you should know about (verified, not assumed):
- A track is first *reported* on its second sighting (except on the very first frame); `first_seen_frame`
  still points at the first detection.
- IDs are never renumbered or reused. A one-frame false positive burns an ID, so reported IDs can have gaps.
- A hidden object keeps its ID for `TRACK_BUFFER` processed frames; if it returns later it gets a **new** ID.
  There is no appearance model, so a track is not an identity (no face or person re-identification).
- Association is class-agnostic IoU. Near-identical boxes with different classes (a vehicle detected as car and
  truck) are collapsed before tracking (`TRACK_DUPLICATE_IOU`).
- Malformed detections (NaN, inverted boxes, bad confidence) are dropped and counted, not fatal. Frames must be
  tracked in increasing order. A tracker failure fails the analysis with a clear error and a structured log line.

The results file (`GET /api/analyses/{id}/results`) gains a `tracks` list and `ended_track_ids` per frame. The API
adds `tracking_enabled`, `active_tracks`, `total_tracks`, `max_active_tracks`, `track_counts` (unique objects per
class) and `avg_tracking_ms`. `LOG_FORMAT=json` switches logs to one JSON object per line.

Existing M3 databases are upgraded on startup by an additive `ALTER TABLE ADD COLUMN` step (new columns have
defaults; nothing is dropped or retyped).

Validation without ground truth: `backend/scripts/validate_tracking.py VIDEO` runs the real pipeline and reports
proxy metrics (lifetimes, short tracks, suspicious ID jumps), and writes an annotated video and sample frames.

## Restricted-zone monitoring (Milestone 5)

On **Video Analysis**, select a video: the **Restricted zones** panel shows the video's first frame. Click
**Draw zone**, click the corner points in order (at least 3), name it and save. Existing zones can be renamed,
reshaped (drag the corner points), switched on/off ("Monitored") and deleted. Zones belong to one video and use
that video's pixel coordinates.

Rules, enforced on the server (`cv/zone_monitor.py`, one set of rules for the API and the analysis):
- at least 3 and at most 100 points; every point inside the frame; no repeated points;
- degenerate shapes are rejected: (almost) zero area, e.g. collinear points, and self-intersecting outlines.

During an analysis with **tracking on**, each tracked object's `reference_point` (bottom-centre of its box, where it
touches the ground) is tested against every enabled zone (edges count as inside):
- **ENTER** after the point has been inside for `ZONE_ENTER_FRAMES` consecutive processed frames,
  **EXIT** after `ZONE_EXIT_FRAMES` consecutive frames outside. Edge flicker therefore produces no events.
  The ENTER event's `since_frame_index` is the first frame of the stay.
- When the tracker drops a track for good while it was inside, an EXIT with `reason: "track_ended"` is emitted;
  its `since_frame_index` is the last frame the object was seen.
- **Occupancy** = objects confirmed inside *and visible in the current frame*, per zone; the annotated video shows
  it on each zone ("gate: 2 inside"). Zones are amber when empty and red when occupied; tracked objects inside a zone
  get a red box and an `IN ZONE` tag.
- Zones are **snapshotted** into the analysis when it starts (`zones_used`), so editing or deleting a zone later does
  not change a finished analysis.

API: `GET/POST /api/videos/{id}/zones`, `GET/PUT/DELETE /api/zones/{id}` (PUT is a partial update),
`GET /api/videos/{id}/frame?index=N` (JPEG still, works for any decodable codec),
`GET /api/analyses/{id}/zone-events`. Analyses report `zone_monitoring`, `zones_used`, `zone_stats`
(per zone: occupancy, max occupancy, entries, exits, entries by class) and `zone_event_count`. The results file
adds `zone_occupancy`, `zone_events` and a per-track `zone_ids` to each frame.

## Virtual line crossing (Milestone 6)

On **Video Analysis**, the **Virtual lines** panel (below the zone editor) shows the first frame. Click **Draw line**,
click two points, name it and save; drag an end point to adjust it, **Swap A/B** to flip the direction, switch counting
on/off, or delete. Lines belong to one video; the server rejects a line that does not have exactly two points, has a
point outside the frame, or is shorter than 4 px.

Rules (`cv/line_monitor.py`; the same rules for the API and the analysis):
- Each tracked object's **reference point** (bottom-centre of its box) is followed. A crossing is counted when the path
  from its last confirmed position to its current one intersects the finite line segment (segment-intersection
  geometry, not just a sign flip, so walking around the end of a line is not a crossing).
- Sides are confirmed only once the point is `LINE_MARGIN_PX` clear of the line, so jitter on the line is ignored.
- **Direction**: side A is the right-hand side looking from point A to point B on screen. Moving from A's side to B's
  side is `A→B`, the other way `B→A`. The video and the editor draw an arrow pointing from A to B. Going back across
  is a new crossing in the opposite direction; the same track cannot be counted twice in the same direction in a row.
- Works with `frame_skip` (consecutive observations are compared); lost tracks keep their state, ended tracks drop it.
- Lines are **snapshotted** when an analysis starts (`lines_used`) and need tracking enabled. Zones are unaffected.
- The annotated video draws each line with its name and counts, the A→B arrow, flashes the line and tints the box of
  an object that has just crossed.

API: `GET/POST /api/videos/{id}/lines`, `GET/PUT/DELETE /api/lines/{id}`, `GET /api/analyses/{id}/line-events`.
Analyses report `line_monitoring`, `lines_used`, `line_stats` (per line: total, a_to_b, b_to_a, by class) and
`line_event_count`; the results file adds `line_events` and `line_counts` per frame. Settings: `LINE_MARGIN_PX`,
`LINE_HIGHLIGHT_FRAMES`, `MAX_LINES_PER_VIDEO`, `MAX_STORED_LINE_EVENTS`.

Measured on this machine (2 CPUs, no GPU; `vtest.avi`, 768x576, 795 frames, YOLO11n at imgsz 320, tracking + 1 line, run
through the real UI): 34.3 fps end to end, tracking 1.1 ms/frame, 21 crossings (11 A→B, 10 B→A) of one vertical line.
There is no ground truth for this video, so no accuracy figure is claimed; the real-model test only checks every counted
crossing against an independent side-of-line computation on the recorded positions.

Limitations: a crossing is only as good as the tracker (an ID switch or a missed detection near the line can add or
lose a count); the reference point is the box bottom, not a calibrated ground position; no perspective correction.

## BorderVision UI (Milestone 7)

The frontend is an enhancement layer over the existing app (no CV or analysis logic changed).

- **Themes** - Glassmorphism, Classic Dark, Colourful Dark, VS Code Inspired (activity bar, editor tab, status bar), Clean Light,
  Premium Light, High Contrast. All colours, radii, shadows, fonts and spacing are design tokens in `frontend/src/theme/themes.css`
  (one `[data-theme]` block per theme); components use semantic classes (`bg-surface`, `text-fg`, `.card`, `.btn`) and never raw
  colours. Switch in the header or **Settings > Appearance**; the choice (plus density and animation preference) is stored in
  `localStorage` and applied before first paint. The annotated *output video* is drawn by the server with fixed colours.
- **Dashboard** - KPIs (videos analysed, active analyses, objects detected, active tracks, zone events, line crossings) and charts
  computed from real analysis rows only.
- **Events** - zone entries/exits and line crossings from the stored events, with filters (type, severity, zone/line, class,
  direction, analysis, track ID), table and timeline views and a detail dialog. Severity is a rule-based label, not a threat
  assessment: entering an operator-defined restricted zone is *Warning*, everything else *Normal*; *Critical* is reserved and unused.
- **Analytics** - class/track/zone/line/direction/FPS charts per analysis or across all; an on-demand frame-level timeline read from
  the analysis results file.
- **Video Analysis** - workspace with status strip, source/annotated video tabs, zone and line editors, and a sectioned results panel
  (Detection, Tracking, Zones, Lines, Recent Events, Performance).
- **Video Sources** (`/sources`, added in M7 as "Cameras") - uploaded videos with resolution, duration, status, last analysed, and zone/line
  counts. Live cameras moved to `/cameras` in Milestone 10.
- **Settings** - appearance plus a read-only view of the active server configuration (`GET /api/system/settings`; no paths or secrets).
- Backend additions (read-only): `GET /api/analyses` (all videos, newest first) and `GET /api/system/settings`.

Limitations: events carry video time, not wall-clock time, so there is no real "events per hour/day" trend until an event table
exists; the events page loads stored events of the 25 most recent analyses with events; the dashboard polls every 3 s while an analysis runs.

## Alerts and incidents (Milestone 8)

**Event → Rule → Alert → Incident.** An *analysis event* is something the CV layer observed (zone entry/exit, line crossing),
stored on its analysis. An *alert* is an event that satisfied a rule. An *incident* is a group of alerts of one analysis that
an operator chose to track together. Nothing here is live CCTV: times are **video timestamps**; "alert generated" is the wall-clock
time the alert row was created.

- **Rules** (`app/services/alert_rules.py`, pure and deterministic): zone entry → `warning` ("Restricted Zone Entry"); zone exit and
  line crossing → `normal`. `critical` exists in the model/API/UI but **no rule assigns it**. Severity is a review label, not a threat
  score. `ALERT_MIN_SEVERITY` (default `normal`) drops events below a severity; `MAX_INCIDENT_ALERTS` caps an incident.
- **Generation**: once, when an analysis finishes, from its stored events (no per-frame work), inside a savepoint so an alerting failure
  can never fail the analysis. Each event has a stable key (`analysis:z|l:source:track:type|direction:frame`) with a unique constraint
  per analysis, so reprocessing never duplicates. `POST /api/analyses/{id}/alerts/sync` back-fills older analyses (idempotent).
  Only events kept on the analysis row (up to `MAX_STORED_*_EVENTS`) can produce alerts.
- **Lifecycle**: `new → acknowledged → resolved`, `resolved → new` (reopen); invalid transitions return 409; every change is stored in
  `alert_history`. Resolving an incident also resolves its alerts.
- **Evidence** is built only from stored data: video, analysis, frame, video timestamp, class, track, zone/line, event metadata, links
  to the annotated video (seeking to the event) and source video, and a snapshot rendered on demand from the real source frame with the
  analysis' zone/line snapshot and the tracked box drawn on it (cached under `EVENT_DIRECTORY/snapshots`). If the frame cannot be
  read the UI falls back to the video links.
- **API**: `GET /api/alerts` (filters: severity, status, alert_type, zone_id, line_id, class_name, analysis_id, incident_id,
  created_from/to; sort; limit/offset), `/alerts/summary`, `/alerts/rules`, `/alerts/{id}`, `/alerts/{id}/snapshot`,
  `POST /alerts/{id}/acknowledge|resolve|reopen`, `GET/POST /api/incidents`, `GET /incidents/{id}`,
  `POST /incidents/{id}/acknowledge|resolve|reopen|notes`.
- **UI**: Alert Center (`/alerts`), Incidents (`/incidents`), alert drawer, nav badge, dashboard alert KPIs and recent alerts, alert
  markers in Video Analysis → Recent Events, Settings → Alerts (rules + opt-in browser notifications).
- **Notifications**: the app polls the alert summary every 10 s while open and shows a browser notification only if you enabled it,
  permission is granted, and the number of new alerts increased. No push service, no background worker.
- Severity is shown as icon + text + badge in all seven themes (tone contrast against each theme's surface is unit-tested).

## Advanced analytics and reporting (Milestone 9)

**CV → Events → Alerts/Incidents → Analytics → Reports.** Analytics are descriptive statistics computed **on demand** from data that
already exists: the `Analysis` row, its per-frame results file, the alert/incident tables and the video row. There are no new tables and
nothing runs in the frame loop (`cv/` and the analysis manager are unchanged). Only `completed` / `stopped` analyses are included. A
metric that cannot be computed from the stored data is returned empty/`null` and shown as "n/a" or an empty state, never estimated.

- **Metrics**: detections (total, by class, share, per frame, max in a frame); tracking (unique tracks and by class, average/longest
  duration = first-to-last time seen, average/max active tracks per frame); per zone (entries, exits, entry/exit ratio, peak
  occupancy, by class); per line (crossings, A→B / B→A, by class); alerts (status, severity, type, zone, line, class, acknowledge/resolve
  times); incidents (status, severity, alerts per incident, duration, by zone/line); performance (FPS, processing time, frames, duration,
  resolution, model and settings). Ratios and percentages return `null` when the denominator is 0.
- **Time bases are kept apart**: timelines use **video time** (seconds into the video, fixed-size buckets, one analysis at a time);
  analysis creation time drives the period filter; alert acknowledge/resolve durations are wall-clock. Events carry no wall-clock time,
  so there are no hourly/daily trends.
- **Filters** (all server-side): analysis, video, zone, line, object class, alert severity, alert/incident status, creation period; timeline
  bucket for a single analysis. A class filter uses the per-class counts the analysis stored; a zone or line filter narrows zone, line,
  alert and incident metrics (detections and tracks are not zone-specific, and the UI says so).
- **Key insights** are fixed rules over the numbers (top class, top zone, peak occupancy, direction share, warning share, alert status,
  longest track, FPS, …). Each carries the values it was derived from, ties produce no "most/top" claim, and no rule fires without data.
  They describe results; they are not threat predictions.
- **Compare** two completed analyses (`GET /api/analytics/compare`): difference = B − A, percent = difference / A (`null` with a note when
  A is 0). Detection counts are marked **not comparable** (no difference shown) when the detection settings differ; notes also flag
  different videos, durations and tracking/zone/line configuration, and per-minute rows are given. Tracks, zone events and line crossings
  are still differenced when only the confidence differs, so read them with the note in mind.
- **Report** (`GET /api/reports/{analysis_id}?format=json|csv|pdf`): header, executive summary, detection / tracking / zone / line / alert /
  incident analysis, performance and configuration, key findings, limitations and up to 3 evidence snapshots (the highest-severity alerts,
  rendered from the real source frame by the M8 evidence service). JSON, CSV (one canonical flattening; cells starting with `= + - @` are
  neutralised) and PDF (ReportLab, generated locally) are built from the same report data. `GET /api/analytics/export?format=json|csv`
  exports the filtered analytics.
- **UI**: the existing `/analytics` page keeps its stored-totals charts and gains KPI cards, filters, detection/tracking, zone, line, alert,
  incident and performance sections, key insights, a compare panel and a report/export panel. All colours come from the theme tokens.

### M9 validation (measured)

- **Tests**: backend 440 passed (38 new in `tests/test_analytics.py`), frontend 212 passed (20 new), production build passes.
- **Real data** (`vtest.avi`, 795 frames, 768×576, `yolo11n.pt` on CPU, `imgsz` 320, tracking on, one zone, one line): analysis #1 gave
  6,058 detections (person 4,092 / car 1,171 / truck 795), 65 tracks, zone `road` 26 entries / 23 exits (peak occupancy 4), line `gate`
  21 crossings (11 A→B, 10 B→A), 70 alerts (44 normal, 26 warning). A script recomputed these from the raw results file and the M5/M6/M8
  APIs and compared them with the M9 output, the report, the JSON/CSV exports and the PDF text: 83/83 checks matched, including the timeline
  bucket sums, filters and compare. The PDF (4 pages) was also rendered and inspected.
- **Browser (Chromium, real backend)**: 26/26 checks passed - KPIs and filtered numbers equal the API, charts render, insights equal the
  server's, compare (incomparable and same-settings cases), report preview with a real 768×576 evidence frame, PDF/JSON/CSV downloads by
  click, all 7 themes without horizontal overflow, desktop/tablet/mobile without overflow, every route loads, and no console errors, page
  errors, failed API calls or failed requests.
- **Performance** (same machine, 2 vCPU CPU-only, same `vtest.avi` flow, `imgsz` 320, tracking + zone + line, M8 commit vs M9 alternating
  M8/M9/M8/M9, 3 runs each, fresh server and database per block): M8 36.8–40.9 FPS (mean 39.0, 6 runs), M9 35.5–38.8 FPS (mean 37.3, 6 runs).
  The 1.7 FPS (4.3%) gap is inside the run-to-run spread seen within each version, and M9 changes nothing in `cv/` or the analysis
  manager, so no analytics overhead on the frame loop is expected or measured. Absolute FPS varies with machine state: an earlier M9
  analysis right after a restart reported 24 FPS under the same settings, so compare FPS only from interleaved runs like these.
  No detection accuracy was measured: no ground-truth labels exist for the sample video.

## Live and multi-camera operations (Milestone 10)

`Camera source -> continuous processing -> detection -> tracking -> zones/lines -> events -> alerts -> unified monitoring`, for several
cameras at once. It reuses the recorded-video components unchanged: the same `DetectionPipeline`, ByteTrack `TrackingPipeline`,
`ZoneMonitor` / `LineMonitor`, and the Milestone 8 rule engine and alert tables (`alert_service.create_alerts` is shared by recorded and
live alerts). Dependency direction stays `frontend -> api -> services -> cv`.

- **Cameras** (`/cameras`): register RTSP, HTTP (MJPEG), local webcam, or a *simulated* camera backed by an uploaded video. Name, location,
  building, gate, floor and optional latitude/longitude are stored and shown in the camera list, monitoring tiles, event stream, alerts,
  evidence and filters. Enable/disable, start/stop, connection test, edit, delete. Status: Online, Connecting, Offline, Error, Disabled.
- **Per-camera worker**: a capture thread feeds a one-frame buffer (a newer frame replaces an unread one and is counted as dropped, so memory
  and latency are bounded) and a processing thread runs the standard pipelines at most `max_fps` times a second (default `LIVE_MAX_FPS=8`).
  One model is shared by all cameras behind one lock. A live session is an `Analysis` row with `camera_id` set, so alerts, evidence and M9
  analytics work on it; `/api/analytics?camera_id=` scopes analytics to one camera, and default analytics still cover recorded analyses only.
- **Reconnect**: exponential back-off (`LIVE_RECONNECT_INITIAL_S` doubling to `LIVE_RECONNECT_MAX_S`); `error` after
  `LIVE_MAX_RECONNECT_ATTEMPTS` or repeated processing errors; a camera not delivering frames for `LIVE_STALE_AFTER_S` is shown Offline.
  Processing errors rebuild that camera's tracker only. One camera's failure does not touch another's state, and the app keeps running.
- **Zones and lines are per camera** (drawn on the camera's real frame, camera-specific tables rows); events and alerts carry the camera.
  Ongoing events do not repeat alerts (one alert per event key per session); a real evidence frame is stored at the moment of each live alert.
- **Live Monitoring** (`/live`): 1 / 2 / 4 / all grid, per-tile name, location, status, FPS, active tracks, alerts and latest event; selecting a
  tile opens a larger detail view with that camera's metrics. The unified stream lists alerts of all live cameras, filterable by camera,
  event type, severity, status and time, with the Milestone 8 lifecycle and evidence drawer. The UI polls the API (no websocket).
- **Related Activity** (not identity): only between cameras an operator links, and only for alerts within the link's time window
  (default `CORRELATION_DEFAULT_GAP_S=30`) with the same object class; each result lists its basis and states that it does not confirm that
  the same person or vehicle appeared on both cameras. There is no re-identification and no facial recognition.
- **Credentials**: a URL's user:password (or separate username/password) is split off and stored apart from the address; responses, logs,
  analytics and evidence only carry `has_credentials`. Source URLs are restricted to `CAMERA_ALLOWED_SCHEMES` (rtsp, rtsps, http, https), and a
  camera can never name a filesystem path (a simulated camera refers to an uploaded video id). **Credentials are stored in plaintext in the local
  SQLite database**; encryption and access control are left for Milestone 12.
- **Safeguards**: `MAX_LIVE_CAMERAS` (default 6), one-frame buffers, latest-frame JPEG only, `LIVE_MAX_SESSION_ALERTS` and capped stored events,
  OpenCV handles released in `finally`, threads joined on stop/shutdown. `/api/live/status` reports per-camera and overall FPS, drops, latency,
  server CPU/RAM and a load indicator.

### M10 validation (measured)

Conditions: 2 vCPU, 8 GB RAM, CPU only, `yolo11n.pt` at `imgsz` 320, tracking + one zone + one line per camera, default 8 FPS cap, via
`scripts/validate_live.py`. Each "camera" is an **independent simulator process** (`scripts/camera_simulator.py`, authenticated HTTP MJPEG over
localhost) but **all play the same recorded footage (`vtest.avi`) at different start offsets**: this tests the platform's concurrency, isolation and
reconnection, not detection on varied scenes. **Real RTSP was not validated** (no RTSP server could be run here); OpenCV's RTSP path is enabled
(TCP transport) but untested end to end, and no physical webcam was tested.

- **Tests**: backend 503 passed (63 new in `tests/test_cameras.py`), frontend 257 passed (45 new), production build passes.
- **Single camera**: online at 7.99 FPS (cap 8; capture ~10 FPS, ~20% of captured frames dropped by design), latency 78-85 ms mean (max ~97 ms),
  inference ~27-29 ms. Over a 30 s window it produced 44 events and 44 alerts (zone entry/exit and line crossing, severity from the M8 rules),
  every alert carrying camera name and location; 50 alerts after the reconnect step, 0 duplicate event keys, and the evidence frame was a real JPEG.
- **Disconnect / reconnect**: with the simulator killed the camera was reported Offline after 0.4 s while the API stayed healthy. Once the
  simulator was back, processing resumed after 10.2 s in this run (the back-off had grown to its 15 s cap after several failed attempts) and 5.1 s
  in the isolation run. No restart of the server was needed.
- **Simultaneous cameras** (36 s measurement after 12 s warm-up per step; per-camera processing FPS mean):

| Cameras | Per-camera FPS | Aggregate FPS | Latency mean (max) | Dropped | Server CPU mean (of 200%) | Server RSS |
|---|---|---|---|---|---|---|
| 1 | 7.99 | 7.99 | 78 ms (90) | 20% | 25% | 836 MB |
| 2 | 7.99-8.00 | 15.99 | 78 ms (90) | 20% | 52% | 861 MB |
| 3 | 7.88-7.98 | 23.80 | 79-82 ms (91) | 20-21% | 73% | 889 MB |
| 4 | 7.98-7.99 | 31.94 | 78-86 ms (106) | 20% | 98% | 917 MB |
| 6 | 5.77-5.80 | 34.77 | ~222 ms (253) | ~43% | 111% | 966 MB |

  **Tested reliable limit on this machine: 4 simultaneous cameras at the 8 FPS cap** (every camera held the cap with ~80 ms latency).
  5 cameras were not tested. At 6 cameras the shared model saturates: each camera falls to ~5.8 FPS with ~220 ms latency and ~43% drops, aggregate
  throughput barely rises (34.8 vs 31.9 FPS), so 6 is the configured maximum but not a reliable operating point here. The load indicator still read
  "normal" at 6 (its thresholds are a heuristic: a camera dropping over 50% of frames or load above 1.5 per CPU), so do not treat it as a capacity gauge.
- **Failure isolation** (3 cameras running): killing camera V02's source left V01 and V03 Online with 7.99 / 7.98 FPS (before: 7.99 each), 0
  processing errors on either; V02 showed Offline with reconnect attempts and was Online again 5.1 s after its source returned. Threads went
  7 -> 16 with three cameras running and back to 7 after stopping; open file descriptors 27 -> 30 -> 27. Server RSS did not fall after stopping
  (987 MB, model and runtime memory stay resident).
- **Related Activity**: with V01-V02 and V02-V03 linked, the API returned related pairs, each with its basis (linked cameras, gap within the window,
  same class). Because every camera plays the same footage, the number of pairs (16,951 within two hours of test traffic) says nothing about real
  correlation; it only shows the mechanism and wording. Unit tests cover link/window/class rules, symmetry, unlinked cameras and recorded alerts.
- **Browser (Chromium, real backend, 4 simulated cameras)**: cameras added through the form (a `file://` source was rejected with the server's message),
  the password never appeared in the page, zone and line drawn on a camera's real frame, all four started from the UI, live frames loaded in all four tiles
  (768x576), 1/2/4/all layouts, detail view, stream filters by camera / type / severity, live alert drawer with evidence, camera links, one camera taken
  down (its tile turned Offline, the others stayed Online), 7 themes captured, no horizontal overflow on mobile (390 px) or tablet (820 px). The only
  console/HTTP errors were the 422 from the deliberate invalid-source test. FPS shown in this browser run (about 2.9 with four cameras) is **not** a performance
  measurement: Chromium, the Vite dev server and screenshots shared the same two CPUs.
- No detection accuracy was measured, and nothing here compares live FPS with M9's recorded-video FPS (different pipeline, caps and settings).

## Production hardening (Milestone 11)

No new features: the existing live pipeline was made safer to leave running.

- **Startup validation** (`core/startup.py`): the app refuses to start on an unwritable data directory, empty `ALLOWED_CLASSES`, a malformed CORS origin,
  `LIVE_RECONNECT_INITIAL_S > LIVE_RECONNECT_MAX_S`, or stall timeouts that contradict each other. Risky-but-valid settings (model missing, CORS `*`,
  `MAX_LIVE_CAMERAS` high for the CPU count, low disk) are warnings shown by `/api/health/ready`.
- **Health**: `GET /api/health/live` (process only) and `GET /api/health/ready` (database, storage, free disk, model, camera workers, shared model gauge;
  HTTP 503 with a `problems` list). `GET /api/health` is unchanged.
- **Camera watchdog** (`CameraManager.check_workers`, run every `LIVE_WATCHDOG_INTERVAL_S`): detects a dead capture/processing thread, a stalled capture,
  or a stalled processing loop, and restarts the camera, at most `LIVE_WATCHDOG_MAX_RESTARTS` times per `LIVE_WATCHDOG_WINDOW_S`; beyond that the camera is
  put in `error` instead of restart-looping. A call into the shared model waits at most `LIVE_INFERENCE_TIMEOUT_S`; a hung call is abandoned and the model lock
  rotated so other cameras keep running.
- **HTTP**: every response carries `X-Request-ID` (sanitised if supplied) and logs include it; bodies over `MAX_JSON_BODY_KB` get 413; requests slower than
  `SLOW_REQUEST_MS` log a warning; unexpected errors return a JSON 500 with the request id (traceback only in the log); database lock/pool exhaustion returns
  503 + `Retry-After`.
- **SQLite**: WAL, busy timeout (`SQLITE_BUSY_TIMEOUT_MS`), connection pre-ping, checkpoint at shutdown.
- **Storage**: live snapshots are pruned oldest-first above `LIVE_SNAPSHOT_CACHE_MAX_MB`; orphan `.part` files and snapshots of deleted alerts are swept at startup.
- **Frames**: `/frame` encodes one JPEG per camera per new frame and answers `304` to `If-None-Match`.
- **Shutdown**: watchdog first, then cameras within `SHUTDOWN_TIMEOUT_S`, running sessions marked stopped, WAL checkpointed.

### M11 validation (measured)

Conditions: same 2 vCPU / 8 GB CPU-only machine and simulator setup as M10 (same recorded footage on every camera; MJPEG simulator, not RTSP).
Tooling: `scripts/soak_live.py` (cameras + viewers + chaos + malformed requests, samples the server process), `scripts/bench_frames.py`.

- **Tests**: backend 552 passed (49 new in `tests/test_hardening.py`, including an OpenAPI-driven fuzz of every `/api` route), frontend 257 passed, production build passes.
  One existing test (`test_cameras.py`, thread-leak check) had its thread-name matcher narrowed to `cam<id>-` because the new watchdog thread's name also starts with
  `cam`; its assertions are unchanged.
- **Bugs found by the new tests/soak and fixed**: a very large integer id returned HTTP 500 (now 422; 26 of 273 malformed requests failed this way in the baseline soak);
  deeply nested JSON returned 500 (now 422) and there was no body-size limit (now 413); the 500 response did not carry the request id.
- **Soak, 9 min, 3 cameras, 2 viewers, scheduled source kills (11-23 s) and API stop/start (7 chaos events)**, before (M10 code) vs after:

| | Before (`a47ed54`) | After (M11) |
|---|---|---|
| 5xx on viewer requests / on malformed requests | 0 / 26 | 0 / 0 |
| Camera FPS when online | 7.98 | 7.96 |
| Threads (first-third → last-third mean) | 17.5 → 17.1 | 18.8 → 18.7 |
| Open fds | 30-31 | 30-31 |
| Data directory at end (snapshot cache limit 64 MB in "after") | 154 MB | 70 MB |
| DB `integrity_check` / foreign-key violations / duplicate event keys | ok / 0 / 0 | ok / 0 / 0 |
| RSS slope | +5.4 MB/min | +8.1 MB/min |

  Threads and file descriptors stayed flat and every session was closed. The **RSS growth is not explained**: it was present before M11 and is larger in this run;
  9 minutes cannot separate warm-up (allocator, per-camera buffers, caches) from a slow leak, so treat it as an open question. It ended at about 950 MB.
  The "after" run's last sample shows one camera Offline only because the final scheduled source kill had just happened. The watchdog never had to restart a camera in this run
  (restarts are covered by tests with injected faults, not by this soak).
- **Process kill and restart (real server, 3 live cameras)**: SIGTERM: process exited in 2.2 s (application shutdown 0.11 s), all sessions `stopped`, WAL checkpointed.
  SIGKILL: on restart the 3 sessions left `running` were closed with a warning, `integrity_check` ok, a camera started again normally.
- **Performance regression check** (old M10 code vs M11 code, alternating, same machine and time): 4 cameras, 30 s, light polling: camera FPS 6.3-6.9 (old) vs 6.5-6.9 (new),
  server CPU 106-108% for both. No difference. **The machine was slower than during the M10 run** (the same 4-camera test now gives about 6.6 FPS per camera instead
  of 8 and ~190 ms latency, versus 8 and ~80 ms in M10), so absolute numbers in the M10 table were not reproduced today; the old and new code are equal under identical conditions.
- **Frame cache A/B** (3 cameras, 8 viewers polling every 0.25 s, 25 s, 4 runs each): median latency 11.8 → 13.4 ms, p95 26.7 → 28.8 ms, server CPU 114.9% → 108.7%, camera FPS 6.6 → 7.0 (within noise).
  So the cache saves a few CPU points at a small latency cost. A tight-loop viewer flood on the same two CPUs lowers camera FPS regardless of the endpoint, so that test says little about real viewers.

## Authentication, roles and audit (Milestone 12)

**Sign-in.** Every API route except `/api/health`, `/api/health/live`, `/api/health/ready` (minimal detail for non-admins) and the
`/api/auth/*` sign-in routes requires a session. A session is a random opaque token (only its SHA-256 is stored), sent as an
`HttpOnly`, `SameSite=Lax` cookie scoped to `/api` (or as `Authorization: Bearer` for scripts). Cookie-authenticated writes are
refused when the `Origin` header is a foreign site (CSRF). Sessions expire after `SESSION_TTL_HOURS` (12) or `SESSION_IDLE_MINUTES`
(120) idle. Passwords are hashed with scrypt (stdlib, per-user salt), must be 10-128 characters, not a common password, not
contain the username. After 5 failed sign-ins the account is locked for 15 minutes (HTTP 429).

**First admin.** Either set `BOOTSTRAP_ADMIN_USERNAME` / `BOOTSTRAP_ADMIN_PASSWORD` once (used only while no user exists; remove them
afterwards) or run `python scripts/create_admin.py` (prompts; the password is not echoed). Scripts that call a protected server
(`soak_live.py`, `bench_frames.py`, `validate_live.py`) read `BV_USERNAME` / `BV_PASSWORD`.

**Roles.** Public self-registration (`ALLOW_PUBLIC_REGISTRATION`) can only create a read-only `DEMO_VIEWER`; the endpoint has no role
field and refuses one. Every other account is created by an ADMIN (Users page), who can change roles, activate/deactivate,
reset a password (temporary, forced change at next sign-in) and revoke sessions. The last active admin cannot be demoted or deactivated.

| Permission | Admin | Operator | Analyst | Viewer | Demo viewer |
|---|:-:|:-:|:-:|:-:|:-:|
| View lists, status, alerts, incidents, results, analytics | yes | yes | yes | yes | yes |
| View live frames, snapshots, video, evidence | yes | yes | yes | yes | no |
| Export reports | yes | yes | yes | no | no |
| Upload/delete video, run analysis, zones and lines, acknowledge/resolve alerts, incidents, start/stop cameras | yes | yes | no | no | no |
| Add/edit/delete cameras, see camera addresses | yes | no | no | no | no |
| Manage users, view audit log | yes | no | no | no | no |

The table is enforced by a single route-to-permission map; an unmapped route is refused for everyone, and a test fails if a route is missing.
The UI also hides what a role cannot do, but that is convenience only: the server decides.

**Audit log.** Append-only (`audit_logs`): sign-in/out/failures/lock-outs, registration, user and role changes, password resets,
session revocations, camera create/update/delete/start/stop, uploads, analyses, zones/lines, alert and incident actions and every
denied request. Admins read and filter it (Audit page, `/api/admin/audit`). Details are scrubbed of passwords, tokens and
URL credentials; unknown usernames typed at the login form are never stored.

**Camera credentials.** Camera usernames/passwords are encrypted at rest (Fernet, key derived from `SECRET_KEY`; without it a
random key file `data/.secret_key` is created, mode 0600). Existing plaintext values are encrypted on startup. They are never returned by the API
(only `has_credentials`) and the log filter masks URL credentials and bearer tokens. Camera addresses are hidden from roles without `camera.manage`.

### M12 validation (measured on this machine, 2 CPUs, no GPU)

- Backend 622 tests, frontend 292 tests, production build: all pass. 70 of the backend tests are new auth/RBAC/audit/crypto tests
  (`tests/test_auth.py`); the frontend added 35.
- Existing tests were not removed or weakened; only fixtures changed so the test client signs in as an admin (`conftest.py`,
  `test_cameras.py`, `test_hardening.py`), plus one M11 timing-flaky test made deterministic.
- Browser E2E (Playwright, real server, real YOLO model, simulated cameras): 44/44 checks, 0 console/page errors. Covered: all 7 themes,
  no horizontal overflow at 390 and 820 px, forced password change, demo registration (role escalation refused), per-role UI, server 403s,
  session revocation on deactivation and role change, audit content without secrets, a stale cookie refused after sign-out.
- API regression of M2-M11 behaviour on a fresh server: 25/25. (An earlier 23/25 came from running it on a database already used by the E2E, not a regression.)
- Authentication overhead, live-frame polling (3 cameras, 8 viewers, 0.25 s interval, 25 s, 3 runs each, medians):

  | | before M12 (`aa7c8c0`) | M12, no cache | M12, 5 s session cache |
  |---|---|---|---|
  | p50 latency | 14.0 ms | 18.3 ms | 15.8 ms |
  | p95 latency | 30.6 ms | 42.9 ms | 32.4 ms |
  | server CPU | 108.8% | 110.7% | 109.8% |

  Camera FPS under load varied between runs (about 6.4-7.4) and I do not claim a difference. The cache (`AUTH_CACHE_TTL_S`) trades one thing:
  a change made directly in the database or by a second server process is seen after at most 5 s; logout, revocation, role change, deactivation
  and password change made through this server apply immediately.

## Limitations (current)

- Security (Milestone 12): the login throttle and session cache are in memory and per process (not shared across several servers); there is no key rotation for stored camera credentials; no MFA, no e-mail invitations (an admin creates the account and hands over a temporary password); the audit log has no retention/pruning policy; the session cookie is only `Secure` when `COOKIE_SECURE=true` (set it behind HTTPS); public registration should be turned off (`ALLOW_PUBLIC_REGISTRATION=false`) in a real deployment; the frontend permission gating is UX only; no penetration test was done; RTSP and physical webcams remain unvalidated.

- Hardening (Milestone 11): a model call hung inside native code cannot be killed, only abandoned (the lock is rotated and readiness reports it; restart the server); the soak was 9 minutes, so slow leaks below the noise are not excluded; the watchdog's real-world restart path was exercised by injected faults in tests only; RTSP is still unvalidated.

- Live (Milestone 10): real RTSP and physical webcams are untested; there is no
  WebSocket push (the UI polls every 1-3 s); live alerts and sessions are not shown in the M9 analytics UI (the API accepts `camera_id`); Related
  Activity is correlation by time, class and operator-configured links only; live sessions keep at most the capped stored events plus the latest
  JPEG per camera; a stopped session does not resume, a new start creates a new session.

- Analytics: unique-track counts can overstate real counts when tracks fragment; track duration is first-to-last time seen; stored events
  are capped on the analysis row (totals stay exact, but per-class zone figures and event-based timelines use the stored events only); there
  is no forecasting.

- Recorded-video alerts are generated at analysis end from stored events (see Milestone 8); live cameras raise alerts as events happen (Milestone 10). Zone and line events are stored on the analysis row (capped by
  `MAX_STORED_ZONE_EVENTS` / `MAX_STORED_LINE_EVENTS`) and in the results file; the old M1 `events`/`cameras` tables are unused.
- Incidents are created manually (no automatic grouping); there are no bulk alert actions, assignees or escalation. Alerts keep a name snapshot of their zone/line, so deleting a zone does not delete its alerts.
- Zone limits: the debounce counts processed frames, so it covers more video time with `frame_skip > 1`. Zones need
  tracking. A track that stays hidden is only closed after `TRACK_BUFFER` frames, so a `track_ended` EXIT can be reported
  up to that many frames after the object was last seen. A reference point depends on the detector's box: a partly
  hidden person's box bottom may not be their feet. There is no perspective or ground-plane calibration. Detection counts are
  **per-frame detections, not unique objects**; use the track counts for unique objects. Track counts overstate
  the true number of people when tracks fragment (occlusion, a detector miss longer than the buffer, or frame skipping).
- No GPU on this machine; all inference is measured CPU-only (see Performance above).
- Browsers only play some codecs. MP4 (H.264) plays everywhere; AVI/MOV/MKV files are
  stored and analysable but may not preview in the browser. Annotated output is always
  written as H.264 MP4, so it always plays back.
- Early rejection of an oversized upload can make a browser or the Vite dev proxy see a
  closed connection instead of the 413 message. The UI checks size first, and shows an
  explanatory message if this happens.
- Tables are created with `create_all`; only *additive* column changes are applied to existing databases (see
  above). A migration tool (Alembic) will be needed for anything more.
- Upload bodies are spooled by the web framework before the size check when a client
  omits `Content-Length`; the limit is still enforced and nothing is stored.
- Model weights are downloaded by `scripts/download_model.py`, not committed to git
  (`models/` is in `.gitignore` except for `.gitkeep`).
