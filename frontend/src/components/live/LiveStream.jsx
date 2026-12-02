import { useCallback, useEffect, useMemo, useState } from "react";
import { Filter, Link2 } from "lucide-react";
import { api } from "../../services/api";
import { ALERT_STATUS, SEVERITY, typeLabel, ALERT_TYPE_LABEL } from "../../utils/alerts";
import { formatClock, formatDateTime, timeAgo } from "../../utils/format";
import { Card, CardHeader, EmptyState, ErrorState, Modal } from "../ui";
import { AlertStatusBadge, SeverityBadge } from "../alerts/AlertBadges";
import AlertDrawer from "../alerts/AlertDrawer";
import RelatedActivity from "./RelatedActivity";

const TIME = { "": "Any time", "0.25": "Last 15 minutes", "1": "Last hour", "24": "Last 24 hours" };
const F0 = { camera_id: "", alert_type: "", severity: "", status: "", since: "" };

function Select({ label, value, onChange, children }) {
  return <label className="flex flex-col gap-1 text-xs text-muted">{label}<select value={value} onChange={(e) => onChange(e.target.value)} aria-label={label}>{children}</select></label>;
}

/** One chronological stream of everything the live cameras raised, filterable by camera, type, severity, status and time. */
export default function LiveStream({ cameras, cameraId, pollMs = 3000 }) {
  const [filters, setFilters] = useState(F0);
  const [data, setData] = useState({ items: [], total: 0 });
  const [state, setState] = useState({ loading: true, error: null });
  const [openId, setOpenId] = useState(null);
  const [relatedId, setRelatedId] = useState(null);
  const effective = useMemo(() => ({ ...filters, camera_id: cameraId || filters.camera_id }), [filters, cameraId]);

  const load = useCallback(async () => {
    const q = { scope: "live", limit: 50, sort: "newest" };
    ["camera_id", "alert_type", "severity", "status"].forEach((k) => { if (effective[k]) q[k] = effective[k]; });
    if (effective.since) q.created_from = new Date(Date.now() - Number(effective.since) * 3600_000).toISOString();
    try { const r = await api.listAlerts(q); if (!Array.isArray(r?.items)) throw new Error("Unexpected response from the alert API."); setData(r); setState({ loading: false, error: null }); } catch (e) { setState({ loading: false, error: e.message }); }
  }, [effective]);
  useEffect(() => { load(); const t = setInterval(load, pollMs); return () => clearInterval(t); }, [load, pollMs]);
  const set = (k) => (v) => setFilters((f) => ({ ...f, [k]: v }));
  const active = Object.values(effective).filter(Boolean).length;

  return (
    <Card className="p-5" data-testid="live-stream">
      <CardHeader icon={Filter} title="Unified event and alert stream" subtitle={`${data.total} alert${data.total === 1 ? "" : "s"} from live cameras${active ? " match the filters" : ""}`}
        actions={active ? <button type="button" className="btn btn-ghost btn-sm" onClick={() => setFilters(F0)}>Clear filters</button> : null} />
      <div className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5" data-testid="stream-filters">
        <Select label="Camera" value={effective.camera_id} onChange={set("camera_id")}><option value="">All cameras</option>{cameras.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</Select>
        <Select label="Event type" value={filters.alert_type} onChange={set("alert_type")}><option value="">All</option>{Object.entries(ALERT_TYPE_LABEL).map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select>
        <Select label="Severity" value={filters.severity} onChange={set("severity")}><option value="">All</option>{Object.entries(SEVERITY).map(([v, m]) => <option key={v} value={v}>{m.label}</option>)}</Select>
        <Select label="Status" value={filters.status} onChange={set("status")}><option value="">All</option>{Object.entries(ALERT_STATUS).map(([v, m]) => <option key={v} value={v}>{m.label}</option>)}</Select>
        <Select label="Time" value={filters.since} onChange={set("since")}>{Object.entries(TIME).map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select>
      </div>
      {state.error && <ErrorState message={state.error} onRetry={load} className="mt-3" />}
      {!state.error && !data.items.length && !state.loading ? (
        <EmptyState icon={Filter} title="No live alerts" className="mt-3">{active ? "Nothing matches these filters." : "Alerts appear here when a running camera produces a zone or line event that satisfies an alert rule."}</EmptyState>
      ) : (
        <div className="mt-3 overflow-x-auto">
          <table className="data-table w-full text-sm" data-testid="stream-table">
            <thead><tr><th>Time</th><th>Camera</th><th>Event</th><th>Class</th><th>Track</th><th>Severity</th><th>Status</th><th><span className="sr-only">Related</span></th></tr></thead>
            <tbody>
              {data.items.map((a) => (
                <tr key={a.id} data-testid="stream-row" className="cursor-pointer" onClick={() => setOpenId(a.id)}>
                  <td className="tabular whitespace-nowrap" title={formatDateTime(a.created_at)}>{timeAgo(a.created_at)}<span className="block text-xs text-muted">session {formatClock(a.timestamp_s)}</span></td>
                  <td>{a.camera_name || "—"}<span className="block max-w-[14rem] truncate text-xs text-muted">{a.camera_location}</span></td>
                  <td><button type="button" className="text-left font-medium text-fg hover:underline" onClick={(e) => { e.stopPropagation(); setOpenId(a.id); }}>{typeLabel(a.alert_type)}</button><span className="block text-xs text-muted">{a.source_name}</span></td>
                  <td className="capitalize">{a.class_name}</td>
                  <td className="tabular">#{a.track_id}</td>
                  <td><SeverityBadge severity={a.severity} /></td>
                  <td><AlertStatusBadge status={a.status} /></td>
                  <td><button type="button" className="btn btn-ghost btn-sm" aria-label={`Related activity for alert ${a.id}`} onClick={(e) => { e.stopPropagation(); setRelatedId(a.id); }}><Link2 className="h-3.5 w-3.5" /></button></td>
                </tr>))}
            </tbody>
          </table>
        </div>)}
      {openId && <AlertDrawer alertId={openId} onChanged={load} onClose={() => setOpenId(null)} />}
      <Modal open={Boolean(relatedId)} onClose={() => setRelatedId(null)} title="Related Activity" wide>{relatedId && <RelatedActivity alertId={relatedId} />}</Modal>
    </Card>
  );
}
