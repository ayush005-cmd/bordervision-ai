import { useEffect, useState } from "react";
import { Link2 } from "lucide-react";
import { api } from "../../services/api";
import { ErrorState, LoadingBlock, Notice } from "../ui";
import { SeverityBadge } from "../alerts/AlertBadges";
import { typeLabel } from "../../utils/alerts";
import { formatDateTime } from "../../utils/format";

/** Possible related events on cameras the operator linked. This is correlation by time, class and configured link only:
 *  it does not say the same individual or vehicle appeared on both cameras. */
export default function RelatedActivity({ alertId }) {
  const [state, setState] = useState({ data: null, error: null, loading: true });
  useEffect(() => {
    let off = false;
    setState({ data: null, error: null, loading: true });
    api.relatedForAlert(alertId).then((data) => !off && setState({ data, error: null, loading: false })).catch((e) => !off && setState({ data: null, error: e.message, loading: false }));
    return () => { off = true; };
  }, [alertId]);
  if (state.loading) return <LoadingBlock lines={2} />;
  if (state.error) return <ErrorState message={state.error} />;
  const { related, note, disclaimer } = state.data;
  return (
    <div data-testid="related-activity">
      {!related.length ? <p className="text-sm text-muted">{note || "No possible related events were found on linked cameras within the time window."}</p> : (
        <ul className="divide-y divide-line">
          {related.map((r) => (
            <li key={r.alert.id} className="py-2 text-sm">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-medium text-fg"><Link2 className="mr-1 inline h-3.5 w-3.5 text-muted" aria-hidden="true" />Possible Related Event · {r.alert.camera_name}</span>
                <SeverityBadge severity={r.alert.severity} />
              </div>
              <p className="text-xs text-muted">{typeLabel(r.alert.alert_type)} · {r.alert.class_name} · {formatDateTime(r.alert.created_at)} · {Math.abs(r.gap_s)}s {r.gap_s >= 0 ? "after" : "before"} this alert</p>
              <ul className="mt-1 list-disc pl-5 text-xs text-muted">{r.basis.map((b) => <li key={b}>{b}</li>)}</ul>
            </li>))}
        </ul>)}
      <Notice tone="info" className="mt-3">{disclaimer}</Notice>
    </div>
  );
}
