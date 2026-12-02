import { useHealth } from "../hooks/useHealth";

export default function StatusBadge() {
  const { loading, data, error } = useHealth();

  let tone = "var(--muted)";
  let label = "Checking backend…";
  if (!loading && error) {
    tone = "var(--danger)";
    label = "Backend offline";
  } else if (data?.status === "ok") {
    tone = "var(--success)";
    label = "Backend online";
  } else if (data) {
    tone = "var(--warning)";
    label = "Backend degraded";
  }

  return (
    <div className="flex items-center gap-2 text-sm text-fg2" role="status" title={error || ""}>
      <span className="relative flex h-2.5 w-2.5">
        {data?.status === "ok" && <span className="absolute inline-flex h-full w-full animate-ping rounded-full opacity-40" style={{ background: tone }} />}
        <span className="relative inline-flex h-2.5 w-2.5 rounded-full" style={{ background: tone }} />
      </span>
      <span className="max-sm:sr-only">{label}</span>
    </div>
  );
}
