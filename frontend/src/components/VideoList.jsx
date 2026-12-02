import { FileVideo, Trash2 } from "lucide-react";
import { formatBytes, formatDuration } from "../utils/format";
import { cx } from "./ui";

export default function VideoList({ videos, selectedId, onSelect, onDelete }) {
  if (videos.length === 0) {
    return (
      <p className="rounded-lg border border-dashed border-line-strong p-6 text-center text-sm text-muted">
        No videos yet. Upload one to get started.
      </p>
    );
  }
  return (
    <ul className="card divide-y divide-line overflow-hidden" data-testid="video-list">
      {videos.map((v) => (
        <li
          key={v.id}
          aria-current={v.id === selectedId ? "true" : undefined}
          className={cx(
            "flex items-center justify-between gap-3 border-l-2 px-4 py-3 transition",
            v.id === selectedId ? "border-primary bg-primary/10" : "border-transparent hover:bg-[var(--row-hover)]"
          )}
        >
          <button type="button" onClick={() => onSelect(v.id)} className="flex min-w-0 flex-1 items-center gap-3 text-left">
            <FileVideo className={cx("h-5 w-5 shrink-0", v.id === selectedId ? "text-primary" : "text-muted")} aria-hidden="true" />
            <span className="min-w-0">
              <span className="block truncate text-sm font-medium text-fg">{v.original_name}</span>
              <span className="block text-xs text-muted">
                {v.width}×{v.height} · {formatDuration(v.duration_s)} · {formatBytes(v.size_bytes)}
              </span>
            </span>
          </button>
          {onDelete && (
            <button type="button" aria-label={`Delete ${v.original_name}`} onClick={() => onDelete(v)} className="btn btn-ghost !p-1.5 text-muted hover:!text-danger">
              <Trash2 className="h-4 w-4" />
            </button>
          )}
        </li>
      ))}
    </ul>
  );
}
