import { useMemo, useState } from "react";
import { useAnalytics } from "../hooks/useAnalytics";
import AnalyticsConsole, { EMPTY_FILTERS, FilterBar, periodParams } from "../components/analytics/AnalyticsConsole";
import ComparePanel from "../components/analytics/ComparePanel";
import ReportPanel from "../components/analytics/ReportPanel";
import Can from "../components/auth/Can";
import { BarChart3, Gauge, Loader2 } from "lucide-react";
import { api } from "../services/api";
import { useOverview } from "../hooks/useOverview";
import { useEvents } from "../hooks/useEvents";
import { BarsChart, DonutChart, TrendChart, ValueLegend } from "../components/charts";
import { Card, CardHeader, EmptyState, ErrorState, LoadingBlock, Notice, PageHeader } from "../components/ui";
import { eventHistogram, framesFromNdjson, lineTotals, mergeCounts, perAnalysisSeries, toRows, zoneTotals } from "../utils/stats";

function Frames({ analysis }) {
  const [state, setState] = useState({ status: "idle" });
  async function load() {
    setState({ status: "loading" });
    try {
      setState({ status: "ready", ...framesFromNdjson(await api.getAnalysisResultsText(analysis.id)) });
    } catch (e) {
      setState({ status: "error", message: e.message });
    }
  }
  const zoneNames = Object.fromEntries(Object.entries(analysis.zone_stats || {}).map(([id, z]) => [id, z.name]));
  const points = (state.points || []).map((p) => ({ ...p, ...Object.fromEntries(Object.entries(p.occupancy || {}).map(([id, n]) => [`z_${id}`, n])) }));
  const occSeries = Object.keys(zoneNames).map((id, i) => ({ key: `z_${id}`, label: `${zoneNames[id]} occupancy`, color: `var(--chart-${(i % 4) + 3})` }));
  return (
    <Card className="p-5">
      <CardHeader icon={Gauge} title="Frame-level timeline" subtitle={`Analysis #${analysis.id}: detections, tracks and zone occupancy per processed frame`}
        actions={state.status !== "ready" && <button type="button" className="btn btn-outline btn-sm" onClick={load} disabled={state.status === "loading"}>{state.status === "loading" ? <><Loader2 className="h-3.5 w-3.5 animate-spin" /> Loading…</> : "Load timeline"}</button>} />
      {state.status === "error" && <ErrorState className="mt-3" message={state.message} />}
      {state.status === "idle" && <p className="mt-3 text-sm text-muted">Reads this analysis' results file (it can be several MB), so it is loaded on request.</p>}
      {state.status === "ready" && (
        <div className="mt-3" data-testid="frame-timeline">
          <p className="mb-2 text-xs text-muted">{state.total} processed frames{state.points.length < state.total ? `, sampled to ${state.points.length} points` : ""}.</p>
          <TrendChart data={points} xKey="x" series={[{ key: "detections", label: "Detections" }, { key: "tracks", label: "Active tracks", color: "var(--chart-2)" }, ...occSeries]} />
        </div>)}
    </Card>
  );
}

export default function AnalyticsPage() {
  const { videos, analyses, loading, error, refresh } = useOverview();
  const [sel, setSel] = useState("all");
  const scope = useMemo(() => (sel === "all" ? analyses : analyses.filter((a) => String(a.id) === sel)), [analyses, sel]);
  const single = sel !== "all" ? scope[0] : null;
  const { events } = useEvents(scope, videos);

  // Milestone 9: server-side analytics console (filters are applied by the backend, never faked client-side)
  const [filters, setFilters] = useState(EMPTY_FILTERS);
  const [bucketSel, setBucketSel] = useState("");
  const params = useMemo(() => {
    const p = { ...periodParams(filters.period), bucket_s: single && bucketSel ? bucketSel : undefined };
    ["video_id", "zone_id", "line_id", "class_name", "severity", "status"].forEach((k) => { if (filters[k]) p[k] = filters[k]; });
    if (sel !== "all") p.analysis_id = sel;
    return p;
  }, [filters, sel, bucketSel, single]);
  const analytics = useAnalytics(params);
  const options = useMemo(() => {
    const zones = new Map(); const lines = new Map();
    analyses.forEach((a) => { (a.zones_used || []).forEach((z) => zones.set(z.id, z.name)); (a.lines_used || []).forEach((l) => lines.set(l.id, l.name)); });
    return { videos: videos.map((v) => ({ id: v.id, name: v.original_name })), zones: [...zones], lines: [...lines],
      classes: [...new Set(analyses.flatMap((a) => [...Object.keys(a.counts || {}), ...Object.keys(a.track_counts || {})]))].sort() };
  }, [analyses, videos]);

  const byClass = toRows(mergeCounts(scope, (a) => a.counts));
  const tracks = toRows(mergeCounts(scope, (a) => a.track_counts));
  const zones = zoneTotals(scope);
  const lines = lineTotals(scope);
  const dir = [{ name: "A→B", value: lines.reduce((s, l) => s + l.a_to_b, 0), color: "var(--chart-1)" }, { name: "B→A", value: lines.reduce((s, l) => s + l.b_to_a, 0), color: "var(--chart-2)" }];
  const perAnalysis = perAnalysisSeries(scope, 30);
  const maxT = Math.max(0, ...events.map((e) => e.timestamp || 0));
  const bucket = [5, 10, 30, 60, 300, 600].find((b) => maxT / b <= 24) || 600;
  const hist = single ? eventHistogram(events, bucket) : [];
  const videoName = (id) => videos.find((v) => v.id === id)?.original_name || `Video ${id}`;

  return (
    <div>
      <PageHeader icon={BarChart3} title="Analytics" description="Distributions and trends from stored analysis results."
        actions={<label className="flex items-center gap-2 text-sm text-muted">Scope
          <select aria-label="Analysis scope" value={sel} onChange={(e) => setSel(e.target.value)} className="px-2 py-1.5 text-sm">
            <option value="all">All analyses ({analyses.length})</option>
            {analyses.map((a) => <option key={a.id} value={a.id}>#{a.id} · {videoName(a.video_id)}</option>)}</select></label>} />
      {error && <ErrorState message={error} onRetry={refresh} className="mb-4" />}
      {loading ? <LoadingBlock lines={6} /> : !analyses.length ? (
        <EmptyState icon={BarChart3} title="No analysis data yet">Run an analysis on the Video Analysis page; charts are built only from stored results.</EmptyState>
      ) : (
        <div className="space-y-4">
          <Notice tone="info"><span data-testid="time-basis"><b>Video time</b> = seconds into the analysed video (used by every timeline). <b>Analysis creation time</b> = when the analysis was run (used by the “Analysis created” filter). <b>Wall-clock</b> is only used for operator response times on alerts. Individual events have no wall-clock timestamp.</span></Notice>
          <FilterBar filters={filters} onChange={setFilters} options={options} bucket={bucketSel} onBucket={setBucketSel} showBucket={!!single} />
          <AnalyticsConsole state={analytics} single={single} />
          <div className="grid gap-4 xl:grid-cols-2"><ComparePanel analyses={analyses} videoName={videoName} /><Can permission="report.export"><ReportPanel analyses={analyses} videoName={videoName} selected={single ? String(single.id) : ""} exportParams={params} /></Can></div>
          <h2 className="pt-4 text-sm font-semibold text-fg" data-testid="stored-totals-heading">Stored totals by analysis <span className="font-normal text-muted">· computed in the browser from analysis records</span></h2>
          <div className="grid gap-4 lg:grid-cols-2">
            <Card className="p-5"><CardHeader title="Detections by class" subtitle="Per-frame detections (not unique objects)" />
              <div className="mt-3"><BarsChart data={byClass} series={[{ key: "value", label: "Detections" }]} height={Math.max(160, byClass.length * 38)} horizontal legend={false} /></div></Card>
            <Card className="p-5"><CardHeader title="Track counts by class" subtitle="Unique tracked objects (ByteTrack IDs)" />
              <div className="mt-3"><DonutChart data={tracks} /></div></Card>
            <Card className="p-5"><CardHeader title="Zone entries & exits" subtitle="Restricted zones" />
              <div className="mt-3"><BarsChart data={zones} series={[{ key: "entries", label: "Entries" }, { key: "exits", label: "Exits" }]} /></div></Card>
            <Card className="p-5"><CardHeader title="Zone occupancy" subtitle="Peak simultaneous objects inside each zone" />
              <div className="mt-3"><BarsChart data={zones} series={[{ key: "peak", label: "Peak occupancy", color: "var(--chart-4)" }]} legend={false} /></div></Card>
            <Card className="p-5"><CardHeader title="Line crossings" subtitle="Per virtual line, by direction" />
              <div className="mt-3"><BarsChart data={lines} stacked series={[{ key: "a_to_b", label: "A→B", color: "var(--chart-1)" }, { key: "b_to_a", label: "B→A", color: "var(--chart-2)" }]} /></div></Card>
            <Card className="p-5"><CardHeader title="A→B vs B→A" subtitle="All lines in scope" />
              <div className="mt-3"><DonutChart data={dir} /></div></Card>
            <Card className="p-5"><CardHeader title="Events over video time" subtitle={single ? `Analysis #${single.id}, bucketed by video time` : "Select one analysis to see events by video time"} />
              <div className="mt-3">{single ? <BarsChart data={hist} xKey="x" stacked series={[{ key: "zone", label: "Zone events" }, { key: "line", label: "Line crossings", color: "var(--chart-2)" }]} />
                : <BarsChart data={perAnalysis} xKey="label" stacked series={[{ key: "zone", label: "Zone events" }, { key: "line", label: "Line crossings", color: "var(--chart-2)" }]} />}</div></Card>
            <Card className="p-5"><CardHeader icon={Gauge} title="Analysis FPS" subtitle="End-to-end speed of each analysis" />
              <div className="mt-3"><TrendChart data={perAnalysis.filter((p) => p.fps != null)} xKey="label" series={[{ key: "fps", label: "FPS" }]} /></div>
              {perAnalysis.some((p) => p.avgInference != null) && <ValueLegend items={[{ name: "avg inference ms", value: avg(perAnalysis.map((p) => p.avgInference)), color: "var(--chart-1)" }, { name: "avg tracking ms", value: avg(perAnalysis.map((p) => p.avgTracking)), color: "var(--chart-2)" }]} />}</Card>
          </div>
          {single && <Frames key={single.id} analysis={single} />}
          <Notice tone="info">
            Events carry video time, not wall-clock time, and the database stores per-analysis totals, so "over time" views are per analysis or per video timeline.
            A real historical trend (events per hour/day) needs an event table with wall-clock timestamps, which the platform does not have yet.
          </Notice>
        </div>)}
    </div>
  );
}
const avg = (xs) => { const v = xs.filter((x) => x != null); return v.length ? Math.round((v.reduce((a, b) => a + b, 0) / v.length) * 10) / 10 : 0; };
