import { useEffect, useState } from "react";
import { Download, FileText } from "lucide-react";
import { api } from "../../services/api";
import { Card, CardHeader, ErrorState, Notice, Spinner } from "../ui";
import { SeverityBadge } from "../alerts/AlertBadges";
import { formatDateTime } from "../../utils/format";
import { num, secs } from "./format";

/** Generates the structured report for one analysis (preview) and offers the real PDF/JSON/CSV downloads. */
export default function ReportPanel({ analyses, videoName, selected, exportParams }) {
  const done = analyses.filter((a) => a.status === "completed" || a.status === "stopped");
  const [id, setId] = useState(selected || "");
  const [state, setState] = useState({ status: "idle" });
  useEffect(() => { if (selected) setId(selected); }, [selected]);
  useEffect(() => { setState({ status: "idle" }); }, [id]);
  async function generate() {
    setState({ status: "loading" });
    try { setState({ status: "ready", report: await api.report(id) }); } catch (e) { setState({ status: "error", message: e.message }); }
  }
  const r = state.report;
  const link = (label, href, icon = Download) => { const I = icon; return <a className="btn btn-outline btn-sm" href={href} download><I className="h-4 w-4" aria-hidden="true" />{label}</a>; };
  return (
    <Card className="p-5" data-testid="report-panel">
      <CardHeader icon={FileText} title="Reports & export" subtitle="built from the same numbers as the analytics above" />
      {done.length === 0 ? <p className="mt-3 text-sm text-muted">Reports are available once an analysis has finished.</p> : (
        <>
          <div className="mt-3 flex flex-wrap items-end gap-3">
            <label className="flex flex-col gap-1 text-xs text-muted">Analysis<select aria-label="Report analysis" value={id} onChange={(e) => setId(e.target.value)} className="px-2 py-1.5 text-sm"><option value="">Choose…</option>{done.map((x) => <option key={x.id} value={x.id}>#{x.id} · {videoName(x.video_id)}</option>)}</select></label>
            <button type="button" className="btn btn-primary btn-sm" disabled={!id || state.status === "loading"} onClick={generate}>{state.status === "loading" ? <><Spinner className="h-4 w-4" /> Generating…</> : "Generate report"}</button>
            {id && <div className="flex flex-wrap gap-2" data-testid="report-downloads">{link("PDF report", api.reportUrl(id, "pdf"), FileText)}{link("Report JSON", api.reportUrl(id, "json", { download: true }))}{link("Report CSV", api.reportUrl(id, "csv"))}</div>}
          </div>
          <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-line pt-3 text-xs text-muted" data-testid="export-downloads">
            <span>Export the analytics currently shown (with the filters above):</span>{link("Analytics CSV", api.analyticsExportUrl("csv", exportParams))}{link("Analytics JSON", api.analyticsExportUrl("json", exportParams))}
          </div>
          {state.status === "error" && <ErrorState className="mt-3" message={state.message} />}
          {r && (
            <div className="mt-4 space-y-4" data-testid="report-preview">
              <div><h3 className="text-base font-semibold text-fg">{r.report.title}</h3>
                <p className="text-xs text-muted">{r.header.source_video} · {r.header.resolution} · {secs(r.header.video_duration_s)} · analysed {formatDateTime(r.header.analysis_created_at)} · generated {formatDateTime(r.report.generated_at)}</p></div>
              <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4 xl:grid-cols-7" data-testid="report-summary">
                {[["Detections", r.summary.detections], ["Unique tracks", r.summary.unique_tracks], ["Zone events", r.summary.zone_events], ["Line crossings", r.summary.line_crossings], ["Alerts", r.summary.alerts], ["Incidents", r.summary.incidents], ["Processing FPS", num(r.summary.processing_fps, 1)]].map(([k, v]) => (
                  <div key={k} className="rounded-md bg-sunken p-2"><dt className="text-xs text-muted">{k}</dt><dd className="tabular text-lg font-semibold text-fg">{typeof v === "number" ? num(v) : v}</dd></div>))}
              </dl>
              <div><h4 className="text-xs font-semibold uppercase tracking-wide text-muted">Key findings</h4>
                {r.key_findings.length ? <ul className="mt-1 list-disc space-y-1 pl-5 text-sm" data-testid="report-findings">{r.key_findings.map((f) => <li key={f.id}>{f.text}</li>)}</ul> : <p className="text-sm text-muted">No findings are supported by the data.</p>}</div>
              {r.evidence.length > 0 && <div><h4 className="text-xs font-semibold uppercase tracking-wide text-muted">Evidence snapshots (real frames)</h4>
                <div className="mt-2 grid gap-3 sm:grid-cols-3" data-testid="report-evidence">{r.evidence.map((e) => <figure key={e.alert_id}><img src={api.alertSnapshotUrl(e.alert_id)} alt={`Evidence for alert ${e.alert_id}: ${e.description}`} className="w-full rounded-md border border-line bg-sunken" />
                  <figcaption className="mt-1 flex flex-wrap items-center gap-1 text-xs text-muted"><SeverityBadge severity={e.severity} />{e.description} · video {secs(e.timestamp_s)}</figcaption></figure>)}</div></div>}
              <div><h4 className="text-xs font-semibold uppercase tracking-wide text-muted">Limitations</h4>
                <ul className="mt-1 list-disc space-y-1 pl-5 text-xs text-muted" data-testid="report-limitations">{r.limitations.map((l) => <li key={l}>{l}</li>)}</ul></div>
            </div>)}
          <Notice tone="info" className="mt-4">The PDF contains the full report: summary, detection, tracking, zone, line, alert and incident analysis, performance, evidence frames and limitations.</Notice>
        </>)}
    </Card>
  );
}
