import { useEffect, useState } from "react";
import { api } from "../services/api";

// Polls /api/health so the header always shows whether the backend is alive.
export function useHealth(intervalMs = 10000) {
  const [state, setState] = useState({ loading: true, data: null, error: null });

  useEffect(() => {
    let cancelled = false;
    const check = async () => {
      try {
        const data = await api.health();
        if (!cancelled) setState({ loading: false, data, error: null });
      } catch (e) {
        if (!cancelled) setState({ loading: false, data: null, error: e.message });
      }
    };
    check();
    const id = setInterval(check, intervalMs);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [intervalMs]);

  return state;
}
