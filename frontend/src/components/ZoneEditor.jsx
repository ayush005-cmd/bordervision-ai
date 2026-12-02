import { useRef, useState } from "react";
import { Layers, Pencil, Plus, Trash2 } from "lucide-react";
import { Card } from "./ui";
import { api } from "../services/api";
import { useZones } from "../hooks/useZones";

const MIN_POINTS = 3;
const round1 = (n) => Math.round(n * 10) / 10;

// Zone drawing/editing on a still frame of the video. Coordinates are video pixels (the SVG viewBox is
// the video size), so what is drawn is exactly what the analysis uses. The server validates every save.
export default function ZoneEditor({ video, camera }) {
  const owner = camera || video; // a live camera, or an uploaded video (the default)
  const { zones, loading, error, create, update, remove } = useZones(owner.id, camera ? "camera" : "video");
  const [mode, setMode] = useState("idle"); // idle | drawing | editing
  const [points, setPoints] = useState([]);
  const [editId, setEditId] = useState(null);
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState(null);
  const [frameFailed, setFrameFailed] = useState(false);
  const svgRef = useRef(null);
  const dragRef = useRef(null);

  const W = owner.width;
  const H = owner.height;
  const active = mode !== "idle";

  function toVideoCoords(e) {
    const rect = svgRef.current.getBoundingClientRect();
    const x = ((e.clientX - rect.left) * W) / (rect.width || W);
    const y = ((e.clientY - rect.top) * H) / (rect.height || H);
    return [round1(Math.min(W, Math.max(0, x))), round1(Math.min(H, Math.max(0, y)))];
  }

  function startDrawing() {
    setActionError(null);
    setEditId(null);
    setPoints([]);
    setName(`Zone ${zones.length + 1}`);
    setMode("drawing");
  }

  function startEditing(zone) {
    setActionError(null);
    setEditId(zone.id);
    setPoints(zone.points.map((p) => [...p]));
    setName(zone.name);
    setMode("editing");
  }

  function cancel() {
    setMode("idle");
    setPoints([]);
    setEditId(null);
    setActionError(null);
  }

  function onCanvasClick(e) {
    if (mode !== "drawing") return;
    setPoints((prev) => [...prev, toVideoCoords(e)]);
  }

  function onVertexDown(e, index) {
    if (mode !== "editing") return;
    e.stopPropagation();
    dragRef.current = index;
    e.currentTarget.setPointerCapture?.(e.pointerId);
  }

  function onPointerMove(e) {
    if (dragRef.current === null) return;
    const p = toVideoCoords(e);
    setPoints((prev) => prev.map((q, i) => (i === dragRef.current ? p : q)));
  }

  function onPointerUp() {
    dragRef.current = null;
  }

  async function save() {
    setBusy(true);
    setActionError(null);
    try {
      if (mode === "drawing") await create({ name, points });
      else await update(editId, { name, points });
      cancel();
    } catch (e) {
      setActionError(e.message); // e.g. "The zone outline crosses itself..."
    } finally {
      setBusy(false);
    }
  }

  async function toggle(zone) {
    setActionError(null);
    try {
      await update(zone.id, { enabled: !zone.enabled });
    } catch (e) {
      setActionError(e.message);
    }
  }

  async function del(zone) {
    if (!window.confirm(`Delete zone "${zone.name}"?`)) return;
    setActionError(null);
    try {
      await remove(zone.id);
      if (editId === zone.id) cancel();
    } catch (e) {
      setActionError(e.message);
    }
  }

  const polyPoints = (pts) => pts.map((p) => p.join(",")).join(" ");
  const strokeW = Math.max(2, Math.round(H / 240));
  const dotR = Math.max(4, Math.round(H / 90));
  const canSave = points.length >= MIN_POINTS && name.trim().length > 0 && !busy;

  return (
    <Card className="p-5" data-testid="zone-editor">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="flex items-center gap-2 text-sm text-fg"><Layers className="h-4 w-4 text-primary" aria-hidden="true" /> Restricted zones</h4>
        {!active && (
          <button
            type="button"
            onClick={startDrawing}
            className="flex items-center gap-1.5 btn btn-secondary btn-sm"
          >
            <Plus className="h-3.5 w-3.5" /> Draw zone
          </button>
        )}
      </div>
      <p className="mt-1 text-xs text-muted">
        Enabled zones are monitored when tracking is on: objects whose ground point (bottom-centre of the box)
        stays inside a zone raise ENTER and EXIT events.
      </p>

      {error && <p role="alert" className="mt-2 rounded-md bg-danger/10 px-3 py-2 text-sm text-danger">{error}</p>}

      <div className="relative mt-3 overflow-hidden rounded-md bg-black">
        {!frameFailed ? (
          <img
            src={camera ? api.cameraSnapshotUrl(camera.id, camera.frameTick || 0) : api.videoFrameUrl(video.id, 0)}
            alt="First video frame for drawing zones"
            className="block w-full select-none"
            draggable="false"
            onError={() => setFrameFailed(true)}
          />
        ) : (
          <div className="flex aspect-video items-center justify-center text-sm text-muted">
            The preview frame could not be loaded.
          </div>
        )}
        <svg
          ref={svgRef}
          data-testid="zone-canvas"
          viewBox={`0 0 ${W} ${H}`}
          className={`absolute inset-0 h-full w-full ${mode === "drawing" ? "cursor-crosshair" : ""}`}
          onClick={onCanvasClick}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
        >
          {zones
            .filter((z) => z.id !== editId)
            .map((z) => (
              <polygon
                key={z.id}
                data-testid={`zone-poly-${z.id}`}
                points={polyPoints(z.points)}
                fill={z.enabled ? "var(--ov-zone)" : "var(--ov-off)"}
                fillOpacity={z.enabled ? 0.22 : 0.18}
                stroke={z.enabled ? "var(--ov-zone)" : "var(--ov-off)"}
                strokeWidth={strokeW}
                strokeDasharray={z.enabled ? undefined : `${strokeW * 3} ${strokeW * 2}`}
              />
            ))}
          {active && points.length > 0 && (
            <>
              {points.length >= 3 ? (
                <polygon points={polyPoints(points)} fill="var(--ov-draft)" fillOpacity={0.25} stroke="var(--ov-draft)" strokeWidth={strokeW} />
              ) : (
                <polyline points={polyPoints(points)} fill="none" stroke="var(--ov-draft)" strokeWidth={strokeW} />
              )}
              {points.map(([x, y], i) => (
                <circle
                  key={i}
                  data-testid={`vertex-${i}`}
                  cx={x}
                  cy={y}
                  r={dotR}
                  fill="var(--ov-draft)"
                  stroke="white"
                  strokeWidth={strokeW / 2}
                  className={mode === "editing" ? "cursor-move" : ""}
                  onPointerDown={(e) => onVertexDown(e, i)}
                />
              ))}
            </>
          )}
        </svg>
      </div>

      {active && (
        <div className="mt-3 space-y-2 rounded-md bg-warning/10 p-3">
          <p className="text-xs text-warning">
            {mode === "drawing"
              ? `Click on the frame to add corner points in order (${points.length} so far, at least ${MIN_POINTS} needed).`
              : "Drag the corner points to reshape the zone."}
          </p>
          <div className="flex flex-wrap items-center gap-2">
            <label className="flex items-center gap-2 text-xs text-fg2">
              Name
              <input
                aria-label="Zone name"
                value={name}
                maxLength={100}
                onChange={(e) => setName(e.target.value)}
                className="w-44 rounded border border-line-strong px-2 py-1 text-sm"
              />
            </label>
            {mode === "drawing" && (
              <>
                <button type="button" onClick={() => setPoints((p) => p.slice(0, -1))} disabled={!points.length}
                  className="btn btn-outline btn-sm">
                  Undo point
                </button>
                <button type="button" onClick={() => setPoints([])} disabled={!points.length}
                  className="btn btn-outline btn-sm">
                  Clear
                </button>
              </>
            )}
            <button type="button" onClick={save} disabled={!canSave}
              className="btn btn-success btn-sm">
              {busy ? "Saving…" : "Save zone"}
            </button>
            <button type="button" onClick={cancel} className="btn btn-outline btn-sm">
              Cancel
            </button>
          </div>
        </div>
      )}

      {actionError && (
        <p role="alert" className="mt-2 rounded-md bg-danger/10 px-3 py-2 text-sm text-danger">{actionError}</p>
      )}

      {loading ? (
        <p className="mt-3 text-xs text-muted">Loading zones…</p>
      ) : zones.length === 0 ? (
        <p className="mt-3 text-xs text-muted">No zones yet. Without zones the analysis only tracks objects.</p>
      ) : (
        <ul className="mt-3 divide-y divide-line rounded-md border border-line">
          {zones.map((z) => (
            <li key={z.id} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-sm">
              <span className="font-medium text-fg">
                {z.name} <span className="text-xs font-normal text-muted">({z.points.length} points)</span>
              </span>
              <span className="flex items-center gap-3">
                <label className="flex items-center gap-1.5 text-xs text-fg2">
                  <input type="checkbox" checked={z.enabled} disabled={active} onChange={() => toggle(z)}
                    aria-label={`Monitor ${z.name}`} />
                  Monitored
                </label>
                <button type="button" onClick={() => startEditing(z)} disabled={active} aria-label={`Edit ${z.name}`}
                  className="text-fg2 hover:text-fg disabled:opacity-40">
                  <Pencil className="h-4 w-4" />
                </button>
                <button type="button" onClick={() => del(z)} disabled={active} aria-label={`Delete ${z.name}`}
                  className="text-danger hover:text-danger disabled:opacity-40">
                  <Trash2 className="h-4 w-4" />
                </button>
              </span>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
