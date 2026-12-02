import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Camera, Cpu, Layers, Link2, Pencil, Play, Plus, Radio, Square, Trash2, Wifi } from "lucide-react";
import { api } from "../services/api";
import { useCameras } from "../hooks/useCameras";
import { Badge, Card, CardHeader, EmptyState, ErrorState, KpiCard, LoadingBlock, Modal, PageHeader, useToast } from "../components/ui";
import { CameraStatusBadge, SOURCE_LABEL, fmtFps, locationLabel } from "../components/cameras/CameraBadges";
import CameraForm from "../components/cameras/CameraForm";
import ZoneEditor from "../components/ZoneEditor";
import LineEditor from "../components/LineEditor";
import { formatDateTime, timeAgo } from "../utils/format";
import { useAuth } from "../hooks/useAuth";

function Health({ cam }) {
  const r = cam.runtime;
  if (!r) return <p className="text-xs text-muted">Not running</p>;
  return (
    <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-xs" data-testid="camera-health">
      {[["Processing", `${fmtFps(r.processing_fps)} fps`], ["Capture", `${fmtFps(r.capture_fps)} fps`], ["Latency", r.latency_ms ? `${Math.round(r.latency_ms)} ms` : "—"],
        ["Dropped", r.drop_ratio === null ? "—" : `${Math.round(r.drop_ratio * 100)}%`], ["Reconnects", r.total_reconnects], ["Active tracks", r.active_tracks]].map(([k, v]) => (
        <div key={k} className="flex justify-between gap-2"><dt className="text-muted">{k}</dt><dd className="tabular text-fg">{v}</dd></div>))}
    </dl>
  );
}

function ZonesLinesModal({ camera, onClose }) {
  const ready = camera.width && camera.height;
  return (
    <Modal open onClose={onClose} title={`Zones and lines · ${camera.name}`} wide>
      {!ready ? (
        <p className="text-sm text-muted">The frame size of this camera is not known yet. Start the camera (or use Test connection) once, then draw zones and lines on its real frame.</p>
      ) : (
        <div className="space-y-6">
          <p className="text-xs text-muted">These belong to this camera only. Coordinates are pixels of its {camera.width}×{camera.height} frame; changes apply the next time the camera is started.</p>
          <ZoneEditor camera={camera} />
          <LineEditor camera={camera} />
        </div>
      )}
    </Modal>
  );
}

function LinksPanel({ cameras }) {
  const { can } = useAuth();
  const manage = can("camera.manage");
  const [links, setLinks] = useState(null);
  const [a, setA] = useState("");
  const [b, setB] = useState("");
  const [gap, setGap] = useState("30");
  const [error, setError] = useState(null);
  const load = () => api.listCameraLinks().then(setLinks).catch((e) => setError(e.message));
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { load(); }, []);
  const name = (id) => cameras.find((c) => c.id === id)?.name || `#${id}`;
  async function add(e) {
    e.preventDefault();
    setError(null);
    try { await api.createCameraLink({ camera_a_id: Number(a), camera_b_id: Number(b), max_gap_s: Number(gap) }); setA(""); setB(""); await load(); } catch (err) { setError(err.message); }
  }
  return (
    <Card className="p-5" data-testid="links-panel">
      <CardHeader icon={Link2} title="Camera relationships" subtitle="Related Activity is only evaluated between cameras you link here" />
      {error && <p role="alert" className="mt-2 text-sm text-danger">{error}</p>}
      <ul className="mt-3 divide-y divide-line text-sm">
        {(links || []).map((l) => (
          <li key={l.id} className="flex items-center justify-between gap-3 py-2">
            <span>{name(l.camera_a_id)} <span className="text-muted">↔</span> {name(l.camera_b_id)} <span className="text-xs text-muted">within {l.max_gap_s}s</span></span>
            {manage && <button type="button" className="btn btn-ghost btn-sm" aria-label={`Remove link ${name(l.camera_a_id)} to ${name(l.camera_b_id)}`} onClick={async () => { await api.deleteCameraLink(l.id); load(); }}><Trash2 className="h-3.5 w-3.5" /></button>}
          </li>))}
        {links && !links.length && <li className="py-2 text-muted">No camera pairs are linked.</li>}
      </ul>
      {manage && cameras.length >= 2 && (
        <form onSubmit={add} className="mt-3 flex flex-wrap items-end gap-2" aria-label="Link cameras">
          <label className="flex flex-col gap-1 text-xs text-muted">Camera A<select value={a} onChange={(e) => setA(e.target.value)} required aria-label="Camera A"><option value="">Select</option>{cameras.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select></label>
          <label className="flex flex-col gap-1 text-xs text-muted">Camera B<select value={b} onChange={(e) => setB(e.target.value)} required aria-label="Camera B"><option value="">Select</option>{cameras.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select></label>
          <label className="flex flex-col gap-1 text-xs text-muted">Window (s)<input type="number" min="1" max="3600" value={gap} onChange={(e) => setGap(e.target.value)} className="w-24" aria-label="Window seconds" /></label>
          <button type="submit" className="btn btn-outline btn-sm">Link cameras</button>
        </form>)}
    </Card>
  );
}

export default function CameraManagementPage() {
  const { can } = useAuth();
  const manage = can("camera.manage"), operate = can("camera.operate"), draw = can("zone.manage");
  const { cameras, status, loading, error, refresh } = useCameras(2000);
  const toast = useToast();
  const [form, setForm] = useState(null); // null | "new" | camera
  const [zonesFor, setZonesFor] = useState(null);
  const [confirmDelete, setConfirmDelete] = useState(null);
  const [busy, setBusy] = useState(null);

  async function act(cam, label, fn) {
    setBusy(cam.id);
    try { const r = await fn(); await refresh(); return r; } catch (e) { toast.error(`${label} failed: ${e.message}`); } finally { setBusy(null); }
    return null;
  }
  const probe = (cam) => act(cam, "Connection test", async () => {
    const r = await api.probeCamera(cam.id);
    if (r.ok) toast.success(`${cam.name} is reachable (${r.width}×${r.height}).`); else toast.error(`${cam.name} is not reachable: ${r.error}`);
    return r;
  });

  const c = status?.cameras;
  return (
    <div>
      <PageHeader icon={Camera} title="Cameras" description="Register live sources, control them and watch their health. Uploaded recordings are under Video Sources."
        actions={<><Link to="/sources" className="btn btn-outline">Video sources</Link>{manage && <button type="button" className="btn btn-primary" onClick={() => setForm("new")}><Plus className="h-4 w-4" /> Add camera</button>}</>} />
      {error && <ErrorState message={error} onRetry={refresh} className="mb-4" />}
      <div className="mb-4 grid grid-cols-2 gap-3 lg:grid-cols-4" data-testid="camera-kpis">
        <KpiCard label="Cameras" value={c ? c.total : "—"} hint={c ? `${c.enabled} enabled` : ""} icon={Camera} />
        <KpiCard label="Online" value={c ? c.online : "—"} hint={c ? `${c.running} running of ${status.limits.max_live_cameras} allowed` : ""} icon={Wifi} tone="success" />
        <KpiCard label="Processing" value={status?.aggregate?.processing_fps != null ? `${status.aggregate.processing_fps} fps` : "—"} hint="all running cameras, summed" icon={Radio} />
        <KpiCard label="Load" value={status?.pressure?.level || "—"} hint={status?.resources?.process_rss_mb ? `${status.resources.process_rss_mb} MB used by the server` : ""} icon={Cpu} tone={status?.pressure?.level === "high" ? "danger" : "primary"} />
      </div>
      {loading ? <LoadingBlock lines={4} /> : !cameras.length ? (
        <EmptyState icon={Camera} title="No cameras registered" action={manage ? <button type="button" className="btn btn-primary" onClick={() => setForm("new")}>Add camera</button> : undefined}>
          {manage ? "Add an RTSP or HTTP stream, a local webcam, or a simulated camera backed by an uploaded video." : "An administrator has not registered any cameras yet."}
        </EmptyState>
      ) : (
        <div className="grid gap-4 lg:grid-cols-2 2xl:grid-cols-3" data-testid="camera-list">
          {cameras.map((cam) => (
            <Card key={cam.id} hover className="flex flex-col p-5" data-testid="camera-card" data-camera={cam.name}>
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <h3 className="truncate text-sm text-fg" title={cam.name}>{cam.name}</h3>
                  <p className="truncate text-xs text-muted">{locationLabel(cam) || "No location set"}</p>
                </div>
                <CameraStatusBadge status={cam.status} />
              </div>
              <p className="mt-3 truncate text-xs text-muted" title={cam.source}>{SOURCE_LABEL[cam.source_type]} · <span className="font-mono">{cam.source}</span>{cam.has_credentials && <Badge className="ml-2">credentials stored</Badge>}</p>
              <div className="mt-3"><Health cam={cam} /></div>
              <div className="mt-3 flex flex-wrap items-center gap-2 text-xs text-muted">
                <Badge tone="warning" icon={Layers}>{cam.zone_count ?? 0} zones</Badge><Badge tone="info">{cam.line_count ?? 0} lines</Badge>
                <span title={cam.last_seen_at ? formatDateTime(cam.last_seen_at) : ""}>{cam.last_seen_at ? `Last frame ${timeAgo(cam.last_seen_at)}` : "No frame received yet"}</span>
              </div>
              {cam.last_error && <p className="mt-2 rounded-md bg-danger/10 px-2 py-1 text-xs text-danger" data-testid="camera-error">{cam.last_error}</p>}
              <div className="mt-4 flex-1" />
              <div className="flex flex-wrap gap-2">
                {operate && (cam.running
                  ? <button type="button" className="btn btn-outline btn-sm" disabled={busy === cam.id} onClick={() => act(cam, "Stop", () => api.stopCamera(cam.id))}><Square className="h-3.5 w-3.5" /> Stop</button>
                  : <button type="button" className="btn btn-primary btn-sm" disabled={busy === cam.id || !cam.enabled} onClick={() => act(cam, "Start", () => api.startCamera(cam.id))}><Play className="h-3.5 w-3.5" /> Start</button>)}
                {operate && <button type="button" className="btn btn-outline btn-sm" disabled={busy === cam.id || cam.running} onClick={() => probe(cam)}>Test connection</button>}
                {draw && <button type="button" className="btn btn-outline btn-sm" onClick={() => setZonesFor(cam)}>Zones and lines</button>}
                {manage && <button type="button" className="btn btn-outline btn-sm" onClick={() => setForm(cam)}><Pencil className="h-3.5 w-3.5" /> Edit</button>}
                {manage && <button type="button" className="btn btn-outline btn-sm" onClick={() => act(cam, cam.enabled ? "Disable" : "Enable", () => api.updateCamera(cam.id, { enabled: !cam.enabled }))}>{cam.enabled ? "Disable" : "Enable"}</button>}
                {manage && <button type="button" className="btn btn-ghost btn-sm text-danger" aria-label={`Delete ${cam.name}`} onClick={() => setConfirmDelete(cam)}><Trash2 className="h-3.5 w-3.5" /></button>}
              </div>
            </Card>))}
        </div>)}
      <div className="mt-4"><LinksPanel cameras={cameras} key={cameras.length} /></div>
      {form && <CameraForm camera={form === "new" ? null : form} onClose={() => setForm(null)} onSaved={() => { setForm(null); refresh(); }} />}
      {zonesFor && <ZonesLinesModal camera={cameras.find((x) => x.id === zonesFor.id) || zonesFor} onClose={() => { setZonesFor(null); refresh(); }} />}
      <Modal open={Boolean(confirmDelete)} onClose={() => setConfirmDelete(null)} title="Delete camera">
        <p className="text-sm text-fg">Delete <b>{confirmDelete?.name}</b>? Its zones, lines, live sessions and the alerts it raised are removed with it.</p>
        <div className="mt-4 flex justify-end gap-2">
          <button type="button" className="btn btn-outline" onClick={() => setConfirmDelete(null)}>Cancel</button>
          <button type="button" className="btn btn-primary" onClick={async () => { const cam = confirmDelete; setConfirmDelete(null); await act(cam, "Delete", () => api.deleteCamera(cam.id)); }}>Delete camera</button>
        </div>
      </Modal>
    </div>
  );
}
