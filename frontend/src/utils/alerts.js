import { AlertTriangle, Info, OctagonAlert } from "lucide-react";

// Terminology used everywhere in the UI:
//   Analysis event  = something observed in a video (zone entry/exit, line crossing)
//   Alert generated = an analysis event that satisfied a rule
//   Incident        = a group of alerts an operator chose to track together
//   Video timestamp = time inside the analysed video (NOT wall-clock time; nothing here is live CCTV)
// Severity is a rule-based label, not a threat score. It is shown with an icon AND text, never colour alone.
export const SEVERITY = {
  normal: { label: "Normal", tone: "info", icon: Info, rank: 0 },
  warning: { label: "Warning", tone: "warning", icon: AlertTriangle, rank: 1 },
  critical: { label: "Critical", tone: "danger", icon: OctagonAlert, rank: 2 },
};
export const ALERT_STATUS = {
  new: { label: "New", tone: "primary" },
  acknowledged: { label: "Acknowledged", tone: "info" },
  resolved: { label: "Resolved", tone: "success" },
};
export const INCIDENT_STATUS = {
  open: { label: "Open", tone: "primary" },
  acknowledged: { label: "Acknowledged", tone: "info" },
  resolved: { label: "Resolved", tone: "success" },
};
export const ALERT_TYPE_LABEL = {
  restricted_zone_entry: "Restricted zone entry",
  zone_exit: "Zone exit",
  line_crossing: "Line crossing",
};
export const typeLabel = (t) => ALERT_TYPE_LABEL[t] || String(t || "").replace(/_/g, " ");
export const DIRECTION = { a_to_b: "A→B", b_to_a: "B→A" };

/** Mirrors backend event_key(): the identity of one analysis event, used to link an event to its alert. */
export function eventKey(analysisId, kind, sourceId, trackId, frame, direction) {
  if (kind === "line_cross") return `${analysisId}:l:${sourceId}:${trackId}:${direction}:${frame}`;
  return `${analysisId}:z:${sourceId}:${trackId}:${kind === "zone_enter" ? "enter" : "exit"}:${frame}`;
}

export function alertActions(status) {
  return { acknowledge: status === "new", resolve: status === "new" || status === "acknowledged", reopen: status === "resolved" };
}
