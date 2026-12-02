import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { ArrowLeft, CheckCheck, ClipboardList, RotateCcw, ShieldCheck } from "lucide-react";
import { api } from "../services/api";
import { useAlerts } from "../hooks/useAlerts";
import { useAuth } from "../hooks/useAuth";
import AlertDrawer from "../components/alerts/AlertDrawer";
import { AlertStatusBadge, IncidentStatusBadge, SeverityBadge } from "../components/alerts/AlertBadges";
import { Card, CardHeader, EmptyState, ErrorState, LoadingBlock, PageHeader, Segmented, useToast } from "../components/ui";
import { DIRECTION, typeLabel } from "../utils/alerts";
import { formatClock, formatDateTime } from "../utils/format";

const STATUS_FILTERS = [{ value: "", label: "All" }, { value: "open", label: "Open" }, { value: "acknowledged", label: "Acknowledged" }, { value: "resolved", label: "Resolved" }];

export function IncidentsList() {
  const { refresh: refreshAlerts } = useAlerts();
  const [status, setStatus] = useState("");
  const [data, setData] = useState({ items: [], total: 0 });
  const [state, setState] = useState({ loading: true, error: null });
  const load = useCallback(async () => {
    try {
      const body = await api.listIncidents({ status, limit: 100 });
      setData({ items: Array.isArray(body?.items) ? body.items : [], total: body?.total || 0 });
      setState({ loading: false, error: null });
    } catch (e) {
      setState({ loading: false, error: e.message });
    }
  }, [status]);
  useEffect(() => { setState((s) => ({ ...s, loading: true })); load(); refreshAlerts(); }, [load]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <div>
      <PageHeader icon={ClipboardList} title="Incidents" description="An incident groups alerts from one analysis so an operator can review, annotate and close them together. Create one by selecting alerts in the Alert Center." actions={<Link to="/alerts" className="btn btn-outline btn-sm">Alert Center</Link>} />
      {state.error && <ErrorState message={state.error} onRetry={load} className="mb-4" />}
      <Segmented label="Incident status" value={status} onChange={setStatus} options={STATUS_FILTERS} className="mb-4" />
      <Card className="overflow-hidden">
        {state.loading && !data.items.length ? <div className="p-4"><LoadingBlock label="Loading incidents…" /></div>
          : !data.items.length ? (
            <EmptyState icon={ClipboardList} title={status ? "No incidents with this status" : "No incidents yet"} action={<Link to="/alerts" className="btn btn-primary">Open Alert Center</Link>}>
              Select related alerts in the Alert Center and choose “Create incident”.
            </EmptyState>
          ) : (
            <div className="overflow-x-auto">
              <table className="data-table" data-testid="incident-list">
                <thead><tr><th>#</th><th>Severity</th><th>Title</th><th>Zone / line</th><th className="text-right">Alerts</th><th>Video time</th><th>Status</th><th>Created</th></tr></thead>
                <tbody>{data.items.map((i) => (
                  <tr key={i.id} data-testid="incident-row">
                    <td className="tabular">{i.id}</td><td><SeverityBadge severity={i.severity} /></td>
                    <td><Link className="text-primary hover:underline" to={`/incidents/${i.id}`}>{i.title}</Link></td>
                    <td className="text-muted">{[...i.zones, ...i.lines].map((s) => s.name).join(", ") || "—"}</td>
                    <td className="tabular text-right">{i.alert_count}</td>
                    <td className="tabular whitespace-nowrap">{formatClock(i.start_timestamp_s)}–{formatClock(i.latest_timestamp_s)}</td>
                    <td><IncidentStatusBadge status={i.status} /></td><td className="text-muted">{formatDateTime(i.created_at)}</td>
                  </tr>))}</tbody>
              </table>
            </div>
          )}
      </Card>
    </div>
  );
}

export function IncidentDetail() {
  const mayManage = useAuth().can("incident.manage");
  const { id } = useParams();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const { refresh: refreshAlerts } = useAlerts();
  const toast = useToast();
  const [state, setState] = useState({ incident: null, loading: true, error: null });
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try { setState({ incident: await api.getIncident(id), loading: false, error: null }); }
    catch (e) { setState({ incident: null, loading: false, error: e.message }); }
  }, [id]);
  useEffect(() => { setState({ incident: null, loading: true, error: null }); load(); }, [load]);

  async function act(action) {
    setBusy(true);
    try { setState({ incident: await api.incidentAction(id, action), loading: false, error: null }); refreshAlerts(); toast.success(`Incident ${action === "reopen" ? "reopened" : action === "resolve" ? "resolved" : "acknowledged"}.`); }
    catch (e) { toast.error(e.message); } finally { setBusy(false); }
  }
  async function addNote(e) {
    e.preventDefault();
    if (!note.trim()) return;
    setBusy(true);
    try { await api.addIncidentNote(id, note.trim()); setNote(""); await load(); toast.success("Note added."); }
    catch (err) { toast.error(err.message); } finally { setBusy(false); }
  }

  const i = state.incident;
  const openId = params.get("alert") ? Number(params.get("alert")) : null;
  return (
    <div>
      <button type="button" className="btn btn-ghost btn-sm mb-2" onClick={() => navigate("/incidents")}><ArrowLeft className="h-4 w-4" aria-hidden="true" />All incidents</button>
      {state.loading && <LoadingBlock label="Loading incident…" />}
      {state.error && <ErrorState message={state.error} onRetry={load} />}
      {i && (
        <div data-testid="incident-detail">
          <PageHeader icon={ClipboardList} title={`Incident #${i.id}: ${i.title}`}
            description={`${i.alert_count} alert${i.alert_count === 1 ? "" : "s"} from analysis #${i.analysis_id}. Video time ${formatClock(i.start_timestamp_s)}–${formatClock(i.latest_timestamp_s)}.`}
            actions={mayManage && <div className="flex flex-wrap gap-2">
              {i.status === "open" && <button type="button" className="btn btn-outline btn-sm" disabled={busy} onClick={() => act("acknowledge")}><CheckCheck className="h-4 w-4" aria-hidden="true" />Acknowledge</button>}
              {i.status !== "resolved" && <button type="button" className="btn btn-primary btn-sm" disabled={busy} onClick={() => act("resolve")}><ShieldCheck className="h-4 w-4" aria-hidden="true" />Resolve</button>}
              {i.status === "resolved" && <button type="button" className="btn btn-outline btn-sm" disabled={busy} onClick={() => act("reopen")}><RotateCcw className="h-4 w-4" aria-hidden="true" />Reopen</button>}
            </div>} />
          <div className="mb-4 flex flex-wrap items-center gap-2"><SeverityBadge severity={i.severity} /><IncidentStatusBadge status={i.status} />
            {[...i.zones.map((z) => `Zone: ${z.name}`), ...i.lines.map((l) => `Line: ${l.name}`)].map((t) => <span key={t} className="badge badge-neutral">{t}</span>)}
            <span className="text-xs text-muted">Resolving an incident also resolves its alerts.</span></div>

          <div className="grid gap-4 lg:grid-cols-3">
            <Card className="overflow-hidden lg:col-span-2">
              <CardHeader className="p-5 pb-3" title="Related alerts" subtitle={i.latest_alert ? `Latest: ${i.latest_alert.description}` : undefined} />
              <div className="overflow-x-auto"><table className="data-table" data-testid="incident-alerts">
                <thead><tr><th>Severity</th><th>Type</th><th>Description</th><th>Video time</th><th>Status</th></tr></thead>
                <tbody>{i.alerts.map((a) => (
                  <tr key={a.id}><td><SeverityBadge severity={a.severity} /></td><td className="text-muted">{typeLabel(a.alert_type)}</td>
                    <td><button type="button" className="text-left text-primary hover:underline" onClick={() => setParams({ alert: a.id })}>{a.description}</button>{a.direction ? <span className="text-muted"> · {DIRECTION[a.direction]}</span> : null}</td>
                    <td className="tabular whitespace-nowrap">{formatClock(a.timestamp_s)}</td><td><AlertStatusBadge status={a.status} /></td></tr>))}</tbody>
              </table></div>
            </Card>
            <Card className="p-5">
              <CardHeader title="Notes" subtitle="Operator notes, oldest first" />
              <ul className="mt-3 space-y-2" data-testid="incident-notes">
                {i.notes.length === 0 && <li className="text-xs text-muted">No notes yet.</li>}
                {i.notes.map((n) => <li key={n.id} className="rounded-md bg-sunken p-2 text-sm"><p className="whitespace-pre-wrap">{n.text}</p><p className="mt-1 text-xs text-muted">{formatDateTime(n.created_at)}</p></li>)}
              </ul>
              {mayManage && <form onSubmit={addNote} className="mt-3 space-y-2">
                <label className="flex flex-col gap-1 text-xs text-muted">Add a note
                  <textarea value={note} maxLength={2000} rows={3} onChange={(e) => setNote(e.target.value)} className="input" />
                </label>
                <button type="submit" className="btn btn-primary btn-sm" disabled={busy || !note.trim()}>Add note</button>
              </form>}
            </Card>
          </div>
          <p className="mt-3 text-xs text-muted">Created {formatDateTime(i.created_at)}{i.resolved_at ? ` · resolved ${formatDateTime(i.resolved_at)}` : ""}</p>
        </div>
      )}
      {openId && <AlertDrawer alertId={openId} onChanged={() => { load(); refreshAlerts(); }} onClose={() => setParams({})} />}
    </div>
  );
}
