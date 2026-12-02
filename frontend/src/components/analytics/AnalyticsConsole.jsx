import { useState } from "react";
import { Activity, ClipboardList, Crosshair, Filter, Layers, Lightbulb, ScanSearch, Route, Siren, TimerReset, Gauge, Boxes } from "lucide-react";
import { BarsChart, DonutChart, TrendChart } from "../charts";
import { Badge, Card, CardHeader, EmptyState, ErrorState, KpiCard, Notice, Skeleton } from "../ui";
import { SeverityBadge } from "../alerts/AlertBadges";
import { num, pctText, rows, secs } from "./format";

const SEL = "w-full px-2 py-1.5 text-sm";
const PERIODS = { "": "Any time", "24": "Last 24 hours", "168": "Last 7 days", "720": "Last 30 days" };

export const EMPTY_FILTERS = { video_id: "", zone_id: "", line_id: "", class_name: "", severity: "", status: "", period: "" };

export function periodParams(period) {
  return period ? { created_from: new Date(Date.now() - Number(period) * 3600_000).toISOString() } : {};
}

function Field({ label, children }) {
  return <label className="flex flex-col gap-1 text-xs text-muted">{label}{children}</label>;
}

export function FilterBar({ filters, onChange, options, bucket, onBucket, showBucket }) {
  const [open, setOpen] = useState(false);
  const active = Object.values(filters).filter(Boolean).length;
  const set = (k) => (e) => onChange({ ...filters, [k]: e.target.value });
  return (
    <Card className="mb-4 p-4" data-testid="analytics-filters">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <button type="button" className="btn btn-outline btn-sm lg:hidden" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
          <Filter className="h-4 w-4" aria-hidden="true" />Filters{active ? ` (${active})` : ""}
        </button>
        <p className="text-xs text-muted">Filters apply to the server-side analytics below. The analysis itself is chosen with “Scope”.</p>
        {active > 0 && <button type="button" className="btn btn-ghost btn-sm" onClick={() => onChange(EMPTY_FILTERS)}>Reset filters</button>}
      </div>
      <div className={`${open ? "grid" : "hidden"} mt-3 grid-cols-2 gap-3 sm:grid-cols-3 lg:grid lg:grid-cols-4 xl:grid-cols-8`}>
        <Field label="Video"><select aria-label="Video" className={SEL} value={filters.video_id} onChange={set("video_id")}><option value="">All</option>{options.videos.map((v) => <option key={v.id} value={v.id}>{v.name}</option>)}</select></Field>
        <Field label="Zone"><select aria-label="Zone" className={SEL} value={filters.zone_id} onChange={set("zone_id")}><option value="">All</option>{options.zones.map(([id, n]) => <option key={id} value={id}>{n}</option>)}</select></Field>
        <Field label="Line"><select aria-label="Line" className={SEL} value={filters.line_id} onChange={set("line_id")}><option value="">All</option>{options.lines.map(([id, n]) => <option key={id} value={id}>{n}</option>)}</select></Field>
        <Field label="Object class"><select aria-label="Object class" className={SEL} value={filters.class_name} onChange={set("class_name")}><option value="">All</option>{options.classes.map((c) => <option key={c} value={c}>{c}</option>)}</select></Field>
        <Field label="Alert severity"><select aria-label="Alert severity" className={SEL} value={filters.severity} onChange={set("severity")}><option value="">All</option><option value="normal">Normal</option><option value="warning">Warning</option><option value="critical">Critical</option></select></Field>
        <Field label="Alert / incident status"><select aria-label="Alert status" className={SEL} value={filters.status} onChange={set("status")}><option value="">All</option><option value="new">New</option><option value="acknowledged">Acknowledged</option><option value="resolved">Resolved</option></select></Field>
        <Field label="Analysis created"><select aria-label="Analysis created" className={SEL} value={filters.period} onChange={set("period")}>{Object.entries(PERIODS).map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></Field>
        {showBucket && <Field label="Timeline bucket"><select aria-label="Timeline bucket" className={SEL} value={bucket} onChange={(e) => onBucket(e.target.value)}><option value="">Auto</option>{[1, 5, 10, 30, 60].map((b) => <option key={b} value={b}>{b} s</option>)}</select></Field>}
      </div>
    </Card>
  );
}

function Section({ icon: Icon, title, subtitle, children, testid }) {
  return (
    <section className="mt-6" data-testid={testid} aria-label={title}>
      <h2 className="mb-3 flex items-center gap-2 text-sm font-semibold text-fg"><Icon className="h-4 w-4 text-primary" aria-hidden="true" />{title}{subtitle && <span className="font-normal text-muted"> · {subtitle}</span>}</h2>
      {children}
    </section>
  );
}

const NeedOne = () => <p className="mt-3 text-sm text-muted">Select a single analysis (Scope) to see this over video time.</p>;

function Timeline({ tl, series, stacked }) {
  if (!tl) return <NeedOne />;
  return <div className="mt-3"><BarsChart data={tl.buckets} xKey="label" stacked={stacked} series={series} /><p className="mt-1 text-xs text-muted">Video time, {tl.bucket_s}-second buckets (not wall-clock).{tl.events_from_stored_events ? " Events come from the stored (capped) event list." : ""}</p></div>;
}

function Table({ head, children, testid, empty }) {
  return <div className="overflow-x-auto"><table className="data-table" data-testid={testid}><thead><tr>{head.map((h, i) => <th key={h} className={i ? "text-right" : ""}>{h}</th>)}</tr></thead><tbody>{children}</tbody></table>{empty}</div>;
}

export function Insights({ insights }) {
  return (
    <Card className="p-5" data-testid="insights">
      <CardHeader icon={Lightbulb} title="Key insights" subtitle="Computed from the numbers below; shown only when the data supports them" />
      {insights.length === 0 ? <p className="mt-3 text-sm text-muted">No insights are supported by the current data.</p> : (
        <ul className="mt-3 space-y-1.5 text-sm">{insights.map((i) => <li key={i.id} className="flex gap-2" data-insight={i.id}><span aria-hidden="true" className="text-primary">▸</span><span>{i.text}</span></li>)}</ul>)}
    </Card>
  );
}

export default function AnalyticsConsole({ state, single }) {
  const { data, loading, error, refresh } = state;
  if (error) return <ErrorState message={error} onRetry={refresh} className="mb-4" />;
  if (loading && !data) return <div data-testid="analytics-loading" className="grid grid-cols-2 gap-3 lg:grid-cols-4 xl:grid-cols-7">{Array.from({ length: 7 }, (_, i) => <Skeleton key={i} className="h-24" />)}</div>;
  if (!data) return null;
  const { kpis: k, detections: d, tracking: t, zones: z, lines: ln, alerts: al, incidents: inc, performance: perf, timeline: tl } = data;
  if (!k.analyses) return <div data-testid="analytics-empty"><EmptyState icon={Boxes} title="No finished analyses match these filters">Change the scope or filters; only completed or stopped analyses are included.</EmptyState></div>;
  const sev = Object.entries(al.by_severity).map(([name, value]) => ({ name: name[0].toUpperCase() + name.slice(1), value }));
  const status = Object.entries(al.by_status).map(([name, value]) => ({ name: name[0].toUpperCase() + name.slice(1), value }));
  const zoneBars = z.rows.map((r) => ({ name: r.name, entries: r.entries, exits: r.exits }));
  const lineBars = ln.rows.map((r) => ({ name: r.name, a_to_b: r.a_to_b, b_to_a: r.b_to_a }));
  return (
    <div data-testid="analytics-console" className={loading ? "opacity-70 transition" : "transition"} aria-busy={loading}>
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4 xl:grid-cols-7" data-testid="analytics-kpis">
        <KpiCard label="Total Analyses" value={num(k.analyses)} hint="finished, in scope" icon={Activity} />
        <KpiCard label="Total Detections" value={num(k.detections)} hint="per-frame, not unique" icon={ScanSearch} tone="secondary" />
        <KpiCard label="Unique Tracks" value={num(k.unique_tracks)} hint="ByteTrack identities" icon={Route} tone="success" />
        <KpiCard label="Zone Events" value={num(k.zone_events)} hint="entries + exits" icon={Layers} tone="warning" />
        <KpiCard label="Line Crossings" value={num(k.line_crossings)} hint="A→B + B→A" icon={Crosshair} tone="danger" />
        <KpiCard label="Alerts" value={num(k.alerts)} hint="generated from events" icon={Siren} tone="primary" />
        <KpiCard label="Incidents" value={num(k.incidents)} hint="operator-created" icon={ClipboardList} tone="info" />
      </div>
      <div className="mt-4"><Insights insights={data.insights} /></div>
      {data.notes.length > 0 && <div className="mt-3 space-y-1" data-testid="analytics-notes">{data.notes.map((n) => <Notice key={n} tone="info">{n}</Notice>)}</div>}

      <Section icon={ScanSearch} title="Detection & tracking" testid="section-detection">
        <div className="grid gap-4 lg:grid-cols-2">
          <Card className="p-5"><CardHeader title="Class distribution" subtitle={d.per_frame_avg != null ? `${num(d.per_frame_avg, 2)} detections per frame on average` : undefined} />
            <div className="mt-3"><BarsChart data={rows(d.by_class)} series={[{ key: "value", label: "Detections" }]} horizontal legend={false} height={Math.max(160, d.by_class.length * 38)} /></div>
            <ul className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-fg2" data-testid="class-share">{d.by_class.map((c) => <li key={c.name}>{c.name} <span className="tabular font-medium text-fg">{pctText(c.percent)}</span></li>)}</ul></Card>
          <Card className="p-5"><CardHeader title="Unique tracks by class" subtitle={t.detail_available ? `avg ${secs(t.avg_duration_s)} · longest ${secs(t.longest_track?.duration_s)} · avg active ${num(t.avg_active_per_frame, 2)}` : t.note} />
            <div className="mt-3"><DonutChart data={rows(t.by_class)} /></div></Card>
          <Card className="p-5"><CardHeader title="Detection activity" subtitle="average detections per frame" /><Timeline tl={tl} series={[{ key: "avg_detections_per_frame", label: "Detections / frame" }]} /></Card>
          <Card className="p-5"><CardHeader title="Track activity" subtitle="new tracks and average active tracks" />
            {tl ? <div className="mt-3"><TrendChart data={tl.buckets} xKey="label" series={[{ key: "avg_active_tracks", label: "Avg active tracks" }, { key: "new_tracks", label: "New tracks", color: "var(--chart-2)" }]} /></div> : <NeedOne />}</Card>
        </div>
      </Section>

      <Section icon={Layers} title="Zone activity" testid="section-zones">
        <div className="grid gap-4 lg:grid-cols-2">
          <Card className="p-5"><CardHeader title="Entries vs exits" /><div className="mt-3"><BarsChart data={zoneBars} series={[{ key: "entries", label: "Entries" }, { key: "exits", label: "Exits" }]} /></div></Card>
          <Card className="overflow-hidden"><CardHeader className="p-5 pb-3" title="Zone ranking" subtitle="most active first" />
            <Table head={["Zone", "Entries", "Exits", "Entry/exit", "Peak occ."]} testid="zone-ranking" empty={!z.rows.length && <p className="px-5 pb-5 text-sm text-muted">No zone data in this scope.</p>}>
              {z.rows.map((r) => <tr key={r.name}><td>{r.name}</td><td className="tabular text-right">{r.entries}</td><td className="tabular text-right">{r.exits}</td><td className="tabular text-right">{num(r.entry_exit_ratio, 2)}</td><td className="tabular text-right">{num(r.peak_occupancy)}</td></tr>)}
            </Table></Card>
          <Card className="p-5 lg:col-span-2"><CardHeader title="Zone activity over video time" /><Timeline tl={tl} stacked series={[{ key: "zone_entries", label: "Entries" }, { key: "zone_exits", label: "Exits", color: "var(--chart-2)" }]} /></Card>
        </div>
        {z.note && <p className="mt-2 text-xs text-muted">{z.note}</p>}
      </Section>

      <Section icon={Crosshair} title="Line activity" testid="section-lines">
        <div className="grid gap-4 lg:grid-cols-2">
          <Card className="p-5"><CardHeader title="Crossings by line and direction" /><div className="mt-3"><BarsChart data={lineBars} stacked series={[{ key: "a_to_b", label: "A→B", color: "var(--chart-1)" }, { key: "b_to_a", label: "B→A", color: "var(--chart-2)" }]} /></div></Card>
          <Card className="p-5"><CardHeader title="Direction distribution" subtitle={ln.a_to_b_percent != null ? `A→B ${ln.a_to_b_percent}% of ${ln.total}` : undefined} />
            <div className="mt-3"><DonutChart data={[{ name: "A→B", value: ln.a_to_b, color: "var(--chart-1)" }, { name: "B→A", value: ln.b_to_a, color: "var(--chart-2)" }]} /></div></Card>
          <Card className="p-5"><CardHeader title="Crossings by class" /><div className="mt-3"><BarsChart data={rows(ln.by_class)} series={[{ key: "value", label: "Crossings" }]} legend={false} /></div></Card>
          <Card className="p-5"><CardHeader title="Crossing activity over video time" /><Timeline tl={tl} series={[{ key: "line_crossings", label: "Crossings" }]} /></Card>
        </div>
      </Section>

      <Section icon={Siren} title="Alert intelligence" subtitle="descriptive statistics of generated alerts" testid="section-alerts">
        <div className="grid gap-4 lg:grid-cols-3">
          <Card className="p-5"><CardHeader title="Alerts by severity" /><div className="mt-3"><BarsChart data={sev} series={[{ key: "value", label: "Alerts" }]} legend={false} /></div></Card>
          <Card className="p-5"><CardHeader title="Alert status" /><div className="mt-3"><DonutChart data={status} /></div></Card>
          <Card className="p-5"><CardHeader title="Alerts by type" /><div className="mt-3"><BarsChart data={rows(al.by_type).map((r) => ({ ...r, name: r.name.replace(/_/g, " ") }))} horizontal legend={false} series={[{ key: "value", label: "Alerts" }]} height={Math.max(140, al.by_type.length * 40)} /></div></Card>
          <Card className="p-5"><CardHeader title="Alerts by zone" /><div className="mt-3"><BarsChart data={rows(al.by_zone)} series={[{ key: "value", label: "Alerts" }]} legend={false} /></div></Card>
          <Card className="p-5"><CardHeader title="Alerts by line" /><div className="mt-3"><BarsChart data={rows(al.by_line)} series={[{ key: "value", label: "Alerts" }]} legend={false} /></div></Card>
          <Card className="p-5"><CardHeader title="Alerts by class" /><div className="mt-3"><BarsChart data={rows(al.by_class)} series={[{ key: "value", label: "Alerts" }]} legend={false} /></div></Card>
          <Card className="p-5 lg:col-span-2"><CardHeader title="Alerts over video time" /><Timeline tl={tl} series={[{ key: "alerts", label: "Alerts" }]} /></Card>
          <Card className="p-5"><CardHeader icon={TimerReset} title="Operator response" subtitle="wall-clock" />
            <dl className="mt-3 space-y-1 text-sm" data-testid="alert-response">
              <div className="flex justify-between"><dt className="text-muted">Acknowledged</dt><dd className="tabular">{al.response.time_to_acknowledge.count} · median {secs(al.response.time_to_acknowledge.median_s)}</dd></div>
              <div className="flex justify-between"><dt className="text-muted">Resolved</dt><dd className="tabular">{al.response.time_to_resolve.count} · median {secs(al.response.time_to_resolve.median_s)}</dd></div>
            </dl><p className="mt-2 text-xs text-muted">Time from alert generation to an operator action; empty until alerts are actioned.</p></Card>
        </div>
      </Section>

      <Section icon={ClipboardList} title="Incidents" testid="section-incidents">
        <Card className="overflow-hidden">
          {inc.total === 0 ? <p className="p-5 text-sm text-muted">No incidents in this scope. Incidents are created from selected alerts in the Alert Center.</p> : (
            <>
              <div className="flex flex-wrap gap-x-6 gap-y-1 p-5 pb-3 text-sm" data-testid="incident-stats">
                <span>{inc.total} total</span><span>{inc.by_status.open} open</span><span>{inc.by_status.acknowledged} acknowledged</span><span>{inc.by_status.resolved} resolved</span>
                <span>{inc.alerts_per_incident.mean} alerts / incident (max {inc.alerts_per_incident.max})</span>
                {inc.duration.resolved_count > 0 && <span>median resolution {secs(inc.duration.median_s)} (wall-clock)</span>}
              </div>
              <Table head={["Incident", "Severity", "Status", "Alerts", "Video time"]} testid="incident-table">
                {inc.items.map((i) => <tr key={i.id}><td>#{i.id} {i.title}</td><td className="text-right"><SeverityBadge severity={i.severity} /></td><td className="text-right"><Badge>{i.status}</Badge></td><td className="tabular text-right">{i.alert_count}</td><td className="tabular text-right">{num(i.start_s, 1)}–{num(i.end_s, 1)} s</td></tr>)}
              </Table>
            </>)}
        </Card>
      </Section>

      <Section icon={Gauge} title="Performance" subtitle="measured per analysis" testid="section-performance">
        <Card className="overflow-hidden"><div className="flex flex-wrap gap-x-6 p-5 pb-3 text-sm"><span data-testid="weighted-fps">Frame-weighted FPS: <b className="tabular">{num(perf.weighted_fps, 1)}</b></span><span>{num(perf.total_processed_frames)} frames in {num(perf.total_processing_s, 1)} s</span></div>
          <Table head={["Analysis", "Video", "FPS", "Time", "Frames", "Duration", "Resolution", "Config"]} testid="performance-table">
            {perf.rows.map((r) => <tr key={r.analysis_id}><td>#{r.analysis_id}</td><td className="max-w-[12rem] truncate text-right">{r.video_name}</td><td className="tabular text-right">{num(r.fps, 1)}</td><td className="tabular text-right">{secs(r.elapsed_s)}</td><td className="tabular text-right">{num(r.processed_frames)}</td><td className="tabular text-right">{secs(r.video_duration_s)}</td><td className="text-right">{r.resolution}</td><td className="text-right text-xs text-muted">{r.model} · {r.imgsz}px · conf {r.confidence} · skip {r.frame_skip} · {r.tracking ? r.tracker : "no tracking"}</td></tr>)}
          </Table></Card>
      </Section>
    </div>
  );
}
