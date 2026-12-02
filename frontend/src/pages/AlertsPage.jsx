import { useCallback, useEffect, useMemo, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { CheckCheck, Filter, FolderPlus, Siren, ShieldCheck, TriangleAlert, Inbox, OctagonAlert } from "lucide-react";
import { api } from "../services/api";
import { useAlerts } from "../hooks/useAlerts";
import { useAuth } from "../hooks/useAuth";
import { useOverview } from "../hooks/useOverview";
import AlertDrawer from "../components/alerts/AlertDrawer";
import { AlertStatusBadge, SeverityBadge } from "../components/alerts/AlertBadges";
import { Card, EmptyState, ErrorState, KpiCard, Modal, PageHeader, Skeleton, useToast } from "../components/ui";
import { ALERT_STATUS, DIRECTION, SEVERITY, typeLabel } from "../utils/alerts";
import { formatClock, formatDateTime } from "../utils/format";

const PAGE = 25;
const TIME = { "": "Any time", "1": "Last hour", "24": "Last 24 hours", "168": "Last 7 days" };
const FILTERS0 = { severity: "", status: "", alert_type: "", zone_id: "", line_id: "", class_name: "", analysis_id: "", since: "" };

function Select({ label, value, onChange, children }) {
  return (
    <label className="flex flex-col gap-1 text-xs text-muted">
      {label}
      <select value={value} onChange={(e) => onChange(e.target.value)} aria-label={label}>{children}</select>
    </label>
  );
}

export default function AlertsPage() {
  const mayManage = useAuth().can("incident.manage");
  const [params, setParams] = useSearchParams();
  const { summary, refresh: refreshSummary } = useAlerts();
  const { analyses } = useOverview();
  const toast = useToast();
  const [filters, setFilters] = useState({ ...FILTERS0, status: params.get("status") || "", severity: params.get("severity") || "" });
  const [sort, setSort] = useState("newest");
  const [offset, setOffset] = useState(0);
  const [data, setData] = useState({ items: [], total: 0 });
  const [state, setState] = useState({ loading: true, error: null });
  const [showFilters, setShowFilters] = useState(false);
  const [selected, setSelected] = useState(() => new Set());
  const [incidentOpen, setIncidentOpen] = useState(false);
  const openId = params.get("alert") ? Number(params.get("alert")) : null;

  const query = useMemo(() => {
    const q = { sort, limit: PAGE, offset };
    ["severity", "status", "alert_type", "class_name", "analysis_id"].forEach((k) => { if (filters[k]) q[k] = filters[k]; });
    if (filters.zone_id) q.zone_id = filters.zone_id;
    if (filters.line_id) q.line_id = filters.line_id;
    if (filters.since) q.created_from = new Date(Date.now() - Number(filters.since) * 3600_000).toISOString();
    return q;
  }, [filters, sort, offset]);

  const load = useCallback(async () => {
    try {
      const body = await api.listAlerts(query);
      setData({ items: Array.isArray(body?.items) ? body.items : [], total: body?.total || 0 });
      setState({ loading: false, error: null });
    } catch (e) {
      setState({ loading: false, error: e.message });
    }
  }, [query]);
  useEffect(() => { setState((s) => ({ ...s, loading: true })); load(); }, [load]);
  useEffect(() => { const id = setInterval(load, 15000); return () => clearInterval(id); }, [load]);

  const setFilter = (k, v) => { setFilters((f) => ({ ...f, [k]: v })); setOffset(0); setSelected(new Set()); };
  const active = Object.entries(filters).filter(([, v]) => v).length;
  const changed = () => { load(); refreshSummary(); };

  // zone/line/analysis choices come from the analyses' own snapshots (real data)
  const sources = useMemo(() => {
    const zones = new Map(); const lines = new Map();
    analyses.forEach((a) => { (a.zones_used || []).forEach((z) => zones.set(z.id, z.name)); (a.lines_used || []).forEach((l) => lines.set(l.id, l.name)); });
    return { zones: [...zones], lines: [...lines] };
  }, [analyses]);
  const classes = useMemo(() => [...new Set([...analyses.flatMap((a) => Object.keys(a.counts || {})), ...data.items.map((i) => i.class_name)])].sort(), [analyses, data.items]);

  const toggle = (id) => setSelected((s) => { const n = new Set(s); n.has(id) ? n.delete(id) : n.add(id); return n; });
  const selectedItems = data.items.filter((a) => selected.has(a.id));
  const sameAnalysis = new Set(selectedItems.map((a) => a.analysis_id)).size <= 1;

  const k = summary;
  const val = (v) => (k ? v : "—");
  return (
    <div>
      <PageHeader icon={Siren} title="Alert Center" description="Alerts generated from analysis events by fixed rules. An analysis event is what the video showed; an alert is an event that matched a rule; an incident groups alerts you want to track together." />
      {state.error && <ErrorState message={state.error} onRetry={load} className="mb-4" />}

      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-5" data-testid="alert-summary">
        <KpiCard label="New" value={val(k?.new)} hint="not yet reviewed" icon={Inbox} tone="primary" loading={!k} />
        <KpiCard label="Acknowledged" value={val(k?.acknowledged)} hint="being handled" icon={CheckCheck} tone="info" loading={!k} />
        <KpiCard label="Resolved" value={val(k?.resolved)} hint="closed" icon={ShieldCheck} tone="success" loading={!k} />
        <KpiCard label="Warning" value={val(k?.warning)} hint="all statuses" icon={TriangleAlert} tone="warning" loading={!k} />
        <KpiCard label="Critical" value={val(k?.critical)} hint="none are auto-assigned" icon={OctagonAlert} tone="danger" loading={!k} />
      </div>

      <Card className="mt-4 p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <button type="button" className="btn btn-outline btn-sm lg:hidden" aria-expanded={showFilters} onClick={() => setShowFilters((v) => !v)}>
            <Filter className="h-4 w-4" aria-hidden="true" />Filters{active ? ` (${active})` : ""}
          </button>
          <p className="text-xs text-muted" data-testid="alert-count">{data.total} alert{data.total === 1 ? "" : "s"}{active ? " match the filters" : ""}</p>
          <div className="ml-auto flex items-center gap-2">
            <Select label="Sort" value={sort} onChange={(v) => { setSort(v); setOffset(0); }}>
              <option value="newest">Newest</option><option value="oldest">Oldest</option><option value="severity">Severity</option><option value="video_time">Video time</option>
            </Select>
            {mayManage && <button type="button" className="btn btn-primary btn-sm self-end" disabled={!selected.size || !sameAnalysis} onClick={() => setIncidentOpen(true)}
              title={!sameAnalysis ? "Alerts of one incident must come from the same analysis" : undefined}>
              <FolderPlus className="h-4 w-4" aria-hidden="true" />Create incident{selected.size ? ` (${selected.size})` : ""}
            </button>}
          </div>
        </div>
        <div className={`${showFilters ? "grid" : "hidden"} mt-3 grid-cols-2 gap-3 sm:grid-cols-3 lg:grid lg:grid-cols-4 xl:grid-cols-8`} data-testid="alert-filters">
          <Select label="Severity" value={filters.severity} onChange={(v) => setFilter("severity", v)}><option value="">All</option>{Object.entries(SEVERITY).map(([v, m]) => <option key={v} value={v}>{m.label}</option>)}</Select>
          <Select label="Status" value={filters.status} onChange={(v) => setFilter("status", v)}><option value="">All</option>{Object.entries(ALERT_STATUS).map(([v, m]) => <option key={v} value={v}>{m.label}</option>)}</Select>
          <Select label="Type" value={filters.alert_type} onChange={(v) => setFilter("alert_type", v)}><option value="">All</option>{(summary?.alert_types || []).map((t) => <option key={t} value={t}>{typeLabel(t)}</option>)}</Select>
          <Select label="Zone" value={filters.zone_id} onChange={(v) => setFilter("zone_id", v)}><option value="">All</option>{sources.zones.map(([id, n]) => <option key={id} value={id}>{n}</option>)}</Select>
          <Select label="Line" value={filters.line_id} onChange={(v) => setFilter("line_id", v)}><option value="">All</option>{sources.lines.map(([id, n]) => <option key={id} value={id}>{n}</option>)}</Select>
          <Select label="Class" value={filters.class_name} onChange={(v) => setFilter("class_name", v)}><option value="">All</option>{classes.map((c) => <option key={c} value={c}>{c}</option>)}</Select>
          <Select label="Analysis" value={filters.analysis_id} onChange={(v) => setFilter("analysis_id", v)}><option value="">All</option>{analyses.map((a) => <option key={a.id} value={a.id}>#{a.id}</option>)}</Select>
          <Select label="Generated" value={filters.since} onChange={(v) => setFilter("since", v)}>{Object.entries(TIME).map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select>
          {active > 0 && <button type="button" className="btn btn-ghost btn-sm self-end" onClick={() => { setFilters(FILTERS0); setOffset(0); }}>Clear filters</button>}
        </div>
      </Card>

      <Card className="mt-4 overflow-hidden">
        {state.loading && !data.items.length ? (
          <div className="space-y-2 p-4">{[0, 1, 2, 3].map((i) => <Skeleton key={i} className="h-9 w-full" />)}</div>
        ) : !data.items.length ? (
          <EmptyState icon={Siren} title={active ? "No alerts match these filters" : "No alerts yet"}>
            {active ? "Clear a filter to see more." : "Alerts appear when a finished analysis records zone or line events. Draw a zone or line on a video, then run an analysis."}
          </EmptyState>
        ) : (
          <div className="overflow-x-auto">
            <table className="data-table" data-testid="alert-list">
              <thead><tr><th className="w-8"><span className="sr-only">Select</span></th><th>Severity</th><th>Type</th><th>Title</th><th>Zone / line</th><th>Class</th><th>Track</th><th>Video timestamp</th><th>Status</th></tr></thead>
              <tbody>
                {data.items.map((a) => (
                  <tr key={a.id} data-testid="alert-row" data-severity={a.severity} data-status={a.status}>
                    <td><input type="checkbox" aria-label={`Select alert ${a.id}`} checked={selected.has(a.id)} onChange={() => toggle(a.id)} /></td>
                    <td><SeverityBadge severity={a.severity} /></td>
                    <td className="text-muted">{typeLabel(a.alert_type)}</td>
                    <td><button type="button" className="text-left text-primary underline-offset-2 hover:underline" onClick={() => setParams((p) => { const n = new URLSearchParams(p); n.set("alert", a.id); return n; })}>{a.title}</button>
                      <span className="block max-w-[18rem] truncate text-xs text-muted">{a.description}</span></td>
                    <td>{a.source_name || "—"}{a.direction ? <span className="text-muted"> · {DIRECTION[a.direction]}</span> : null}</td>
                    <td className="capitalize">{a.class_name}</td>
                    <td className="tabular">#{a.track_id}</td>
                    <td className="tabular whitespace-nowrap">{formatClock(a.timestamp_s)}<span className="block text-xs text-muted">{formatDateTime(a.created_at)}</span></td>
                    <td><AlertStatusBadge status={a.status} />{a.incident_id ? <span className="block text-xs text-muted">incident #{a.incident_id}</span> : null}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
        {data.total > PAGE && (
          <div className="flex items-center justify-between border-t border-line px-4 py-2 text-xs text-muted">
            <span>{offset + 1}–{Math.min(offset + PAGE, data.total)} of {data.total}</span>
            <span className="flex gap-2">
              <button type="button" className="btn btn-outline btn-sm" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>Previous</button>
              <button type="button" className="btn btn-outline btn-sm" disabled={offset + PAGE >= data.total} onClick={() => setOffset(offset + PAGE)}>Next</button>
            </span>
          </div>
        )}
      </Card>

      {openId && <AlertDrawer alertId={openId} onChanged={changed} onClose={() => setParams((p) => { const n = new URLSearchParams(p); n.delete("alert"); return n; })} />}
      <CreateIncidentModal open={incidentOpen} ids={selectedItems.map((a) => a.id)} onClose={() => setIncidentOpen(false)} toast={toast}
        onCreated={() => { setIncidentOpen(false); setSelected(new Set()); changed(); }} />
    </div>
  );
}

function CreateIncidentModal({ open, ids, onClose, onCreated, toast }) {
  const [title, setTitle] = useState("");
  const [busy, setBusy] = useState(false);
  async function submit(e) {
    e.preventDefault();
    setBusy(true);
    try {
      const inc = await api.createIncident({ alert_ids: ids, title: title.trim() || undefined });
      toast.success(`Incident #${inc.id} created.`);
      setTitle("");
      onCreated(inc);
    } catch (err) {
      toast.error(err.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <Modal open={open} onClose={onClose} title="Create incident">
      <form onSubmit={submit} className="space-y-3">
        <p className="text-sm text-muted">Group the {ids.length} selected alert{ids.length === 1 ? "" : "s"} into one incident so they can be reviewed and closed together.</p>
        <label className="flex flex-col gap-1 text-xs text-muted">Title (optional)
          <input type="text" value={title} maxLength={160} onChange={(e) => setTitle(e.target.value)} placeholder="e.g. Activity at the north gate" />
        </label>
        <div className="flex justify-end gap-2"><button type="button" className="btn btn-ghost btn-sm" onClick={onClose}>Cancel</button><button type="submit" className="btn btn-primary btn-sm" disabled={busy}>Create incident</button></div>
      </form>
    </Modal>
  );
}
