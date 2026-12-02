import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState } from "react";
import { api } from "../services/api";

const AlertsContext = createContext(null);
const EMPTY = { summary: null, loading: false, error: null, refresh: () => {}, notifications: { supported: false, enabled: false, permission: "unsupported", setEnabled: () => {} } };
const NOTIFY_KEY = "bordervision.notifications.v1";
const POLL_MS = 10000;

const read = () => { try { return localStorage.getItem(NOTIFY_KEY) === "1"; } catch { return false; } };
const write = (v) => { try { localStorage.setItem(NOTIFY_KEY, v ? "1" : "0"); } catch { /* storage unavailable */ } };
const supported = () => typeof window !== "undefined" && "Notification" in window;

/** Alert counts for the whole app (nav badge, dashboard, Alert Center). Real polling, no push/websocket.
 *  Browser notifications are opt-in and only fire when polling observes MORE new alerts than before. */
export function AlertsProvider({ children }) {
  const [state, setState] = useState({ summary: null, loading: true, error: null });
  const [enabled, setEnabledState] = useState(read);
  const [permission, setPermission] = useState(() => (supported() ? Notification.permission : "unsupported"));
  const lastNew = useRef(null);
  const enabledRef = useRef(enabled);
  enabledRef.current = enabled;

  const refresh = useCallback(async () => {
    try {
      const summary = await api.alertSummary();
      if (!summary || typeof summary.active !== "number") throw new Error("Unexpected alert summary response.");
      setState({ summary, loading: false, error: null });
      const prev = lastNew.current;
      lastNew.current = summary.new;
      if (prev !== null && summary.new > prev && enabledRef.current && supported() && Notification.permission === "granted") {
        const n = summary.new - prev;
        // eslint-disable-next-line no-new
        new Notification("Alert generated", { body: `${n} new alert${n === 1 ? "" : "s"} from video analysis. Open the Alert Center to review.`, tag: "bordervision-alerts" });
      }
    } catch (e) {
      setState((s) => ({ ...s, loading: false, error: e.message }));
    }
  }, []);

  useEffect(() => {
    refresh();
    const id = setInterval(refresh, POLL_MS);
    return () => clearInterval(id);
  }, [refresh]);

  const setEnabled = useCallback(async (on) => {
    if (on && supported() && Notification.permission === "default") {
      try { setPermission(await Notification.requestPermission()); } catch { /* ignore */ }
    }
    const ok = !on || (supported() && Notification.permission === "granted");
    setEnabledState(on && ok);
    write(on && ok);
    if (supported()) setPermission(Notification.permission);
  }, []);

  const value = useMemo(() => ({ ...state, refresh, notifications: { supported: supported(), enabled, permission, setEnabled } }), [state, refresh, enabled, permission, setEnabled]);
  return <AlertsContext.Provider value={value}>{children}</AlertsContext.Provider>;
}

export function useAlerts() {
  return useContext(AlertsContext) || EMPTY;
}
