import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../services/api";

/** Cameras plus live status, polled while the page is mounted (no websocket: every number comes from a real request). */
export function useCameras(pollMs = 2000) {
  const [state, setState] = useState({ cameras: [], status: null, loading: true, error: null });
  const alive = useRef(true);
  const refresh = useCallback(async () => {
    try {
      const [cameras, status] = await Promise.all([api.listCameras(), api.liveStatus()]);
      if (!Array.isArray(cameras) || !status || typeof status.cameras !== "object" || Array.isArray(status)) throw new Error("Unexpected response from the camera API.");
      if (alive.current) setState({ cameras, status, loading: false, error: null });
    } catch (e) {
      if (alive.current) setState((s) => ({ ...s, loading: false, error: e.message }));
    }
  }, []);
  useEffect(() => {
    alive.current = true;
    refresh();
    if (!pollMs) return () => { alive.current = false; };
    const t = setInterval(refresh, pollMs);
    return () => { alive.current = false; clearInterval(t); };
  }, [refresh, pollMs]);
  return { ...state, refresh };
}
