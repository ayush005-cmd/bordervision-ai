import { Link } from "react-router-dom";
import { Activity, ClipboardList, OctagonAlert, Siren, TriangleAlert, Boxes, Crosshair, Film, Gauge, Layers, LayoutDashboard, Route, ScanSearch } from "lucide-react";
import { useOverview } from "../hooks/useOverview";
import { useAlerts } from "../hooks/useAlerts";
import { useEffect, useState } from "react";
import { api } from "../services/api";
import { SeverityBadge, AlertStatusBadge } from "../components/alerts/AlertBadges";
import { typeLabel } from "../utils/alerts";
import { formatClock } from "../utils/format";
import { BarsChart, DonutChart, TrendChart, ValueLegend } from "../components/charts";
import { Card, CardHeader, EmptyState, ErrorState, KpiCard, PageHeader, StatusPill } from "../components/ui";
import { computeKpis, lineTotals, mergeCounts, perAnalysisSeries, toRows, zoneTotals } from "../utils/stats";
import { formatCompact, formatDateTime } from "../utils/format";

function RecentAlerts({ summary }) {
  const [items, setItems] = useState(null);
  const total = summary?.total;
  useEffect(() => {
    let off = false;
    api.listAlerts({ limit: 5, sort: "newest" }).then((b) => !off && setItems(Array.isArray(b?.items) ? b.items : [])).catch(() => !off && setItems([]));
    return () => { off = true; };
  }, [total, summary?.active]);
  return (
    <Card className="overflow-hidden" data-testid="recent-alerts">
      <CardHeader className="p-5 pb-3" icon={Siren} title="Recent alerts" subtitle="Alerts generated from analysis events (video timestamps, not live)" actions={<Link to="/alerts" className="btn btn-outline btn-sm">Alert Center</Link>} />
      {items && items.length === 0 ? (
        <p className="px-5 pb-5 text-sm text-muted" data-testid="recent-alerts-empty">No alerts yet. Alerts are generated when an analysis records zone entries, exits or line crossings.</p>
      ) : (
        <ul className="divide-y divide-[var(--line)]">
          {(items || []).map((a) => (
            <li key={a.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 px-5 py-2.5 text-sm">
              <SeverityBadge severity={a.severity} />
              <Link className="text-primary hover:underline" to={`/alerts?alert=${a.id}`}>{a.title}</Link>
              <span className="text-muted">{a.description}</span>
              <span className="tabular text-xs text-muted">video {formatClock(a.timestamp_s)} · {typeLabel(a.alert_type)}</span>
              <span className="ml-auto"><AlertStatusBadge status={a.status} /></span>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

export default function DashboardPage() {
  const { videos, analyses, loading, error, refresh } = useOverview();
  const { summary: alertSummary } = useAlerts();
  const av = (v) => (alertSummary ? v : "—");
  const k = computeKpis(analyses, videos);
  const byClass = toRows(mergeCounts(analyses, (a) => a.counts));
  const zones = zoneTotals(analyses);
  const lines = lineTotals(analyses);
  const series = perAnalysisSeries(analyses);
  const dirTotals = [
    { name: "A→B", value: lines.reduce((s, l) => s + l.a_to_b, 0), color: "var(--chart-1)" },
    { name: "B→A", value: lines.reduce((s, l) => s + l.b_to_a, 0), color: "var(--chart-2)" },
  ];
  const withFps = series.filter((s) => s.fps != null);
  const recent = analyses.slice(0, 6);
  const videoName = (id) => videos.find((v) => v.id === id)?.original_name || `Video ${id}`;

  return (
    <div>
      <PageHeader icon={LayoutDashboard} title="Dashboard" description="Summary of every analysis stored by the platform. All figures are computed from real analysis records." />
      {error && <ErrorState message={error} onRetry={refresh} className="mb-4" />}

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-3 xl:grid-cols-6" data-testid="kpi-grid">
        <KpiCard loading={loading} label="Videos Analysed" value={k.videosAnalysed} hint={`of ${k.videosUploaded} uploaded`} icon={Film} />
        <KpiCard loading={loading} label="Active Analyses" value={k.activeAnalyses} hint={k.activeAnalyses ? "running now" : "none running"} icon={Activity} tone="info" />
        <KpiCard loading={loading} label="Objects Detected" value={formatCompact(k.objectsDetected)} hint="per-frame detections, all analyses" icon={ScanSearch} tone="secondary" />
        <KpiCard loading={loading} label="Active Tracks" value={k.activeTracks} hint={`${formatCompact(k.uniqueTracks)} unique tracks overall`} icon={Route} tone="success" />
        <KpiCard loading={loading} label="Zone Events" value={formatCompact(k.zoneEvents)} hint="entries + exits" icon={Layers} tone="warning" />
        <KpiCard loading={loading} label="Line Crossings" value={formatCompact(k.lineCrossings)} hint="A→B + B→A" icon={Crosshair} tone="danger" />
      </div>

      {alertSummary !== null && (
        <>
          <div className="mt-3 grid grid-cols-2 gap-3 lg:grid-cols-4" data-testid="alert-kpi-grid">
            <KpiCard label="Active Alerts" value={av(alertSummary?.active)} hint="new + acknowledged" icon={Siren} tone="primary" />
            <KpiCard label="Warnings" value={av(alertSummary?.active_warning)} hint="active, warning severity" icon={TriangleAlert} tone="warning" />
            <KpiCard label="Critical Alerts" value={av(alertSummary?.active_critical)} hint="none are auto-assigned" icon={OctagonAlert} tone="danger" />
            <KpiCard label="Open Incidents" value={av(alertSummary?.open_incidents)} hint="open + acknowledged" icon={ClipboardList} tone="info" />
          </div>
          <div className="mt-4"><RecentAlerts summary={alertSummary} /></div>
        </>
      )}

      {!loading && !analyses.length ? (
        <EmptyState icon={Boxes} title="No analyses yet" className="mt-6" action={<Link to="/analysis" className="btn btn-primary">Go to Video Analysis</Link>}>
          Upload a video and run an analysis; detections, tracks, zone events and line crossings will appear here.
        </EmptyState>
      ) : (
        <>
          <div className="mt-4 grid gap-4 lg:grid-cols-3">
            <Card className="p-5 lg:col-span-1"><CardHeader title="Detections by class" subtitle="Sum of per-frame detections" />
              <div className="mt-3"><BarsChart data={byClass} series={[{ key: "value", label: "Detections" }]} horizontal height={Math.max(160, byClass.length * 38)} legend={false} /></div></Card>
            <Card className="p-5 lg:col-span-1"><CardHeader title="Line crossings by direction" subtitle="All lines, all analyses" />
              <div className="mt-3"><DonutChart data={dirTotals} /></div></Card>
            <Card className="p-5 lg:col-span-1"><CardHeader title="Zone entries & exits" subtitle="Per restricted zone" />
              <div className="mt-3"><BarsChart data={zones} series={[{ key: "entries", label: "Entries" }, { key: "exits", label: "Exits" }]} /></div>
              {zones.length > 0 && <ValueLegend items={zones.map((z) => ({ name: `${z.name} · peak occupancy`, value: z.peak, color: "var(--chart-4)" }))} />}</Card>
          </div>
          <div className="mt-4 grid gap-4 lg:grid-cols-2">
            <Card className="p-5"><CardHeader title="Events per analysis" subtitle="Oldest → newest (events carry video time, not wall-clock time)" />
              <div className="mt-3"><BarsChart data={series} xKey="label" stacked series={[{ key: "zone", label: "Zone events" }, { key: "line", label: "Line crossings", color: "var(--chart-2)" }]} /></div></Card>
            <Card className="p-5"><CardHeader icon={Gauge} title="Processing performance" subtitle="End-to-end frames per second of each analysis" />
              <div className="mt-3"><TrendChart data={withFps} xKey="label" series={[{ key: "fps", label: "FPS" }]} /></div></Card>
          </div>

          <Card className="mt-4 overflow-hidden">
            <CardHeader className="p-5 pb-3" title="Recent analyses" actions={<Link to="/analysis" className="btn btn-outline btn-sm">Video Analysis</Link>} />
            <div className="overflow-x-auto"><table className="data-table" data-testid="recent-analyses">
              <thead><tr><th>#</th><th>Video</th><th>Status</th><th className="text-right">FPS</th><th className="text-right">Detections</th><th className="text-right">Events</th><th>Started</th></tr></thead>
              <tbody>{recent.map((a) => (
                <tr key={a.id}><td className="tabular">{a.id}</td><td className="max-w-[16rem] truncate">{videoName(a.video_id)}</td><td><StatusPill status={a.status} /></td>
                  <td className="tabular text-right">{a.fps != null ? a.fps.toFixed(1) : "—"}</td><td className="tabular text-right">{formatCompact(a.total_detections)}</td>
                  <td className="tabular text-right">{(a.zone_event_count || 0) + (a.line_event_count || 0)}</td><td className="text-muted">{formatDateTime(a.created_at)}</td></tr>))}</tbody>
            </table></div>
          </Card>
        </>
      )}
    </div>
  );
}
