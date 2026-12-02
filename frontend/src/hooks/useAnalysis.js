import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../services/api";

const ACTIVE_STATUSES = new Set(["queued", "running", "stopping"]);
const POLL_MS = 1000;

export function useAnalysis(videoId) {
  const [analysis, setAnalysis] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [actionError, setActionError] = useState(null);
  const pollRef = useRef(null);

  const clearPoll = () => {
    if (pollRef.current) {
      clearInterval(pollRef.current);
      pollRef.current = null;
    }
  };

  const pollOnce = useCallback(async (id) => {
    try {
      const data = await api.getAnalysis(id);
      setAnalysis(data);
      if (!ACTIVE_STATUSES.has(data.status)) clearPoll();
    } catch (e) {
      setError(e.message);
      clearPoll();
    }
  }, []);

  const startPolling = useCallback(
    (id) => {
      clearPoll();
      pollRef.current = setInterval(() => pollOnce(id), POLL_MS);
    },
    [pollOnce]
  );

  // Load the most recent analysis for this video (if any) whenever the
  // selected video changes, and resume polling if it is still active.
  useEffect(() => {
    let cancelled = false;
    clearPoll();
    setAnalysis(null);
    setError(null);
    setActionError(null);
    if (!videoId) {
      setLoading(false);
      return;
    }
    setLoading(true);
    api
      .listAnalyses(videoId)
      .then((list) => {
        if (cancelled) return;
        const latest = list[0] || null;
        setAnalysis(latest);
        if (latest && ACTIVE_STATUSES.has(latest.status)) startPolling(latest.id);
      })
      .catch((e) => !cancelled && setError(e.message))
      .finally(() => !cancelled && setLoading(false));
    return () => {
      cancelled = true;
      clearPoll();
    };
  }, [videoId, startPolling]);

  useEffect(() => clearPoll, []); // stop polling on unmount

  async function start(params) {
    setActionError(null);
    try {
      const created = await api.startAnalysis(videoId, params);
      setAnalysis(created);
      startPolling(created.id);
    } catch (e) {
      setActionError(e.message);
    }
  }

  async function stop() {
    if (!analysis) return;
    setActionError(null);
    try {
      const updated = await api.stopAnalysis(analysis.id);
      setAnalysis(updated);
    } catch (e) {
      setActionError(e.message);
    }
  }

  const isActive = !!analysis && ACTIVE_STATUSES.has(analysis.status);
  return { analysis, loading, error, actionError, isActive, start, stop };
}
