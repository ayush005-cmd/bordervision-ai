import { useState } from "react";
import { ArrowRightLeft } from "lucide-react";
import { api } from "../../services/api";
import { Card, CardHeader, ErrorState, Notice, Spinner } from "../ui";
import { num, signed } from "./format";

function Cell({ r, v }) {
  return <td className="tabular text-right">{v == null ? "—" : num(v, r.unit === "s" || r.unit === "/min" || r.key === "fps" ? 1 : 0)}{v != null && r.unit ? ` ${r.unit}` : ""}</td>;
}

function Rows({ rows, testid }) {
  return (
    <div className="overflow-x-auto"><table className="data-table" data-testid={testid}>
      <thead><tr><th>Metric</th><th className="text-right">Analysis A</th><th className="text-right">Analysis B</th><th className="text-right">Difference (B − A)</th><th className="text-right">Change</th></tr></thead>
      <tbody>{rows.map((r) => (
        <tr key={r.key} data-key={r.key} data-comparable={r.comparable}>
          <td>{r.label}</td><Cell r={r} v={r.a} /><Cell r={r} v={r.b} />
          <td className="tabular text-right">{r.comparable ? signed(r.difference, 1) : <span className="text-muted" title="Not comparable, see notes">n/a</span>}</td>
          <td className="tabular text-right">{r.comparable ? (r.percent != null ? `${signed(r.percent, 1)}%` : <span className="text-muted" title={r.percent_note || ""}>—</span>) : <span className="text-muted">n/a</span>}</td>
        </tr>))}</tbody>
    </table></div>
  );
}

/** Compare two completed analyses. Differences come from the server; incomparable metrics are shown as n/a with the reason. */
export default function ComparePanel({ analyses, videoName }) {
  const done = analyses.filter((a) => a.status === "completed");
  const [a, setA] = useState("");
  const [b, setB] = useState("");
  const [state, setState] = useState({ status: "idle" });
  async function run() {
    setState({ status: "loading" });
    try { setState({ status: "ready", data: await api.compareAnalyses(a, b) }); } catch (e) { setState({ status: "error", message: e.message }); }
  }
  const label = (x) => `#${x.id} · ${videoName(x.video_id)}`;
  const d = state.data;
  return (
    <Card className="p-5" data-testid="compare-panel">
      <CardHeader icon={ArrowRightLeft} title="Compare two analyses" subtitle="completed analyses only" />
      {done.length < 2 ? <p className="mt-3 text-sm text-muted">At least two completed analyses are needed to compare.</p> : (
        <>
          <div className="mt-3 flex flex-wrap items-end gap-3">
            <label className="flex flex-col gap-1 text-xs text-muted">Analysis A<select aria-label="Analysis A" value={a} onChange={(e) => setA(e.target.value)} className="px-2 py-1.5 text-sm"><option value="">Choose…</option>{done.map((x) => <option key={x.id} value={x.id}>{label(x)}</option>)}</select></label>
            <label className="flex flex-col gap-1 text-xs text-muted">Analysis B<select aria-label="Analysis B" value={b} onChange={(e) => setB(e.target.value)} className="px-2 py-1.5 text-sm"><option value="">Choose…</option>{done.map((x) => <option key={x.id} value={x.id}>{label(x)}</option>)}</select></label>
            <button type="button" className="btn btn-primary btn-sm" disabled={!a || !b || a === b || state.status === "loading"} onClick={run}>{state.status === "loading" ? <Spinner className="h-4 w-4" /> : "Compare"}</button>
            {a && a === b && <span className="text-xs text-danger" role="status">Choose two different analyses.</span>}
          </div>
          {state.status === "error" && <ErrorState className="mt-3" message={state.message} />}
          {d && (
            <div className="mt-4 space-y-3" data-testid="compare-result">
              {d.notes.map((n) => <Notice key={n} tone="warning">{n}</Notice>)}
              <Rows rows={d.rows} testid="compare-table" />
              {d.normalised_rows.length > 0 && <><h4 className="text-xs font-semibold uppercase tracking-wide text-muted">Normalised for video length</h4><Rows rows={d.normalised_rows} testid="compare-normalised" /></>}
              <p className="text-xs text-muted">{d.basis}. “n/a” marks metrics that are not comparable (see notes); “—” means the percentage is undefined.</p>
            </div>)}
        </>)}
    </Card>
  );
}
