import { useState } from "react";
import { Crosshair, Gauge, Layers, Route } from "lucide-react";
import { api } from "../services/api";
import { useAuth } from "../hooks/useAuth";
import { NoMedia } from "./auth/Can";
import { useAnalysis } from "../hooks/useAnalysis";
import { formatBytes, formatDuration } from "../utils/format";
import AnalysisPanel from "./AnalysisPanel";
import LineEditor from "./LineEditor";
import ZoneEditor from "./ZoneEditor";
import { Badge, Card, Segmented, StatusPill } from "./ui";

/** Analysis workspace for one video: the player (source / annotated output) with a live status strip and
 *  the zone + line editors on the left; the sectioned analysis panel on the right (below on narrow screens). */
export default function VideoPlayer({ video }) {
  const { can } = useAuth();
  const [failed, setFailed] = useState(false);
  const [view, setView] = useState("source");
  const state = useAnalysis(video.id);
  const { analysis } = state;
  const hasOutput = !!analysis?.has_output;
  const showOutput = view === "output" && hasOutput;

  return (
    <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_24rem] 2xl:grid-cols-[minmax(0,1fr)_28rem]" data-testid="workspace">
      <div className="min-w-0 space-y-4">
        <Card className="p-5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="min-w-0 truncate text-sm text-fg" title={video.original_name}>{video.original_name}</h3>
            <Segmented
              label="Video view"
              value={showOutput ? "output" : "source"}
              onChange={setView}
              options={[{ value: "source", label: "Source video" }, ...(hasOutput ? [{ value: "output", label: "Annotated output" }] : [])]}
            />
          </div>

          {/* live status strip */}
          <div className="mt-3 flex flex-wrap items-center gap-2 text-xs" data-testid="status-strip">
            {analysis ? <StatusPill status={analysis.status} /> : <Badge>not analysed</Badge>}
            {analysis && <Badge tone={analysis.tracking_enabled ? "primary" : "neutral"} icon={Route}>{analysis.tracking_enabled ? "Tracking on" : "Tracking off"}</Badge>}
            {analysis && <Badge tone={analysis.zone_monitoring ? "warning" : "neutral"} icon={Layers}>{analysis.zone_monitoring ? `${analysis.zones_used.length} zone${analysis.zones_used.length === 1 ? "" : "s"} monitored` : "No zones"}</Badge>}
            {analysis && <Badge tone={analysis.line_monitoring ? "info" : "neutral"} icon={Crosshair}>{analysis.line_monitoring ? `${analysis.lines_used.length} line${analysis.lines_used.length === 1 ? "" : "s"} monitored` : "No lines"}</Badge>}
            {analysis?.fps != null && <Badge icon={Gauge}>{analysis.fps.toFixed(1)} fps</Badge>}
          </div>

          {/* key resets the error state when a different video is selected */}
          {!can("media.view") ? (
            <NoMedia className="mt-3 aspect-video" label="Video playback is not available for your role." />
          ) : showOutput ? (
            <video key={`out-${analysis.id}`} src={api.analysisOutputUrl(analysis.id)} controls preload="metadata" className="mt-3 aspect-video w-full rounded-lg bg-black" data-testid="output-video" />
          ) : (
            <video
              key={video.id}
              src={api.videoStreamUrl(video.id)}
              controls
              preload="metadata"
              onError={() => setFailed(true)}
              onLoadedData={() => setFailed(false)}
              className="mt-3 aspect-video w-full rounded-lg bg-black"
            />
          )}
          {failed && !showOutput && (
            <p role="alert" className="mt-3 rounded-md bg-warning/10 px-3 py-2 text-sm text-warning">
              Your browser cannot play this file (common with AVI, MOV or MKV files). It was stored
              correctly and can still be analysed. MP4 (H.264) plays in every browser.
            </p>
          )}
          {showOutput && (
            <p className="mt-2 text-xs text-muted">
              Annotated by the server: boxes, <span className="tabular">class #track ID</span>, zone polygons and occupancy, virtual lines with A→B arrows and counts.
              These overlay colours are fixed by the renderer and do not follow the UI theme.
            </p>
          )}

          <dl className="mt-4 grid grid-cols-2 gap-x-6 gap-y-2 text-sm sm:grid-cols-4">
            {[
              ["Resolution", `${video.width}×${video.height}`],
              ["Frame rate", `${video.fps} fps`],
              ["Duration", formatDuration(video.duration_s)],
              ["Size", formatBytes(video.size_bytes)],
            ].map(([k, v]) => (
              <div key={k}>
                <dt className="text-xs text-muted">{k}</dt>
                <dd className="tabular font-medium text-fg">{v}</dd>
              </div>
            ))}
          </dl>
        </Card>

        {can("zone.manage") && <ZoneEditor key={video.id} video={video} />}
        {can("zone.manage") && <LineEditor key={`lines-${video.id}`} video={video} />}
      </div>

      <aside className="min-w-0 xl:sticky xl:top-20 xl:max-h-[calc(100vh-6.5rem)] xl:self-start xl:overflow-y-auto" aria-label="Analysis results">
        <AnalysisPanel key={`analysis-${video.id}`} video={video} state={state} />
      </aside>
    </div>
  );
}
