import { useEffect, useState } from "react";
import { BellRing, Check, Cpu, Info, Layers, Palette, Route, ScanSearch, Server, Settings as SettingsIcon, Spline } from "lucide-react";
import { api } from "../services/api";
import { DENSITIES, MOTIONS, THEMES } from "../theme/themes";
import { useTheme } from "../theme/ThemeProvider";
import { useAlerts } from "../hooks/useAlerts";
import { SeverityBadge } from "../components/alerts/AlertBadges";
import { Badge, Card, CardHeader, ErrorState, LoadingBlock, Notice, PageHeader, Segmented, cx } from "../components/ui";

/** Mini preview rendered with the theme's own tokens (data-theme on the wrapper), not a screenshot. */
function ThemePreview({ id }) {
  return (
    <div data-theme={id} className="flex h-24 overflow-hidden rounded-md border" style={{ background: "var(--bg)", backgroundImage: "var(--bg-image)", borderColor: "var(--line-strong)" }} aria-hidden="true">
      <div className="w-1/5 space-y-1 p-1.5" style={{ background: "var(--side-bg)", borderRight: "1px solid var(--side-border)" }}>
        <div className="h-1.5 rounded-sm" style={{ background: "var(--primary)" }} /><div className="h-1.5 rounded-sm" style={{ background: "var(--side-active-bg)" }} /><div className="h-1.5 rounded-sm" style={{ background: "var(--line)" }} />
      </div>
      <div className="flex-1 space-y-1.5 p-1.5">
        <div className="flex gap-1.5">{[1, 2, 3].map((i) => <div key={i} className="h-6 flex-1" style={{ background: "var(--card-bg)", border: "1px solid var(--card-border)", borderRadius: "var(--radius-sm)", backdropFilter: "var(--card-backdrop)" }} />)}</div>
        <div className="flex h-9 items-end gap-1 p-1" style={{ background: "var(--card-bg)", border: "1px solid var(--card-border)", borderRadius: "var(--radius-sm)" }}>
          {[40, 70, 55, 90, 65, 80].map((h, i) => <div key={i} className="flex-1" style={{ height: `${h}%`, background: `var(--chart-${(i % 4) + 1})`, borderRadius: 1 }} />)}
        </div>
      </div>
    </div>
  );
}

function Appearance() {
  const { theme, setTheme, density, setDensity, motion, setMotion } = useTheme();
  return (
    <div className="space-y-6">
      <section aria-labelledby="themes-h">
        <h3 id="themes-h" className="mb-3 text-sm text-fg">Theme</h3>
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3" role="radiogroup" aria-label="Theme">
          {THEMES.map((t) => (
            <button key={t.id} type="button" role="radio" aria-checked={theme === t.id} aria-label={t.label} onClick={() => setTheme(t.id)}
              className={cx("card card-hover p-3 text-left", theme === t.id && "!border-primary ring-2 ring-primary/40")} data-testid={`theme-${t.id}`}>
              <ThemePreview id={t.id} />
              <div className="mt-2.5 flex items-center justify-between gap-2"><span className="text-sm font-medium text-fg">{t.label}</span>
                {theme === t.id ? <Badge tone="primary" icon={Check}>Active</Badge> : <Badge>{t.mode}</Badge>}</div>
              <p className="mt-0.5 text-xs text-muted">{t.blurb}</p>
            </button>))}
        </div>
      </section>
      <div className="grid gap-6 sm:grid-cols-2">
        <section><h3 className="mb-2 text-sm text-fg">Density</h3><Segmented label="Density" value={density} onChange={setDensity} options={DENSITIES.map((d) => ({ value: d.id, label: d.label }))} />
          <p className="mt-1.5 text-xs text-muted">Scales spacing across the whole interface.</p></section>
        <section><h3 className="mb-2 text-sm text-fg">Animations</h3><Segmented label="Animations" value={motion} onChange={setMotion} options={MOTIONS.map((m) => ({ value: m.id, label: m.label }))} />
          <p className="mt-1.5 text-xs text-muted">“Follow system” respects your operating system's reduced-motion setting.</p></section>
      </div>
      <Notice tone="info">Your choice is stored in this browser only. The annotated output video is rendered by the server with a fixed colour scheme, so it looks the same in every theme.</Notice>
    </div>
  );
}

const LABELS = {
  model: ["Model file", "YOLO weights in use"], model_present: ["Model present", ""], confidence_threshold: ["Confidence threshold", "Minimum detection confidence"],
  iou_threshold: ["IoU threshold", "Overlap for non-max suppression"], inference_size: ["Inference size", "Input resolution (px); smaller = faster"], frame_skip: ["Frame skip", "Analyse every Nth frame"],
  device: ["Device", "cpu / cuda / mps"], allowed_classes: ["Detected classes", ""],
  enabled_by_default: ["Tracking on by default", ""], tracker: ["Tracker", ""], track_high_thresh: ["High threshold", "Confidence for first-association"], track_low_thresh: ["Low threshold", "Confidence for second-association"],
  new_track_thresh: ["New-track threshold", "Confidence to start a track"], track_buffer: ["Track buffer", "Processed frames a lost track survives"], match_thresh: ["Match threshold", "IoU matching strictness"],
  fuse_score: ["Fuse score", ""], duplicate_iou: ["Duplicate IoU", "Drops near-identical boxes of different classes"], history_length: ["Trail length", "Points kept per track"],
  enter_frames: ["Enter debounce", "Consecutive processed frames inside before ENTER"], exit_frames: ["Exit debounce", "Consecutive processed frames outside before EXIT"], max_zones_per_video: ["Max zones per video", ""], max_stored_zone_events: ["Stored zone events", "Per analysis (results file keeps all)"],
  margin_px: ["Side margin (px)", "Distance from the line that confirms a side"], highlight_frames: ["Highlight frames", "How long a crossing stays highlighted"], max_lines_per_video: ["Max lines per video", ""], max_stored_line_events: ["Stored line events", "Per analysis (results file keeps all)"],
  max_upload_size_mb: ["Max upload size (MB)", ""], database: ["Database engine", ""], cors_origins: ["Allowed web origins", ""], name: ["Application", ""], version: ["Version", ""], log_format: ["Log format", ""],
};
const fmt = (v) => (Array.isArray(v) ? v.join(", ") : typeof v === "boolean" ? (v ? "Yes" : "No") : String(v));
const SECTIONS = [
  { value: "analysis", label: "Analysis", icon: ScanSearch, groups: ["analysis"] }, { value: "tracking", label: "Tracking", icon: Route, groups: ["tracking"] },
  { value: "zones", label: "Zones", icon: Layers, groups: ["zones"] }, { value: "lines", label: "Lines", icon: Spline, groups: ["lines"] }, { value: "alerts", label: "Alerts", icon: BellRing, groups: [] }, { value: "system", label: "System", icon: Server, groups: ["app", "system"] },
];

function Readonly({ data, groups }) {
  return (
    <div className="space-y-4">
      <Notice tone="info">Read-only. These server defaults come from environment variables (<code>.env</code>) and change on restart. Per-analysis overrides (confidence, IoU, image size, frame skip, tracking on/off) are set in the Video Analysis panel.</Notice>
      <dl className="grid gap-x-8 gap-y-4 sm:grid-cols-2" data-testid="settings-values">
        {groups.flatMap((g) => Object.entries(data[g] || {}).map(([k, v]) => (
          <div key={`${g}-${k}`} className="border-b border-line pb-3"><dt className="text-xs uppercase tracking-wide text-muted">{LABELS[k]?.[0] || k}</dt><dd className="mt-0.5 font-medium text-fg tabular">{fmt(v)}</dd>
            {LABELS[k]?.[1] && <p className="text-xs text-muted">{LABELS[k][1]}</p>}</div>)))}
      </dl>
    </div>
  );
}

const ALERT_LABELS = { min_severity: ["Minimum severity", "Events below this severity never become alerts"], max_incident_alerts: ["Max alerts per incident", ""] };

/** Alert rules (read-only, from the server) and the opt-in browser notifications. */
function AlertsSettings({ data }) {
  const { notifications: n } = useAlerts();
  const cfg = data.alerts || {};
  const status = !n.supported ? "This browser does not support notifications." : n.permission === "denied" ? "Notifications are blocked in your browser settings." : n.enabled ? "On: a notification appears when polling finds new alerts." : "Off.";
  return (
    <div className="space-y-6" data-testid="alerts-settings">
      <Notice tone="info">Severity is assigned by fixed rules and is a review label, not a threat assessment. CRITICAL exists in the system but no rule assigns it automatically.</Notice>
      <section aria-labelledby="rules-h"><h3 id="rules-h" className="mb-2 text-sm text-fg">Alert rules</h3>
        <div className="overflow-x-auto"><table className="data-table" data-testid="alert-rules"><thead><tr><th>Analysis event</th><th>Alert type</th><th>Severity</th><th>Meaning</th></tr></thead>
          <tbody>{(cfg.rules || []).map((r) => <tr key={r.id}><td className="whitespace-nowrap">{r.event.replace("_", " ")}</td><td>{r.title}</td><td><SeverityBadge severity={r.severity} /></td><td className="text-muted">{r.summary}</td></tr>)}</tbody></table></div></section>
      <dl className="grid gap-x-8 gap-y-4 sm:grid-cols-2">
        {Object.entries(cfg).filter(([k]) => k !== "rules").map(([k, v]) => <div key={k} className="border-b border-line pb-3"><dt className="text-xs uppercase tracking-wide text-muted">{ALERT_LABELS[k]?.[0] || k}</dt><dd className="mt-0.5 font-medium text-fg tabular">{fmt(v)}</dd>{ALERT_LABELS[k]?.[1] && <p className="text-xs text-muted">{ALERT_LABELS[k][1]}</p>}</div>)}
      </dl>
      <section aria-labelledby="notif-h"><h3 id="notif-h" className="mb-2 text-sm text-fg">Browser notifications</h3>
        <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={n.enabled} disabled={!n.supported || n.permission === "denied"} onChange={(e) => n.setEnabled(e.target.checked)} />Notify me when new alerts are generated</label>
        <p className="mt-1 text-xs text-muted" data-testid="notification-status">{status} The app checks for new alerts every 10 seconds while it is open; there is no background service and no live camera feed.</p></section>
    </div>
  );
}

export default function SettingsPage() {
  const [tab, setTab] = useState("appearance");
  const [state, setState] = useState({ loading: true, data: null, error: null });
  const load = () => api.systemSettings().then((data) => setState({ loading: false, data, error: null })).catch((e) => setState({ loading: false, data: null, error: e.message }));
  useEffect(() => { load(); }, []);
  const section = SECTIONS.find((s) => s.value === tab);

  return (
    <div>
      <PageHeader icon={SettingsIcon} title="Settings" description="Appearance and the active server configuration." />
      <Segmented label="Settings sections" className="mb-4 max-w-full overflow-x-auto" value={tab} onChange={setTab} options={[{ value: "appearance", label: "Appearance" }, ...SECTIONS.map((s) => ({ value: s.value, label: s.label }))]} />
      <Card className="p-5">
        {tab === "appearance" ? <Appearance /> : state.loading ? <LoadingBlock lines={5} /> : state.error ? <ErrorState message={state.error} onRetry={load} /> : (
          tab === "alerts" ? <><CardHeader className="mb-4" icon={section.icon} title="Alerts & notifications" /><AlertsSettings data={state.data} /></> :
          <><CardHeader className="mb-4" icon={section.icon} title={section.label} subtitle={tab === "system" ? "Non-sensitive runtime information (no secrets, paths or credentials)" : undefined} />
            <Readonly data={state.data} groups={section.groups} /></>)}
      </Card>
    </div>
  );
}
