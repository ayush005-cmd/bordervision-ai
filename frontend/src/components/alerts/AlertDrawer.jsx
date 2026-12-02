import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { CheckCheck, ExternalLink, FileVideo, History, RotateCcw, ShieldCheck } from "lucide-react";
import { api } from "../../services/api";
import { useAuth } from "../../hooks/useAuth";
import { NoMedia } from "../auth/Can";
import { ALERT_STATUS, DIRECTION, alertActions, typeLabel } from "../../utils/alerts";
import { formatClock, formatDateTime } from "../../utils/format";
import { ErrorState, LoadingBlock, Modal, Notice, useToast } from "../ui";
import { AlertStatusBadge, IncidentStatusBadge, SeverityBadge } from "./AlertBadges";

const Row = ({ label, children }) => (
  <div className="flex items-baseline justify-between gap-3 border-b border-line py-1.5 text-sm last:border-0">
    <dt className="text-muted">{label}</dt>
    <dd className="text-right text-fg">{children}</dd>
  </div>
);
const Group = ({ title, children }) => (
  <section className="mt-4 first:mt-0">
    <h4 className="label-font mb-1 text-xs font-semibold uppercase tracking-wide text-muted">{title}</h4>
    <dl>{children}</dl>
  </section>
);

/** Side drawer with everything known about one alert: the analysis event, its evidence and the lifecycle. */
export default function AlertDrawer({ alertId, onClose, onChanged }) {
  const auth = useAuth();
  const mayAct = auth.can("alert.act"), mayViewMedia = auth.can("media.view");
  const [state, setState] = useState({ alert: null, loading: true, error: null });
  const [busy, setBusy] = useState(false);
  const [snapshotFailed, setSnapshotFailed] = useState(false);
  const toast = useToast();

  const load = useCallback(async () => {
    try {
      setState({ alert: await api.getAlert(alertId), loading: false, error: null });
    } catch (e) {
      setState({ alert: null, loading: false, error: e.message });
    }
  }, [alertId]);
  useEffect(() => { setState({ alert: null, loading: true, error: null }); setSnapshotFailed(false); load(); }, [load]);

  async function act(action) {
    setBusy(true);
    try {
      const updated = await api.alertAction(alertId, action);
      setState((s) => ({ ...s, alert: { ...s.alert, ...updated } }));
      toast.success(`Alert ${ALERT_STATUS[updated.status]?.label.toLowerCase() || updated.status}.`);
      onChanged?.();
    } catch (e) {
      toast.error(e.message);
    } finally {
      setBusy(false);
    }
  }

  const a = state.alert;
  const can = a ? alertActions(a.status) : {};
  const ev = a?.evidence;
  const live = Boolean(a?.camera_id);   // raised by a live camera: no uploaded video, times are session times
  return (
    <Modal open onClose={onClose} title={a ? `Alert #${a.id}` : "Alert"} side>
      <div data-testid="alert-drawer">
        {state.loading && <LoadingBlock label="Loading alert…" />}
        {state.error && <ErrorState message={state.error} onRetry={load} />}
        {a && (
          <>
            <div className="flex flex-wrap items-center gap-2">
              <SeverityBadge severity={a.severity} />
              <AlertStatusBadge status={a.status} />
              <span className="text-xs text-muted">{typeLabel(a.alert_type)}</span>
            </div>
            <h3 className="mt-2 text-base font-semibold text-fg">{a.title}</h3>
            <p className="text-sm text-muted">{a.description}</p>

            <div className="mt-3 flex flex-wrap gap-2" data-testid="alert-actions">
              {mayAct && can.acknowledge && <button type="button" className="btn btn-outline btn-sm" disabled={busy} onClick={() => act("acknowledge")}><CheckCheck className="h-4 w-4" aria-hidden="true" />Acknowledge</button>}
              {mayAct && can.resolve && <button type="button" className="btn btn-primary btn-sm" disabled={busy} onClick={() => act("resolve")}><ShieldCheck className="h-4 w-4" aria-hidden="true" />Resolve</button>}
              {mayAct && can.reopen && <button type="button" className="btn btn-outline btn-sm" disabled={busy} onClick={() => act("reopen")}><RotateCcw className="h-4 w-4" aria-hidden="true" />Reopen</button>}
            </div>

            <Notice tone="info" className="mt-4">
              {live
                ? <>This is an <strong>alert generated</strong> from a <strong>live event</strong> on camera <strong>{a.camera_name}</strong>. Severity comes from a fixed rule and is not a threat assessment.</>
                : <>This is an <strong>alert generated</strong> from an <strong>analysis event</strong> in an uploaded video. Severity comes from a fixed rule and is not a threat assessment.</>}
            </Notice>

            <Group title="Analysis event">
              {live && <Row label="Camera">{a.camera_name}{a.camera_location ? <span className="block text-xs text-muted">{a.camera_location}</span> : null}</Row>}
              <Row label={live ? "Session time" : "Video timestamp"}><span className="tabular">{formatClock(a.timestamp_s)}</span> <span className="text-muted">(frame {a.frame_index})</span></Row>
              <Row label="Object"><span className="capitalize">{a.class_name}</span></Row>
              <Row label="Track">#{a.track_id}</Row>
              <Row label={a.source_type === "zone" ? "Zone" : "Line"}>{a.source_name || "—"}</Row>
              {a.direction && <Row label="Direction">{DIRECTION[a.direction] || a.direction}</Row>}
              <Row label="Alert generated">{formatDateTime(a.created_at)}</Row>
              {a.acknowledged_at && <Row label="Acknowledged">{formatDateTime(a.acknowledged_at)}</Row>}
              {a.resolved_at && <Row label="Resolved">{formatDateTime(a.resolved_at)}</Row>}
            </Group>

            <Group title="Evidence">
              <div data-testid="evidence">
                {!mayViewMedia ? (
                  <NoMedia label="Evidence frames are not available for your role." />
                ) : !snapshotFailed ? (
                  <img src={api.alertSnapshotUrl(a.id)} alt={`Frame ${a.frame_index} of ${live ? "the live camera" : "the source video"} at ${formatClock(a.timestamp_s)}, ${a.class_name} #${a.track_id} marked`} onError={() => setSnapshotFailed(true)} className="w-full rounded-md border border-line bg-sunken" />
                ) : (
                  <p className="rounded-md bg-sunken p-3 text-xs text-muted" role="status">{live ? "No evidence frame was stored for this alert." : "The evidence frame could not be rendered (the source video may have been deleted). The annotated video below, if present, still shows the event."}</p>
                )}
                <p className="mt-1 text-xs text-muted">{live ? "Real frame captured from the camera at the moment of the event, with the zone/line and the tracked object marked." : "Real frame of the source video with the zone/line and the tracked object marked."}</p>
                <div className="mt-2 flex flex-wrap gap-2">
                  {mayViewMedia && ev?.annotated_video_url && <a className="btn btn-outline btn-sm" href={`${ev.annotated_video_url}#t=${ev.annotated_video_start_s}`} target="_blank" rel="noreferrer"><FileVideo className="h-4 w-4" aria-hidden="true" />Annotated video</a>}
                  {mayViewMedia && ev?.source_video_url && <a className="btn btn-outline btn-sm" href={`${ev.source_video_url}#t=${Math.max(0, a.timestamp_s - 2)}`} target="_blank" rel="noreferrer"><ExternalLink className="h-4 w-4" aria-hidden="true" />Source video</a>}
                </div>
              </div>
              {!live && <Row label="Source video">{ev?.video_name || `Video ${a.video_id}`}</Row>}
              <Row label={live ? "Live session" : "Analysis"}>#{a.analysis_id}{ev?.analysis?.model ? ` · ${ev.analysis.model}` : ""}</Row>
            </Group>

            <Group title="Incident">
              {a.incident ? (
                <Row label="Part of"><Link className="text-primary underline" to={`/incidents/${a.incident.id}`}>#{a.incident.id} {a.incident.title}</Link> <IncidentStatusBadge status={a.incident.status} /></Row>
              ) : (
                <p className="py-1 text-sm text-muted">Not part of an incident. Select alerts in the Alert Center to group them.</p>
              )}
            </Group>

            <Group title="History">
              <ol className="space-y-1 text-xs" data-testid="alert-history">
                {a.history.map((h, i) => (
                  <li key={i} className="flex items-start gap-2"><History className="mt-0.5 h-3 w-3 shrink-0 text-muted" aria-hidden="true" />
                    <span>{h.from_status ? `${h.from_status} → ${h.to_status}` : `created (${h.to_status})`} <span className="text-muted">· {formatDateTime(h.at)}{h.note ? ` · ${h.note}` : ""}</span></span></li>
                ))}
              </ol>
            </Group>
          </>
        )}
      </div>
    </Modal>
  );
}
