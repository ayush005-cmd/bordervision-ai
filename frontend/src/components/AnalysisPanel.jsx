import { useEffect, useRef, useState } from "react";
import { Link, useInRouterContext } from "react-router-dom";
import { Siren, Activity, Crosshair, Gauge, Layers, Play, Route, ScanSearch, Square, Zap } from "lucide-react";
import { api } from "../services/api";
import { useAuth } from "../hooks/useAuth";
import { useAnalysis } from "../hooks/useAnalysis";
import { Badge, Card, StatusPill, useToast } from "./ui";
import { formatClock } from "../utils/format";
import { eventKey } from "../utils/alerts";
import { SeverityBadge } from "./alerts/AlertBadges";

function Stat({ label, value }) {
  return (
    <div>
      <dt className="text-xs text-muted">{label}</dt>
      <dd className="tabular font-medium text-fg">{value}</dd>
    </div>
  );
}

function Section({ icon: Icon, title, children, testid }) {
  return (
    <section className="border-t border-line pt-4 first:border-0 first:pt-0" data-testid={testid}>
      <h4 className="mb-2.5 flex items-center gap-2 text-sm text-fg">
        <Icon className="h-4 w-4 text-primary" aria-hidden="true" /> {title}
      </h4>
      {children}
    </section>
  );
}

const MAX_EVENTS_SHOWN = 50;
const MAX_RECENT_LINE_EVENTS = 20;
const formatTime = formatClock;
const isFinished = (a) => !["queued", "running", "stopping"].includes(a.status);

// Stored zone/line events of a finished analysis. Fetched once per analysis (and again if the counts change);
// never while the analysis is running, and never when nothing was recorded.
function useAnalysisEvents(analysis) {
  const [zone, setZone] = useState({ body: null, error: null });
  const [line, setLine] = useState({ body: null, error: null });
  const finished = analysis ? isFinished(analysis) : false;
  const id = analysis?.id;
  const zoneCount = analysis?.zone_event_count;
  const lineCount = analysis?.line_event_count;

  useEffect(() => {
    let cancelled = false;
    if (!finished || !zoneCount) { setZone({ body: null, error: null }); return undefined; }
    api.getZoneEvents(id).then((body) => !cancelled && setZone({ body, error: null })).catch((e) => !cancelled && setZone({ body: null, error: e.message }));
    return () => { cancelled = true; };
  }, [id, finished, zoneCount]);

  useEffect(() => {
    let cancelled = false;
    if (!finished || !lineCount) { setLine({ body: null, error: null }); return undefined; }
    api.getLineEvents(id).then((body) => !cancelled && setLine({ body, error: null })).catch((e) => !cancelled && setLine({ body: null, error: e.message }));
    return () => { cancelled = true; };
  }, [id, finished, lineCount]);

  return { zone, line };
}

// Alerts generated from this analysis' events (Milestone 8), keyed by event identity so each event row can link
// to its alert. Failures are silent on purpose: the events themselves must still render without alerts.
function useAnalysisAlerts(analysis) {
  const [state, setState] = useState({ byKey: new Map(), count: null });
  const finished = analysis ? isFinished(analysis) : false;
  const id = analysis?.id;
  const events = (analysis?.zone_event_count || 0) + (analysis?.line_event_count || 0);
  const load = () => {
    if (!finished || !events) { setState({ byKey: new Map(), count: null }); return () => {}; }
    let cancelled = false;
    Promise.resolve().then(() => api.listAlerts({ analysis_id: id, limit: 200 })).then((body) => {
      if (cancelled) return;
      const items = Array.isArray(body?.items) ? body.items : [];
      setState({ byKey: new Map(items.map((a) => [a.event_key, a])), count: body?.total ?? items.length });
    }).catch(() => !cancelled && setState({ byKey: new Map(), count: null }));
    return () => { cancelled = true; };
  };
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(load, [id, finished, events]);
  return { ...state, reload: load };
}

function AlertLink({ alert }) {
  const routed = useInRouterContext();
  const body = <><Siren className="h-3 w-3" aria-hidden="true" />Alert #{alert.id}</>;
  const cls = "badge badge-primary no-underline hover:underline";
  return (
    <span className="inline-flex items-center gap-1" data-testid="event-alert" data-alert-id={alert.id}>
      <SeverityBadge severity={alert.severity} />
      {routed ? <Link to={`/alerts?alert=${alert.id}`} className={cls}>{body}</Link> : <a href={`/alerts?alert=${alert.id}`} className={cls}>{body}</a>}
    </span>
  );
}

// Per-zone summary of an analysis (only when zones were monitored).
function ZoneResults({ analysis }) {
  const rows = Object.entries(analysis.zone_stats || {});
  return (
    <div data-testid="zone-results">
      <div className="overflow-x-auto">
        <table className="data-table">
          <thead><tr><th>Zone</th><th>Inside now</th><th>Max inside</th><th>Entries</th><th>Exits</th></tr></thead>
          <tbody>
            {rows.map(([id, z]) => (
              <tr key={id}>
                <td className="font-medium text-fg">{z.name}</td>
                <td className="tabular">{z.occupancy}</td>
                <td className="tabular">{z.max_occupancy}</td>
                <td className="tabular">{z.entries}</td>
                <td className="tabular">{z.exits}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-2 text-xs text-muted">
        A zone event needs the object's ground point inside for a few consecutive frames (debounce), so brief
        flicker at the edge is ignored. Zones were fixed when this analysis started.
      </p>
    </div>
  );
}

// Line-crossing totals and per-line counts of an analysis (only when lines were monitored).
function LineResults({ analysis }) {
  const rows = Object.entries(analysis.line_stats || {});
  const sum = (key) => rows.reduce((n, [, l]) => n + (l[key] || 0), 0);
  return (
    <div data-testid="line-results">
      <dl className="grid grid-cols-3 gap-x-6 gap-y-2 text-sm">
        <Stat label="Total crossings" value={sum("total")} />
        <Stat label="A→B" value={sum("a_to_b")} />
        <Stat label="B→A" value={sum("b_to_a")} />
      </dl>
      <div className="mt-3 overflow-x-auto">
        <table className="data-table">
          <thead><tr><th>Line</th><th>Total</th><th>A→B</th><th>B→A</th><th>By class</th></tr></thead>
          <tbody>
            {rows.map(([id, l]) => (
              <tr key={id}>
                <td className="font-medium text-fg">{l.name}</td>
                <td className="tabular">{l.total}</td>
                <td className="tabular">{l.a_to_b}</td>
                <td className="tabular">{l.b_to_a}</td>
                <td className="text-fg2">
                  {Object.entries(l.by_class || {}).map(([cls, c]) => `${cls} ${c.a_to_b}/${c.b_to_a}`).join(", ") || "—"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-2 text-xs text-muted">
        A crossing is counted when an object's ground point moves from one side of the line to the other (a few pixels
        clear of it, so edge jitter is ignored). Lines were fixed when this analysis started.
      </p>
    </div>
  );
}

// Newest-first feed of the stored zone and line events of the analysis.
function RecentEvents({ analysis, events, alerts }) {
  const { can } = useAuth();
  const { zone, line } = events;
  const alertFor = (key) => alerts?.byKey.get(key);
  const recent = line.body ? [...line.body.events].reverse().slice(0, MAX_RECENT_LINE_EVENTS) : [];
  return (
    <div className="space-y-3" data-testid="recent-events">
      {zone.error && <p role="alert" className="text-xs text-danger">{zone.error}</p>}
      {line.error && <p role="alert" className="text-xs text-danger">{line.error}</p>}
      {zone.body && zone.body.events.length > 0 && (
        <div>
          <h5 className="text-xs font-medium text-muted">
            Events ({zone.body.total} total{zone.body.stored < zone.body.total ? `, first ${zone.body.stored} stored` : ""})
          </h5>
          <ul className="mt-1 max-h-48 space-y-1 overflow-y-auto text-xs">
            {zone.body.events.slice(0, MAX_EVENTS_SHOWN).map((e, i) => (
              <li key={i} className="flex flex-wrap items-center gap-x-2 rounded-md bg-sunken px-2 py-1">
                <Badge tone={e.type === "enter" ? "warning" : "success"} className="uppercase">{e.type}</Badge>
                <span>{e.class_name} #{e.track_id}</span>
                <span className="text-muted">{e.zone_name}</span>
                <span className="text-muted">at {formatTime(e.timestamp_s)} (frame {e.frame_index})</span>
                {e.reason === "track_ended" && <span className="text-muted">· track ended</span>}
                {alertFor(eventKey(analysis.id, e.type === "enter" ? "zone_enter" : "zone_exit", e.zone_id, e.track_id, e.frame_index)) && <AlertLink alert={alertFor(eventKey(analysis.id, e.type === "enter" ? "zone_enter" : "zone_exit", e.zone_id, e.track_id, e.frame_index))} />}
              </li>
            ))}
          </ul>
          {zone.body.events.length > MAX_EVENTS_SHOWN && (
            <p className="mt-1 text-xs text-muted">Showing the first {MAX_EVENTS_SHOWN}; all events are in the results file.</p>
          )}
        </div>
      )}
      {recent.length > 0 && (
        <div>
          <h5 className="text-xs font-medium text-muted">
            Recent crossings ({line.body.total} total{line.body.stored < line.body.total ? `, first ${line.body.stored} stored` : ""})
          </h5>
          <ul className="mt-1 max-h-48 space-y-1 overflow-y-auto text-xs">
            {recent.map((e, i) => (
              <li key={i} className="flex flex-wrap items-center gap-x-2 rounded-md bg-sunken px-2 py-1">
                <Badge tone="info">{e.direction === "a_to_b" ? "A→B" : "B→A"}</Badge>
                <span>{e.class_name} #{e.track_id}</span>
                <span className="text-muted">{e.line_name}</span>
                <span className="text-muted">at {formatTime(e.timestamp_s)} (frame {e.frame_index})</span>
                {alertFor(eventKey(analysis.id, "line_cross", e.line_id, e.track_id, e.frame_index, e.direction)) && <AlertLink alert={alertFor(eventKey(analysis.id, "line_cross", e.line_id, e.track_id, e.frame_index, e.direction))} />}
              </li>
            ))}
          </ul>
        </div>
      )}
      {alerts && alerts.count !== null && (
        <p className="text-xs text-muted" data-testid="event-alert-note">
          {alerts.count > 0
            ? <>{alerts.count} alert{alerts.count === 1 ? "" : "s"} generated from this analysis' events. Rows marked “Alert” matched a rule; the others were only recorded as analysis events.</>
            : <>No alerts exist for this analysis yet.{can("analysis.run") && <> <button type="button" className="text-primary underline" onClick={alerts.onSync}>Generate alerts from its events</button></>}</>}
        </p>
      )}
      {!zone.body && !line.body && !zone.error && !line.error && (
        <p className="text-xs text-muted">
          {isFinished(analysis)
            ? "No zone or line events were recorded for this analysis."
            : "Events are listed once the analysis has finished."}
        </p>
      )}
    </div>
  );
}

export default function AnalysisPanel({ video, state }) {
  const { can } = useAuth();
  // The workspace passes its own analysis state (so the annotated video can live beside the source video);
  // used standalone, the panel loads its own.
  const own = useAnalysis(state ? undefined : video.id);
  const { analysis, loading, error, actionError, isActive, start, stop } = state || own;
  const events = useAnalysisEvents(analysis);
  const alertState = useAnalysisAlerts(analysis);
  const toast = useToast();
  const syncAlerts = async () => {
    try { const r = await api.syncAnalysisAlerts(analysis.id); toast.success(`${r.created} alert${r.created === 1 ? "" : "s"} generated.`); alertState.reload(); }
    catch (e) { toast.error(e.message); }
  };
  const [confidence, setConfidence] = useState(0.35);
  const [tracking, setTracking] = useState(true);
  const prevStatus = useRef(null);

  useEffect(() => {
    const status = analysis?.status;
    if (prevStatus.current && ["running", "stopping", "queued"].includes(prevStatus.current) && status !== prevStatus.current) {
      if (status === "completed") toast.success("Analysis completed.");
      else if (status === "failed") toast.error("Analysis failed.");
      else if (status === "stopped") toast.info("Analysis stopped.");
    }
    prevStatus.current = status || null;
  }, [analysis?.status]); // eslint-disable-line react-hooks/exhaustive-deps

  if (loading) {
    return (
      <Card className="space-y-3 p-5" aria-busy="true">
        <div className="skeleton h-9 w-40" /><div className="skeleton h-4 w-full" /><div className="skeleton h-4 w-2/3" />
        <p className="text-sm text-muted">Loading analysis status…</p>
      </Card>
    );
  }

  const counts = analysis?.counts && Object.keys(analysis.counts).length > 0
    ? Object.entries(analysis.counts).sort((a, b) => b[1] - a[1])
    : null;

  const trackCounts = analysis?.track_counts && Object.keys(analysis.track_counts).length > 0
    ? Object.entries(analysis.track_counts).sort((a, b) => b[1] - a[1])
    : null;

  return (
    <Card className="p-5" data-testid="analysis-panel">
      <div className="flex flex-wrap items-center gap-3">
        {!isActive && can("analysis.run") && (
          <button type="button" onClick={() => start({ confidence, tracking })} className="btn btn-primary">
            <Play className="h-4 w-4" /> Start analysis
          </button>
        )}
        {isActive && can("analysis.run") && (
          <button type="button" onClick={stop} disabled={analysis.status === "stopping"} className="btn btn-danger">
            <Square className="h-4 w-4" /> {analysis.status === "stopping" ? "Stopping…" : "Stop"}
          </button>
        )}
        {analysis && <StatusPill status={analysis.status} />}
        {analysis && (
          <span data-testid="tracking-badge">
            <Badge tone={analysis.tracking_enabled ? "primary" : "neutral"}>
              {analysis.tracking_enabled ? "Tracking enabled" : "Tracking off"}
            </Badge>
          </span>
        )}
      </div>
      {!isActive && (
        <div className="mt-3 flex flex-wrap items-center gap-x-5 gap-y-2">
          <label className="flex items-center gap-2 text-xs text-muted">
            Confidence
            <input
              type="number" min="0.05" max="0.95" step="0.05" value={confidence}
              onChange={(e) => setConfidence(Number(e.target.value))}
              className="w-16 px-1.5 py-0.5"
            />
          </label>
          <label className="flex items-center gap-1.5 text-xs text-muted">
            <input type="checkbox" checked={tracking} onChange={(e) => setTracking(e.target.checked)} />
            Track objects (ByteTrack)
          </label>
        </div>
      )}

      {!analysis && !actionError && (
        <p className="mt-3 text-xs text-muted">
          Detects person, car, motorcycle, bus and truck with a pretrained YOLO model (CPU inference), and can assign each object a persistent track ID.
        </p>
      )}
      {actionError && <p role="alert" className="mt-3 rounded-md bg-danger/10 px-3 py-2 text-sm text-danger">{actionError}</p>}
      {error && <p role="alert" className="mt-3 rounded-md bg-danger/10 px-3 py-2 text-sm text-danger">{error}</p>}

      {analysis && (
        <div className="mt-5 space-y-5">
          {(analysis.status === "running" || analysis.status === "stopping") && (
            <div role="progressbar" aria-valuenow={analysis.progress ?? undefined}>
              <div className="h-2 overflow-hidden rounded-full bg-line">
                <div className="h-full rounded-full bg-primary transition-all" style={{ width: `${analysis.progress ?? 8}%` }} />
              </div>
              <p className="mt-1 text-xs text-muted">
                {analysis.progress != null
                  ? `${analysis.progress}% · frame ${analysis.processed_frames}${analysis.total_frames ? ` / ${analysis.total_frames}` : ""}`
                  : `Processed ${analysis.processed_frames} frames (total unknown)`}
              </p>
            </div>
          )}

          {analysis.status === "failed" && (
            <p role="alert" className="rounded-md bg-danger/10 px-3 py-2 text-sm text-danger">{analysis.error}</p>
          )}

          <Section icon={ScanSearch} title="Detection Summary" testid="section-detection">
            <dl className="grid grid-cols-2 gap-x-6 gap-y-3 text-sm">
              <Stat label="Processed frames" value={analysis.processed_frames} />
              <Stat label="Skipped frames" value={analysis.skipped_frames} />
              <Stat label="Total detections" value={analysis.total_detections} />
              <Stat label="Frames with detections" value={analysis.frames_with_detections} />
              <Stat label="Max objects in one frame" value={analysis.max_in_frame} />
            </dl>
            {counts && (
              <div className="mt-3">
                <h5 className="text-xs font-medium text-muted">Detections by class (summed over processed frames)</h5>
                <ul className="mt-1.5 flex flex-wrap gap-1.5">
                  {counts.map(([name, n]) => (
                    <li key={name} className="rounded-md bg-sunken px-2.5 py-1 text-xs text-fg2">
                      <span className="font-medium capitalize">{name}</span>: <span className="tabular">{n}</span>
                    </li>
                  ))}
                </ul>
                <p className="mt-1.5 text-xs text-muted">
                  Counts are per-frame detections, not unique objects{analysis.tracking_enabled ? " (see unique tracks below)" : " (enable tracking for unique objects)"}.
                </p>
              </div>
            )}
          </Section>

          {analysis.tracking_enabled && (
            <Section icon={Route} title="Tracking Summary" testid="section-tracking">
              <dl className="grid grid-cols-2 gap-x-6 gap-y-3 text-sm">
                <Stat label="Active tracks (latest frame)" value={analysis.active_tracks} />
                <Stat label="Total tracks (unique objects)" value={analysis.total_tracks} />
                <Stat label="Max simultaneous tracks" value={analysis.max_active_tracks} />
              </dl>
              {trackCounts && (
                <div className="mt-3">
                  <h5 className="text-xs font-medium text-muted">Unique tracked objects by class</h5>
                  <ul className="mt-1.5 flex flex-wrap gap-1.5">
                    {trackCounts.map(([name, n]) => (
                      <li key={name} className="rounded-md bg-primary/10 px-2.5 py-1 text-xs text-primary">
                        <span className="font-medium capitalize">{name}</span>: <span className="tabular">{n}</span>
                      </li>
                    ))}
                  </ul>
                  <p className="mt-1.5 text-xs text-muted">
                    Tracks are not identities: if an object stays hidden longer than the tracker's buffer, it gets a new ID.
                  </p>
                </div>
              )}
            </Section>
          )}

          {analysis.zone_monitoring && (
            <Section icon={Layers} title="Restricted Zones" testid="section-zones"><ZoneResults analysis={analysis} /></Section>
          )}

          {analysis.line_monitoring && (
            <Section icon={Crosshair} title="Virtual Lines" testid="section-lines">
              <h5 className="sr-only">Line crossings</h5>
              <LineResults analysis={analysis} />
            </Section>
          )}

          {(analysis.zone_monitoring || analysis.line_monitoring) && (
            <Section icon={Activity} title="Recent Events" testid="section-events"><RecentEvents analysis={analysis} events={events} alerts={{ ...alertState, onSync: syncAlerts }} /></Section>
          )}

          <Section icon={Gauge} title="Performance" testid="section-performance">
            <dl className="grid grid-cols-2 gap-x-6 gap-y-3 text-sm">
              <Stat label="Elapsed" value={`${analysis.elapsed_s.toFixed(1)}s`} />
              <Stat label="Processing speed" value={analysis.fps != null ? `${analysis.fps.toFixed(1)} fps (CPU)` : "—"} />
              <Stat label="Avg inference time" value={analysis.avg_inference_ms != null ? `${analysis.avg_inference_ms.toFixed(0)} ms/frame` : "—"} />
              {analysis.tracking_enabled && (
                <Stat label="Avg tracking time" value={analysis.avg_tracking_ms != null ? `${analysis.avg_tracking_ms.toFixed(1)} ms/frame` : "—"} />
              )}
            </dl>
          </Section>

          {analysis.has_output && !state && can("media.view") && (
            <Section icon={Zap} title={analysis.tracking_enabled ? "Tracked annotated video (class #track ID)" : "Annotated result"}>
              <video
                key={analysis.id}
                src={api.analysisOutputUrl(analysis.id)}
                controls
                preload="metadata"
                className="aspect-video w-full rounded-md bg-black"
              />
            </Section>
          )}
        </div>
      )}
    </Card>
  );
}
