import { useCallback, useEffect, useState } from "react";
import { Film, MousePointerClick } from "lucide-react";
import { api } from "../services/api";
import UploadPanel from "../components/UploadPanel";
import Can from "../components/auth/Can";
import { useAuth } from "../hooks/useAuth";
import VideoList from "../components/VideoList";
import VideoPlayer from "../components/VideoPlayer";
import { EmptyState, ErrorState, LoadingBlock, PageHeader, useToast } from "../components/ui";

export default function VideoAnalysisPage() {
  const { can } = useAuth();
  const [limits, setLimits] = useState(null);
  const [videos, setVideos] = useState([]);
  // /analysis?video=ID (from the Cameras page) preselects a video.
  const [selectedId, setSelectedId] = useState(() => {
    const n = Number(new URLSearchParams(window.location.search).get("video"));
    return Number.isInteger(n) && n > 0 ? n : null;
  });
  const toast = useToast();
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const load = useCallback(async () => {
    try {
      const [lim, vids] = await Promise.all([api.uploadLimits(), api.listVideos()]);
      setLimits(lim);
      setVideos(vids);
      setError(null);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  function handleUploaded(video) {
    setVideos((prev) => [video, ...prev]);
    setSelectedId(video.id);
    toast.success(`Uploaded ${video.original_name}.`);
  }

  async function handleDelete(video) {
    if (!window.confirm(`Delete "${video.original_name}"? This cannot be undone.`)) return;
    try {
      await api.deleteVideo(video.id);
      setVideos((prev) => prev.filter((v) => v.id !== video.id));
      if (selectedId === video.id) setSelectedId(null);
      toast.info(`Deleted ${video.original_name}.`);
    } catch (e) {
      setError(e.message);
    }
  }

  const selected = videos.find((v) => v.id === selectedId) || null;

  return (
    <div>
      <PageHeader
        icon={Film}
        title="Video Analysis"
        description="Upload a CCTV-style video, define zones and lines, run detection and tracking, and review the results."
      />

      {error && <ErrorState message={error} onRetry={load} className="mb-4" />}

      <div className="grid gap-4 2xl:grid-cols-[19rem_minmax(0,1fr)]">
        <div className="grid min-w-0 content-start gap-4 md:grid-cols-2 2xl:grid-cols-1">
          <Can permission="video.manage"><UploadPanel limits={limits} onUploaded={handleUploaded} /></Can>
          <section>
            <h3 className="mb-2 text-sm text-fg">Uploaded videos</h3>
            {loading ? (
              <LoadingBlock label="Loading videos…" lines={3} />
            ) : (
              <VideoList videos={videos} selectedId={selectedId} onSelect={setSelectedId} onDelete={can("video.manage") ? handleDelete : undefined} />
            )}
          </section>
        </div>
        <div className="min-w-0">
          {selected ? (
            <VideoPlayer video={selected} />
          ) : (
            <EmptyState icon={MousePointerClick} title="Select or upload a video to preview it." className="h-72 bg-[var(--card-bg)]">
              The workspace shows the video, its zones and lines, and the analysis results.
            </EmptyState>
          )}
        </div>
      </div>
    </div>
  );
}
