import { AlertOctagon, CircleDot, Loader2, PauseCircle, WifiOff } from "lucide-react";
import { Badge } from "../ui";

/** Camera connection states. Each has an icon AND a word, so state never depends on colour alone. */
export const CAMERA_STATUS = {
  online: { label: "Online", tone: "success", icon: CircleDot },
  connecting: { label: "Connecting", tone: "info", icon: Loader2 },
  offline: { label: "Offline", tone: "neutral", icon: WifiOff },
  error: { label: "Error", tone: "danger", icon: AlertOctagon },
  disabled: { label: "Disabled", tone: "warning", icon: PauseCircle },
};
export const SOURCE_LABEL = { rtsp: "RTSP", http: "HTTP (MJPEG)", webcam: "Webcam", video_file: "Simulated (video file)" };

export function CameraStatusBadge({ status }) {
  const m = CAMERA_STATUS[status] || CAMERA_STATUS.offline;
  return <Badge tone={m.tone} icon={m.icon} data-status={status}>{m.label}</Badge>;
}

/** "North gate · Main · Gate A · Floor 1" from the metadata that is filled in. */
export function locationLabel(c) {
  return [c.location, c.building, c.gate, c.floor ? `Floor ${c.floor}` : ""].filter(Boolean).join(" · ");
}

export const fmtFps = (v) => (v === null || v === undefined ? "—" : Number(v).toFixed(1));
