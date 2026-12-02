import { useCallback, useEffect, useState } from "react";
import { api } from "../services/api";

/** Server-computed analytics for the current filters. Re-fetches when the filters change; a stale response from an
 *  earlier filter set is ignored, so the charts never show numbers for filters that are no longer selected. */
export function useAnalytics(params) {
  const key = JSON.stringify(params);
  const [state, setState] = useState({ data: null, loading: true, error: null });
  const [tick, setTick] = useState(0);
  useEffect(() => {
    let off = false;
    setState((s) => ({ ...s, loading: true, error: null }));
    Promise.resolve().then(() => api.analytics(JSON.parse(key)))
      .then((data) => !off && setState({ data, loading: false, error: null }))
      .catch((e) => !off && setState({ data: null, loading: false, error: e.message }));
    return () => { off = true; };
  }, [key, tick]);
  const refresh = useCallback(() => setTick((t) => t + 1), []);
  return { ...state, refresh };
}
