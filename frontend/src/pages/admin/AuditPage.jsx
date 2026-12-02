import { useCallback, useEffect, useState } from "react";
import { ScrollText } from "lucide-react";
import { Badge, Card, EmptyState, ErrorState, LoadingBlock, PageHeader } from "../../components/ui";
import { api } from "../../services/api";

const OUTCOME_TONE = { success: "success", denied: "warning", failure: "danger" };
const PAGE = 25;

// Admin-only, read-only view of the append-only audit trail.
export default function AuditPage() {
  const [filters, setFilters] = useState({ action: "", actor: "", outcome: "" });
  const [offset, setOffset] = useState(0);
  const [data, setData] = useState(null);
  const [actions, setActions] = useState([]);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try { setData(await api.auditLog({ ...filters, limit: PAGE, offset })); setError(""); } catch (e) { setError(e.message); }
  }, [filters, offset]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { api.auditActions().then((r) => setActions(r.actions)).catch(() => {}); }, []);

  const set = (k) => (e) => { setOffset(0); setFilters((f) => ({ ...f, [k]: e.target.value })); };

  return (
    <>
      <PageHeader title="Audit log" description="Who did what, and whether it was allowed. Entries cannot be edited or deleted. Passwords, tokens and camera credentials are never recorded." icon={ScrollText} />
      <Card className="mb-4 flex flex-wrap items-end gap-3 p-4">
        <label className="text-sm"><span className="mb-1 block text-xs text-muted">Action</span>
          <select aria-label="Action" value={filters.action} onChange={set("action")}><option value="">All actions</option>{actions.map((a) => <option key={a} value={a}>{a}</option>)}</select></label>
        <label className="text-sm"><span className="mb-1 block text-xs text-muted">Outcome</span>
          <select aria-label="Outcome" value={filters.outcome} onChange={set("outcome")}><option value="">Any</option><option value="success">Success</option><option value="denied">Denied</option><option value="failure">Failure</option></select></label>
        <label className="text-sm"><span className="mb-1 block text-xs text-muted">User</span>
          <input type="text" aria-label="User" value={filters.actor} onChange={set("actor")} placeholder="username" maxLength={64} /></label>
      </Card>
      <Card className="overflow-x-auto p-0">
        {error ? <ErrorState message={error} onRetry={load} /> : !data ? <LoadingBlock label="Loading audit log…" /> : data.items.length === 0 ? (
          <EmptyState title="No matching entries" />
        ) : (
          <table className="data-table w-full" aria-label="Audit log">
            <thead><tr><th>Time</th><th>User</th><th>Action</th><th>Target</th><th>Outcome</th><th>Detail</th></tr></thead>
            <tbody>
              {data.items.map((a) => (
                <tr key={a.id}>
                  <td className="whitespace-nowrap text-xs text-muted">{new Date(a.ts).toLocaleString()}</td>
                  <td>{a.actor || <span className="text-muted">—</span>}{a.role && <span className="ml-1 text-xs text-muted">({a.role})</span>}</td>
                  <td className="font-mono text-xs">{a.action}</td>
                  <td className="text-xs">{a.target_type ? `${a.target_type} #${a.target_id}` : "—"}</td>
                  <td><Badge tone={OUTCOME_TONE[a.outcome] || "neutral"}>{a.outcome}</Badge></td>
                  <td className="max-w-xs truncate text-xs text-muted" title={JSON.stringify(a.detail)}>{Object.keys(a.detail || {}).length ? JSON.stringify(a.detail) : ""}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </Card>
      {data && data.total > PAGE && (
        <div className="mt-3 flex items-center justify-between text-sm text-muted">
          <span>{offset + 1}–{Math.min(offset + PAGE, data.total)} of {data.total}</span>
          <span className="flex gap-2">
            <button type="button" className="btn btn-secondary btn-sm" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>Previous</button>
            <button type="button" className="btn btn-secondary btn-sm" disabled={offset + PAGE >= data.total} onClick={() => setOffset(offset + PAGE)}>Next</button>
          </span>
        </div>
      )}
    </>
  );
}
