import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { Camera, Radio } from "lucide-react";
import { api } from "../services/api";
import { useCameras } from "../hooks/useCameras";
import { Card, CardHeader, EmptyState, ErrorState, LoadingBlock, PageHeader, Segmented } from "../components/ui";
import CameraTile from "../components/live/CameraTile";
import LiveFrame from "../components/live/LiveFrame";
import LiveStream from "../components/live/LiveStream";
import { CameraStatusBadge, SOURCE_LABEL, fmtFps, locationLabel } from "../components/cameras/CameraBadges";
import { typeLabel } from "../utils/alerts";
import { timeAgo } from "../utils/format";

const LAYOUTS = [{ value: "1", label: "1" }, { value: "2", label: "2" }, { value: "4", label: "4" }, { value: "all", label: "All" }];
const GRID = { 1: "grid-cols-1", 2: "grid-cols-1 md:grid-cols-2", 4: "grid-cols-1 sm:grid-cols-2", all: "grid-cols-1 sm:grid-cols-2 xl:grid-cols-3" };
const LAYOUT_KEY = "bordervision.live.layout.v1";
const readLayout = () => { try { const v = localStorage.getItem(LAYOUT_KEY); return LAYOUTS.some((l) => l.value === v) ? v : "4"; } catch { return "4"; } };

function Detail({ camera }) {
  const r = camera.runtime;
  const rows = r ? [["Processing", `${fmtFps(r.processing_fps)} fps`], ["Capture", `${fmtFps(r.capture_fps)} fps`], ["Latency", `${Math.round(r.latency_ms)} ms (max ${Math.round(r.latency_max_ms)})`],
    ["Inference", `${r.inference_ms} ms`], ["Tracking", `${r.tracking_ms} ms`], ["Dropped frames", `${r.dropped_frames}${r.drop_ratio != null ? ` (${Math.round(r.drop_ratio * 100)}%)` : ""}`],
    ["Active tracks", r.active_tracks], ["Tracks this session", r.total_tracks], ["Events", r.events], ["Alerts", r.alerts], ["Reconnects", r.total_reconnects], ["Processing errors", r.processing_errors]] : [];
  return (
    <Card className="p-5" data-testid="camera-detail">
      <CardHeader icon={Camera} title={camera.name} subtitle={`${locationLabel(camera) || "No location"} · ${SOURCE_LABEL[camera.source_type]}`} actions={<CameraStatusBadge status={camera.status} />} />
      <div className="mt-3 grid gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <div className="overflow-hidden rounded-md"><LiveFrame cameraId={camera.id} active={camera.running} intervalMs={500} label={camera.name} className="aspect-video w-full" /></div>
        <div>
          {r ? <dl className="text-sm">{rows.map(([k, v]) => <div key={k} className="flex justify-between gap-3 border-b border-line py-1 last:border-0"><dt className="text-muted">{k}</dt><dd className="tabular text-fg">{v}</dd></div>)}</dl>
            : <p className="text-sm text-muted">This camera is not running. Start it from <Link to="/cameras" className="underline">Cameras</Link>.</p>}
          {camera.last_error && <p className="mt-2 rounded-md bg-danger/10 px-2 py-1 text-xs text-danger">{camera.last_error}</p>}
        </div>
      </div>
      {r && (
        <div className="mt-4 grid gap-4 md:grid-cols-2">
          <div>
            <h4 className="label-font mb-1 text-xs font-semibold uppercase tracking-wide text-muted">Zone occupancy</h4>
            {Object.keys(r.zone_occupancy || {}).length ? <ul className="text-sm">{Object.entries(r.zone_occupancy).map(([k, v]) => <li key={k} className="flex justify-between"><span>{k}</span><span className="tabular">{v}</span></li>)}</ul> : <p className="text-sm text-muted">No zones configured or nobody inside.</p>}
          </div>
          <div>
            <h4 className="label-font mb-1 text-xs font-semibold uppercase tracking-wide text-muted">Recent events</h4>
            {r.recent_events?.length ? <ul className="text-sm" data-testid="recent-events">{r.recent_events.slice(0, 5).map((e, i) => <li key={`${e.at}-${i}`} className="flex justify-between gap-2"><span className="capitalize">{typeLabel(e.kind === "line_cross" ? "line_crossing" : e.kind)} · {e.class_name} #{e.track_id}</span><span className="text-xs text-muted">{timeAgo(e.at)}</span></li>)}</ul> : <p className="text-sm text-muted">No events in this session yet.</p>}
          </div>
        </div>)}
    </Card>
  );
}

export default function LiveMonitoringPage() {
  const { cameras, status, loading, error, refresh } = useCameras(2000);
  const [layout, setLayout] = useState(readLayout);
  const [params, setParams] = useSearchParams();
  const selectedId = params.get("camera") ? Number(params.get("camera")) : null;
  useEffect(() => { try { localStorage.setItem(LAYOUT_KEY, layout); } catch { /* storage unavailable */ } }, [layout]);

  const visible = useMemo(() => {
    const running = cameras.filter((c) => c.enabled);
    const n = layout === "all" ? running.length : Number(layout);
    return running.slice(0, n);
  }, [cameras, layout]);
  const selected = cameras.find((c) => c.id === selectedId) || null;
  const select = (id) => setParams((p) => { const n = new URLSearchParams(p); if (Number(n.get("camera")) === id) n.delete("camera"); else n.set("camera", String(id)); return n; });
  const c = status?.cameras;

  return (
    <div>
      <PageHeader icon={Radio} title="Live Monitoring" description="Every enabled camera, processed continuously by the same detection, tracking, zone, line and alert pipeline."
        actions={<Segmented label="Grid layout" value={layout} onChange={setLayout} options={LAYOUTS} />} />
      {error && <ErrorState message={error} onRetry={refresh} className="mb-4" />}
      {c && (
        <p className="mb-3 text-xs text-muted" data-testid="live-summary">
          {c.online} online · {c.connecting} connecting · {c.offline} offline · {c.error} error · {c.disabled} disabled
          {status.aggregate.processing_fps != null && <> · {status.aggregate.processing_fps} fps processed in total</>}
          {status.pressure.level !== "normal" && <> · load {status.pressure.level}</>}
        </p>)}
      {loading ? <LoadingBlock lines={5} /> : !cameras.length ? (
        <EmptyState icon={Camera} title="No cameras registered" action={<Link to="/cameras" className="btn btn-primary">Add a camera</Link>}>Register a camera to monitor it here.</EmptyState>
      ) : !visible.length ? (
        <EmptyState icon={Camera} title="No enabled cameras" action={<Link to="/cameras" className="btn btn-primary">Manage cameras</Link>}>Every registered camera is disabled.</EmptyState>
      ) : (
        <div className={`grid gap-3 ${GRID[layout]}`} data-testid="camera-grid" data-layout={layout}>
          {visible.map((cam) => <CameraTile key={cam.id} camera={cam} selected={cam.id === selectedId} onSelect={select} compact={layout === "all"} />)}
        </div>)}
      {cameras.length > visible.length && visible.length > 0 && <p className="mt-2 text-xs text-muted">Showing {visible.length} of {cameras.filter((x) => x.enabled).length} enabled cameras. Choose a larger layout to see more.</p>}
      {selected && <div className="mt-4"><Detail camera={selected} /></div>}
      {selected && <Card className="mt-4 p-5"><CardHeader title="Related Activity for this camera" subtitle="Recent alerts on cameras linked to this one" /><div className="mt-2"><CameraRelated cameraId={selected.id} /></div></Card>}
      <div className="mt-4"><LiveStream cameras={cameras} cameraId={selected ? String(selected.id) : ""} /></div>
    </div>
  );
}

function CameraRelated({ cameraId }) {
  const [pairs, setPairs] = useState(null);
  const [err, setErr] = useState(null);
  useEffect(() => {
    let off = false;
    const load = () => api.liveRelated({ minutes: 30, camera_id: cameraId }).then((d) => !off && (setPairs(d), setErr(null))).catch((e) => !off && setErr(e.message));
    load();
    const t = setInterval(load, 5000);
    return () => { off = true; clearInterval(t); };
  }, [cameraId]);
  if (err) return <ErrorState message={err} />;
  if (!pairs) return <LoadingBlock lines={1} />;
  if (!pairs.pairs.length) return <p className="text-sm text-muted">No possible related events in the last 30 minutes. Link cameras under Cameras to enable this.</p>;
  return (
    <div data-testid="related-pairs">
      <ul className="divide-y divide-line text-sm">{pairs.pairs.slice(0, 8).map((p) => (
        <li key={`${p.a.id}-${p.b.id}`} className="py-2"><span className="font-medium text-fg">Possible Related Event</span>: {p.a.camera_name} {typeLabel(p.a.alert_type).toLowerCase()} and {p.b.camera_name} {typeLabel(p.b.alert_type).toLowerCase()}, {Math.abs(p.gap_s)}s apart, both {p.a.class_name}
          <ul className="list-disc pl-5 text-xs text-muted">{p.basis.map((b) => <li key={b}>{b}</li>)}</ul></li>))}</ul>
      <p className="mt-2 text-xs text-muted">{pairs.disclaimer}</p>
    </div>
  );
}
