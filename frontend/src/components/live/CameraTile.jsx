import { Activity, BellRing, Users } from "lucide-react";
import { cx } from "../ui";
import { CameraStatusBadge, fmtFps, locationLabel } from "../cameras/CameraBadges";
import LiveFrame from "./LiveFrame";
import { timeAgo } from "../../utils/format";

/** One camera in the monitoring grid. Everything shown is that camera's own runtime state. */
export default function CameraTile({ camera, selected, onSelect, compact = false }) {
  const r = camera.runtime;
  const last = r?.recent_events?.[0];
  return (
    <button type="button" onClick={() => onSelect(camera.id)} aria-pressed={selected} aria-label={`Open ${camera.name}`} data-testid="camera-tile" data-camera={camera.name} data-status={camera.status}
      className={cx("group overflow-hidden rounded-lg border bg-surface text-left transition focus-visible:outline focus-visible:outline-2 focus-visible:outline-primary", selected ? "border-primary ring-1 ring-primary/50" : "border-line hover:border-line-strong")}>
      <div className="relative">
        <LiveFrame cameraId={camera.id} active={camera.running} label={camera.name} className={cx("aspect-video w-full", compact && "max-h-48")} />
        <div className="absolute inset-x-0 top-0 flex items-start justify-between gap-2 bg-gradient-to-b from-black/70 to-transparent p-2">
          <div className="min-w-0"><p className="truncate text-sm font-semibold text-white">{camera.name}</p><p className="truncate text-xs text-white/75">{locationLabel(camera) || "No location"}</p></div>
          <CameraStatusBadge status={camera.status} />
        </div>
        {last && (
          <span className="absolute bottom-2 left-2 inline-flex max-w-[90%] items-center gap-1 rounded bg-black/70 px-2 py-0.5 text-xs text-white" data-testid="tile-recent-event">
            <BellRing className="h-3 w-3" aria-hidden="true" /><span className="truncate">{String(last.kind).replace("_", " ")} · {last.class_name} · {timeAgo(last.at)}</span>
          </span>)}
      </div>
      <dl className="grid grid-cols-3 gap-2 px-3 py-2 text-xs">
        <div><dt className="flex items-center gap-1 text-muted"><Activity className="h-3 w-3" aria-hidden="true" />FPS</dt><dd className="tabular text-fg">{r ? fmtFps(r.processing_fps) : "—"}</dd></div>
        <div><dt className="flex items-center gap-1 text-muted"><Users className="h-3 w-3" aria-hidden="true" />Tracks</dt><dd className="tabular text-fg">{r ? r.active_tracks : "—"}</dd></div>
        <div><dt className="flex items-center gap-1 text-muted"><BellRing className="h-3 w-3" aria-hidden="true" />Alerts</dt><dd className="tabular text-fg">{r ? r.alerts : "—"}</dd></div>
      </dl>
    </button>
  );
}
