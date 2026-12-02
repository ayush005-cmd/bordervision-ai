import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Camera, Clock, FileVideo, Layers, Radio, Spline, Upload } from "lucide-react";
import { api } from "../services/api";
import { useOverview } from "../hooks/useOverview";
import { Badge, Card, EmptyState, ErrorState, LoadingBlock, Notice, PageHeader, StatusPill } from "../components/ui";
import { formatBytes, formatDateTime, formatDuration, timeAgo } from "../utils/format";

/** Zone/line counts per video, fetched through the existing per-video endpoints. */
function useSetup(videos) {
  const [setup, setSetup] = useState({});
  const key = videos.map((v) => v.id).join(",");
  useEffect(() => {
    let cancelled = false;
    Promise.all(videos.map(async (v) => {
      try {
        const [zones, lines] = await Promise.all([api.listZones(v.id), api.listLines(v.id)]);
        return [v.id, { zones: Array.isArray(zones) ? zones : [], lines: Array.isArray(lines) ? lines : [] }];
      } catch {
        return [v.id, null];
      }
    })).then((rows) => !cancelled && setSetup(Object.fromEntries(rows)));
    return () => { cancelled = true; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  return setup;
}

export default function CamerasPage() {
  const { videos, analyses, loading, error, refresh } = useOverview();
  const setup = useSetup(videos);
  const latest = (id) => analyses.find((a) => a.video_id === id) || null;
  const lastDone = (id) => analyses.find((a) => a.video_id === id && a.finished_at);

  return (
    <div>
      <PageHeader icon={Camera} title="Video Sources" description="Uploaded recordings that can be analysed. Live cameras are managed under Cameras." actions={<Link to="/analysis" className="btn btn-primary"><Upload className="h-4 w-4" /> Upload / analyse</Link>} />
      {error && <ErrorState message={error} onRetry={refresh} className="mb-4" />}
      <Notice tone="info" className="mb-4">
        This page lists uploaded recordings. For RTSP / IP cameras, webcams and live monitoring, open <Link to="/cameras" className="underline">Cameras</Link>.
      </Notice>
      {loading ? <LoadingBlock lines={5} /> : !videos.length ? (
        <EmptyState icon={FileVideo} title="No video sources yet" action={<Link to="/analysis" className="btn btn-primary">Upload a video</Link>}>Upload a CCTV-style recording to create the first source.</EmptyState>
      ) : (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3" data-testid="source-grid">
          {videos.map((v) => {
            const a = latest(v.id); const d = lastDone(v.id); const s = setup[v.id];
            return (
              <Card key={v.id} hover className="flex flex-col p-5" data-testid="source-card">
                <div className="flex items-start justify-between gap-3">
                  <div className="flex min-w-0 items-center gap-3">
                    <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg bg-primary/12 text-primary"><FileVideo className="h-5 w-5" /></span>
                    <div className="min-w-0"><h3 className="truncate text-sm text-fg" title={v.original_name}>{v.original_name}</h3><p className="text-xs text-muted">File upload · added {timeAgo(v.created_at)}</p></div>
                  </div>
                  {a ? <StatusPill status={a.status} /> : <Badge>not analysed</Badge>}
                </div>
                <dl className="mt-4 grid grid-cols-3 gap-3 text-sm">
                  {[["Resolution", `${v.width}×${v.height}`], ["Duration", formatDuration(v.duration_s)], ["Frame rate", `${v.fps} fps`]].map(([k, x]) => <div key={k}><dt className="text-xs text-muted">{k}</dt><dd className="font-medium text-fg">{x}</dd></div>)}
                </dl>
                <div className="mt-3 flex flex-wrap items-center gap-2 text-xs">
                  <Badge tone="warning" icon={Layers}>{s ? s.zones.length : "…"} zone{s?.zones.length === 1 ? "" : "s"}</Badge>
                  <Badge tone="info" icon={Spline}>{s ? s.lines.length : "…"} line{s?.lines.length === 1 ? "" : "s"}</Badge>
                  <span className="text-muted">{formatBytes(v.size_bytes)}</span>
                </div>
                <div className="mt-3 flex items-center gap-1.5 text-xs text-muted"><Clock className="h-3.5 w-3.5" aria-hidden="true" />
                  {d ? <span title={formatDateTime(d.finished_at)}>Last analysed {timeAgo(d.finished_at)}</span> : <span>Never analysed</span>}</div>
                <div className="mt-4 flex-1" />
                <Link to={`/analysis?video=${v.id}`} className="btn btn-outline btn-sm self-start">Open in Video Analysis</Link>
              </Card>);
          })}
          <Card className="flex flex-col items-center justify-center border-dashed p-5 text-center" data-testid="live-cameras-card">
            <Radio className="h-6 w-6 text-muted" aria-hidden="true" />
            <p className="mt-2 text-sm font-medium text-fg">Live cameras</p>
            <p className="mt-1 text-xs text-muted">RTSP, HTTP and webcam sources are registered and controlled on the Cameras page.</p>
            <Link to="/cameras" className="btn btn-outline btn-sm mt-3">Manage cameras</Link>
          </Card>
        </div>)}
    </div>
  );
}
