import { Badge } from "../ui";
import { ALERT_STATUS, INCIDENT_STATUS, SEVERITY } from "../../utils/alerts";

/** Icon + text + tinted badge: readable without colour (High Contrast, colour-blind users). */
export function SeverityBadge({ severity }) {
  const m = SEVERITY[severity] || SEVERITY.normal;
  return <Badge tone={m.tone} icon={m.icon} data-severity={severity} title={`Severity: ${m.label} (rule-based, not a threat score)`}>{m.label}</Badge>;
}

export function AlertStatusBadge({ status }) {
  const m = ALERT_STATUS[status] || { label: status, tone: "neutral" };
  return <Badge tone={m.tone} data-status={status}>{m.label}</Badge>;
}

export function IncidentStatusBadge({ status }) {
  const m = INCIDENT_STATUS[status] || { label: status, tone: "neutral" };
  return <Badge tone={m.tone} data-status={status}>{m.label}</Badge>;
}
