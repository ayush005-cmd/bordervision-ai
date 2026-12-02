import { useEffect, useRef, useState } from "react";
import { VideoOff } from "lucide-react";
import { api } from "../../services/api";
import { useAuth } from "../../hooks/useAuth";

/** The newest processed frame of a camera, refreshed by polling. The next frame is loaded off-screen and swapped in when it
 *  arrives, so the picture never flickers; a failed request shows the placeholder and retries on the next tick. */
export default function LiveFrame({ cameraId, active: wanted, intervalMs = 800, className = "", label }) {
  const allowed = useAuth().can("media.view");        // demo viewers never request frames
  const active = wanted && allowed;
  const [src, setSrc] = useState(null);
  const [failed, setFailed] = useState(false);
  const tick = useRef(0);
  useEffect(() => {
    if (!active) { setSrc(null); setFailed(false); return undefined; }
    let stopped = false;
    let pending = false;
    const load = () => {
      if (pending || stopped) return;
      pending = true;
      const url = api.cameraFrameUrl(cameraId, ++tick.current);
      const img = new Image();
      img.onload = () => { pending = false; if (!stopped) { setSrc(url); setFailed(false); } };
      img.onerror = () => { pending = false; if (!stopped) setFailed(true); };
      img.src = url;
    };
    load();
    const t = setInterval(load, intervalMs);
    return () => { stopped = true; clearInterval(t); };
  }, [cameraId, active, intervalMs]);
  if (!active || !src || failed) {
    return (
      <div className={`flex items-center justify-center bg-black text-muted ${className}`} role="img" aria-label={label ? `${label}: no live frame` : "No live frame"}>
        <div className="flex flex-col items-center gap-1 text-xs"><VideoOff className="h-5 w-5" aria-hidden="true" />{!allowed ? "Live video is not available for your role" : active ? "Waiting for a frame" : "Not running"}</div>
      </div>
    );
  }
  return <img src={src} alt={label ? `Live view of ${label}` : "Live view"} className={`block bg-black object-contain ${className}`} draggable="false" />;
}
