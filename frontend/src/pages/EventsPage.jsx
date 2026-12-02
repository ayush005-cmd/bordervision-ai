import { useMemo, useState } from "react";
import { ArrowDownRight, ArrowUpRight, Bell, DoorClosed, DoorOpen, ListFilter, Milestone, ShieldAlert, Spline } from "lucide-react";
import { useOverview } from "../hooks/useOverview";
import { DIRECTION_LABEL, KIND_LABEL, useEvents } from "../hooks/useEvents";
import { Badge, Card, CardHeader, EmptyState, ErrorState, LoadingBlock, Modal, Notice, PageHeader, Segmented, cx } from "../components/ui";
import { formatClock, formatDateTime } from "../utils/format";

export const KIND_META = {
  zone_enter: { icon: DoorOpen, tone: "warning" },
  zone_exit: { icon: DoorClosed, tone: "neutral" },
  line_cross: { icon: Spline, tone: "info" },
};
export const SEVERITY_META = { normal: { label: "Normal", tone: "success" }, warning: { label: "Warning", tone: "warning" }, critical: { label: "Critical", tone: "danger" } };
const PAGE = 100;

export function SeverityBadge({ severity }) {
  const m = SEVERITY_META[severity];
  return <Badge tone={m.tone} icon={severity === "normal" ? undefined : ShieldAlert}>{m.label}</Badge>;
}
export function KindBadge({ kind }) {
  const m = KIND_META[kind];
  return <Badge tone={m.tone} icon={m.icon}>{KIND_LABEL[kind]}</Badge>;
}
const Direction = ({ d }) => d ? (
  <span className="inline-flex items-center gap-1 font-medium">{d === "a_to_b" ? <ArrowUpRight className="h-3.5 w-3.5 text-[var(--chart-1)]" /> : <ArrowDownRight className="h-3.5 w-3.5 text-[var(--chart-2)]" />}{DIRECTION_LABEL[d]}</span>
) : <span className="text-muted">—</span>;

function Chip({ active, onClick, children, count, disabled, title }) {
  return (
    <button type="button" aria-pressed={active} disabled={disabled} title={title} onClick={onClick}
      className={cx("badge cursor-pointer transition", active ? "badge-primary" : "badge-neutral hover:text-fg", disabled && "cursor-not-allowed opacity-50")}>
      {children}{count != null && <span className="tabular opacity-70">{count}</span>}
    </button>
  );
}

export function filterEvents(events, f) {
  const q = f.track.trim();
  return events.filter((e) =>
    (!f.kinds.size || f.kinds.has(e.kind)) && (!f.severities.size || f.severities.has(e.severity)) &&
    (!f.source || e.sourceName === f.source) && (!f.cls || e.className === f.cls) &&
    (!f.analysis || String(e.analysisId) === f.analysis) && (!f.direction || e.direction === f.direction) &&
    (!q || String(e.trackId) === q.replace(/^#/, "")));
}

const sortEvents = (a, b) => b.analysisId - a.analysisId || b.timestamp - a.timestamp || b.frame - a.frame;
const toggle = (set, v) => { const n = new Set(set); n.has(v) ? n.delete(v) : n.add(v); return n; };

export default function EventsPage() {
  const { videos, analyses, loading: overviewLoading, error: overviewError, refresh } = useOverview();
  const { events, loading, error, truncated } = useEvents(analyses, videos);
  const [view, setView] = useState("table");
  const [f, setF] = useState({ kinds: new Set(), severities: new Set(), source: "", cls: "", analysis: "", direction: "", track: "" });
  const [shown, setShown] = useState(PAGE);
  const [detail, setDetail] = useState(null);
  const update = (patch) => { setF((p) => ({ ...p, ...patch })); setShown(PAGE); };

  const sorted = useMemo(() => [...events].sort(sortEvents), [events]);
  const filtered = useMemo(() => filterEvents(sorted, f), [sorted, f]);
  const count = (fn) => events.filter(fn).length;
  const sources = [...new Set(events.map((e) => e.sourceName))].sort();
  const classes = [...new Set(events.map((e) => e.className))].sort();
  const analysisIds = [...new Set(events.map((e) => e.analysisId))].sort((a, b) => b - a);
  const dirty = f.kinds.size || f.severities.size || f.source || f.cls || f.analysis || f.direction || f.track;
  const reset = () => update({ kinds: new Set(), severities: new Set(), source: "", cls: "", analysis: "", direction: "", track: "" });

  const timelineGroups = useMemo(() => {
    const g = new Map();
    for (const e of filtered.slice(0, shown)) (g.get(e.analysisId) || g.set(e.analysisId, []).get(e.analysisId)).push(e);
    return [...g.entries()].map(([id, list]) => ({ id, list: [...list].sort((a, b) => a.timestamp - b.timestamp || a.frame - b.frame), video: list[0].videoName }));
  }, [filtered, shown]);

  return (
    <div>
      <PageHeader icon={Bell} title="Events" description="Zone entries/exits and line crossings recorded by completed and running analyses."
        actions={<Segmented label="View" value={view} onChange={setView} options={[{ value: "table", label: "Table" }, { value: "timeline", label: "Timeline" }]} />} />
      {(error || overviewError) && <ErrorState message={error || overviewError} onRetry={refresh} className="mb-4" />}
      <Notice tone="info" className="mb-4">
        Severity is a rule-based label, not a threat assessment: an entry into an operator-defined restricted zone is flagged <b>Warning</b> for review;
        exits and line crossings are <b>Normal</b>. <b>Critical</b> is reserved — no current rule has enough information to assign it.
      </Notice>

      <Card className="mb-4 p-4">
        <div className="flex flex-wrap items-center gap-x-5 gap-y-3">
          <ListFilter className="h-4 w-4 text-muted" aria-hidden="true" />
          <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Event type">
            {Object.keys(KIND_LABEL).map((k) => <Chip key={k} active={f.kinds.has(k)} count={count((e) => e.kind === k)} onClick={() => update({ kinds: toggle(f.kinds, k) })}>{KIND_LABEL[k]}</Chip>)}
          </div>
          <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Severity">
            {Object.entries(SEVERITY_META).map(([k, m]) => <Chip key={k} active={f.severities.has(k)} count={count((e) => e.severity === k)} disabled={k === "critical"} title={k === "critical" ? "No current rule assigns Critical" : undefined} onClick={() => update({ severities: toggle(f.severities, k) })}>{m.label}</Chip>)}
          </div>
          <div className="flex items-center gap-1.5" role="group" aria-label="Direction">
            {["a_to_b", "b_to_a"].map((d) => <Chip key={d} active={f.direction === d} onClick={() => update({ direction: f.direction === d ? "" : d })}>{DIRECTION_LABEL[d]}</Chip>)}
          </div>
        </div>
        <div className="mt-3 grid grid-cols-2 gap-3 md:grid-cols-4">
          {[["Zone / line", "source", sources, f.source], ["Object class", "cls", classes, f.cls], ["Analysis", "analysis", analysisIds.map(String), f.analysis]].map(([label, key, opts, val]) => (
            <label key={key} className="text-xs text-muted">{label}
              <select aria-label={label} value={val} onChange={(e) => update({ [key]: e.target.value })} className="mt-1 block w-full px-2 py-1.5 text-sm">
                <option value="">All</option>{opts.map((o) => <option key={o} value={o}>{key === "analysis" ? `#${o}` : o}</option>)}
              </select></label>
          ))}
          <label className="text-xs text-muted">Track ID
            <input type="search" aria-label="Track ID" placeholder="e.g. 12" value={f.track} onChange={(e) => update({ track: e.target.value })} className="mt-1 block w-full px-2 py-1.5 text-sm" /></label>
        </div>
        <div className="mt-3 flex items-center justify-between text-xs text-muted">
          <span data-testid="event-count">{filtered.length} of {events.length} events</span>
          {dirty ? <button type="button" className="btn btn-ghost btn-sm" onClick={reset}>Clear filters</button> : null}
        </div>
      </Card>

      {(loading || overviewLoading) && !events.length ? <LoadingBlock label="Loading events…" lines={5} /> : !events.length ? (
        <EmptyState icon={Milestone} title="No events recorded yet">Draw a restricted zone or a virtual line on a video, run an analysis with tracking on, and the resulting events will be listed here.</EmptyState>
      ) : !filtered.length ? (
        <EmptyState icon={ListFilter} title="No events match these filters" action={<button type="button" className="btn btn-outline" onClick={reset}>Clear filters</button>} />
      ) : view === "table" ? (
        <Card className="overflow-hidden"><div className="overflow-x-auto">
          <table className="data-table" data-testid="events-table">
            <thead><tr><th>Time</th><th>Event</th><th>Severity</th><th>Zone / line</th><th>Class</th><th>Track</th><th>Direction</th><th>Analysis</th></tr></thead>
            <tbody>{filtered.slice(0, shown).map((e) => (
              <tr key={e.key} tabIndex={0} className="cursor-pointer" onClick={() => setDetail(e)} onKeyDown={(ev) => ev.key === "Enter" && setDetail(e)} data-testid="event-row">
                <td className="tabular label-font whitespace-nowrap">{formatClock(e.timestamp)}<span className="ml-1 text-xs text-muted">f{e.frame}</span></td>
                <td><KindBadge kind={e.kind} /></td><td><SeverityBadge severity={e.severity} /></td><td>{e.sourceName}</td>
                <td className="capitalize">{e.className}</td><td className="tabular">#{e.trackId}</td><td><Direction d={e.direction} /></td>
                <td className="whitespace-nowrap text-muted">#{e.analysisId} · <span className="inline-block max-w-[9rem] truncate align-bottom">{e.videoName}</span></td></tr>))}</tbody>
          </table></div></Card>
      ) : (
        <div className="space-y-4" data-testid="events-timeline">
          {timelineGroups.map((g) => (
            <Card key={g.id} className="p-5">
              <CardHeader title={`Analysis #${g.id}`} subtitle={`${g.video} · ${g.list.length} event${g.list.length === 1 ? "" : "s"} shown, in video-time order`} />
              <ol className="relative mt-4 space-y-3 border-l border-line-strong pl-5">
                {g.list.map((e) => { const M = KIND_META[e.kind]; return (
                  <li key={e.key} className="relative" data-testid="timeline-item">
                    <span className="absolute -left-[1.78rem] top-1 flex h-4 w-4 items-center justify-center rounded-full border border-line-strong bg-surface" style={{ color: `var(--${M.tone === "neutral" ? "muted" : M.tone})` }}><M.icon className="h-2.5 w-2.5" /></span>
                    <button type="button" onClick={() => setDetail(e)} className="group w-full rounded-md px-2 py-1 text-left transition hover:bg-[var(--row-hover)]">
                      <div className="flex flex-wrap items-center gap-2 text-sm"><span className="tabular label-font text-xs text-muted">{formatClock(e.timestamp)}</span><KindBadge kind={e.kind} /><SeverityBadge severity={e.severity} /></div>
                      <p className="mt-0.5 text-sm text-fg2"><span className="capitalize">{e.className}</span> #{e.trackId} · {e.sourceName}{e.direction ? ` · ${DIRECTION_LABEL[e.direction]}` : ""}</p>
                    </button></li>); })}
              </ol></Card>))}
        </div>
      )}
      {filtered.length > shown && <div className="mt-4 text-center"><button type="button" className="btn btn-outline" onClick={() => setShown((n) => n + PAGE)}>Show more ({filtered.length - shown} left)</button></div>}
      {truncated && <Notice tone="warning" className="mt-4">Only the most recent analyses' stored events are listed (the database keeps a capped number per analysis; each analysis' results file holds all of them).</Notice>}

      <Modal open={!!detail} onClose={() => setDetail(null)} title="Event details" wide>
        {detail && (
          <div data-testid="event-detail">
            <div className="mb-4 flex flex-wrap gap-2"><KindBadge kind={detail.kind} /><SeverityBadge severity={detail.severity} /></div>
            <dl className="grid grid-cols-2 gap-x-6 gap-y-3 text-sm">
              {[["Zone / line", detail.sourceName], ["Object class", detail.className], ["Track ID", `#${detail.trackId}`], ["Direction", detail.direction ? DIRECTION_LABEL[detail.direction] : "—"],
                ["Video time", formatClock(detail.timestamp)], ["Frame", detail.frame], ["Video", detail.videoName], ["Analysis", `#${detail.analysisId} · ${formatDateTime(detail.analysisCreatedAt)}`],
                ["Ground point", detail.point ? `${detail.point[0]}, ${detail.point[1]} px` : "—"], ["Crossing point", detail.crossingPoint ? `${detail.crossingPoint[0]}, ${detail.crossingPoint[1]} px` : "—"],
                ...(detail.reason ? [["Reason", detail.reason === "track_ended" ? "Track ended while inside" : "Left the zone (debounced)"]] : [])].map(([k, v]) => (
                <div key={k}><dt className="text-xs uppercase tracking-wide text-muted">{k}</dt><dd className="mt-0.5 font-medium text-fg">{v}</dd></div>))}
            </dl>
            <p className="mt-4 border-t border-line pt-3 text-xs text-muted">
              {detail.severity === "warning" ? "Flagged Warning because the object was confirmed inside a zone the operator marked as restricted. This is not a determination of intent or threat." : "Recorded as Normal: informational event, no rule flags it."}
            </p>
          </div>)}
      </Modal>
    </div>
  );
}
