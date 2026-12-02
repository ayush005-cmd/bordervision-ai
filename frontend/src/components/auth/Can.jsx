import { useAuth } from "../../hooks/useAuth";

/** Renders its children only when the signed-in role holds `permission` (UI convenience; the server enforces it). */
export default function Can({ permission, fallback = null, children }) {
  return useAuth().can(permission) ? children : fallback;
}

/** Shown in place of media (frames, video, evidence) a role may not view. */
export function NoMedia({ className = "", label = "Not available for your role" }) {
  return (
    <div className={`flex items-center justify-center rounded-md border border-dashed p-4 text-center text-xs text-muted ${className}`} role="note" data-testid="no-media">
      {label}
    </div>
  );
}
