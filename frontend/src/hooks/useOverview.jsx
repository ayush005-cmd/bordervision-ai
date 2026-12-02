import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { api } from "../services/api";

export const ACTIVE = new Set(["queued", "running", "stopping"]);
const OverviewContext = createContext(null);
const EMPTY = { videos: [], analyses: [], loading: false, error: null, refresh: () => {} };

/** Videos + analyses of the whole system, shared by the dashboard, events, analytics and sources pages.
 *  Polls quickly only while an analysis is active. Non-array responses are treated as "no data". */
export function OverviewProvider({ children }) {
  const [state, setState] = useState({ videos: [], analyses: [], loading: true, error: null });

  const refresh = useCallback(async () => {
    try {
      const [videos, analyses] = await Promise.all([api.listVideos(), api.listAllAnalyses()]);
      setState({ videos: Array.isArray(videos) ? videos : [], analyses: Array.isArray(analyses) ? analyses : [], loading: false, error: null });
    } catch (e) {
      setState((s) => ({ ...s, loading: false, error: e.message }));
    }
  }, []);

  const anyActive = state.analyses.some((a) => ACTIVE.has(a.status));
  useEffect(() => {
    refresh();
  }, [refresh]);
  useEffect(() => {
    const id = setInterval(refresh, anyActive ? 3000 : 30000);
    return () => clearInterval(id);
  }, [refresh, anyActive]);

  const value = useMemo(() => ({ ...state, refresh }), [state, refresh]);
  return <OverviewContext.Provider value={value}>{children}</OverviewContext.Provider>;
}

export function useOverview() {
  return useContext(OverviewContext) || EMPTY;
}
