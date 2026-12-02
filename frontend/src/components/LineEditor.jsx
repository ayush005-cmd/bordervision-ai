import { useRef, useState } from "react";
import { ArrowLeftRight, Pencil, Plus, Spline, Trash2 } from "lucide-react";
import { Card } from "./ui";
import { api } from "../services/api";
import { useLines } from "../hooks/useLines";

const round1 = (n) => Math.round(n * 10) / 10;

// Unit vector perpendicular to the line pointing from the A side to the B side (image coordinates, y down).
// Same convention as the backend: A side = right-hand side looking from A towards B as drawn on screen.
export function normalTowardsB([a, b]) {
  const dx = b[0] - a[0];
  const dy = b[1] - a[1];
  const n = Math.hypot(dx, dy) || 1;
  return [dy / n, -dx / n];
}

function Direction({ points, color, arm, strokeW, fontSize }) {
  const [a, b] = points;
  const [nx, ny] = normalTowardsB(points);
  const mx = (a[0] + b[0]) / 2;
  const my = (a[1] + b[1]) / 2;
  const s = [mx - nx * arm, my - ny * arm]; // on the A side
  const t = [mx + nx * arm, my + ny * arm]; // on the B side
  const h = arm * 0.4; // arrow head size
  const head = [
    t,
    [t[0] - nx * h - ny * h * 0.6, t[1] - ny * h + nx * h * 0.6],
    [t[0] - nx * h + ny * h * 0.6, t[1] - ny * h - nx * h * 0.6],
  ];
  return (
    <g data-testid="line-direction" pointerEvents="none">
      <line x1={s[0]} y1={s[1]} x2={t[0]} y2={t[1]} stroke={color} strokeWidth={strokeW} />
      <polygon points={head.map((q) => q.join(",")).join(" ")} fill={color} />
      <text x={s[0] - nx * fontSize} y={s[1] - ny * fontSize + fontSize / 3} fill={color} fontSize={fontSize}
        textAnchor="middle" fontWeight="bold">A</text>
      <text x={t[0] + nx * fontSize} y={t[1] + ny * fontSize + fontSize / 3} fill={color} fontSize={fontSize}
        textAnchor="middle" fontWeight="bold">B</text>
    </g>
  );
}

// Virtual-line drawing/editing on a still frame of the video. Coordinates are video pixels (the SVG viewBox is
// the video size), so what is drawn is exactly what the analysis uses. The server validates every save.
export default function LineEditor({ video, camera }) {
  const owner = camera || video; // a live camera, or an uploaded video (the default)
  const { lines, loading, error, create, update, remove } = useLines(owner.id, camera ? "camera" : "video");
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
    setName(`Line ${lines.length + 1}`);
    setMode("drawing");
  }

  function startEditing(line) {
    setActionError(null);
    setEditId(line.id);
    setPoints(line.points.map((p) => [...p]));
    setName(line.name);
    setMode("editing");
  }

  function cancel() {
    setMode("idle");
    setPoints([]);
    setEditId(null);
    setActionError(null);
  }

  function onCanvasClick(e) {
    if (mode !== "drawing" || points.length >= 2) return;
    setPoints((prev) => [...prev, toVideoCoords(e)]);
  }

  function onVertexDown(e, index) {
    if (!active) return;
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
      setActionError(e.message); // e.g. "The two points of a line cannot be identical."
    } finally {
      setBusy(false);
    }
  }

  async function toggle(line) {
    setActionError(null);
    try {
      await update(line.id, { enabled: !line.enabled });
    } catch (e) {
      setActionError(e.message);
    }
  }

  async function del(line) {
    if (!window.confirm(`Delete line "${line.name}"?`)) return;
    setActionError(null);
    try {
      await remove(line.id);
      if (editId === line.id) cancel();
    } catch (e) {
      setActionError(e.message);
    }
  }

  const strokeW = Math.max(2, Math.round(H / 240));
  const dotR = Math.max(5, Math.round(H / 80));
  const arm = Math.max(14, H / 22);
  const fontSize = Math.max(12, Math.round(H / 32));
  const canSave = points.length === 2 && name.trim().length > 0 && !busy;

  return (
    <Card className="p-5" data-testid="line-editor">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="flex items-center gap-2 text-sm text-fg"><Spline className="h-4 w-4 text-primary" aria-hidden="true" /> Virtual lines</h4>
        {!active && (
          <button
            type="button"
            onClick={startDrawing}
            className="flex items-center gap-1.5 btn btn-secondary btn-sm"
          >
            <Plus className="h-3.5 w-3.5" /> Draw line
          </button>
        )}
      </div>
      <p className="mt-1 text-xs text-muted">
        Enabled lines count tracked objects whose ground point crosses them when tracking is on. The arrow points from
        side A to side B: a crossing in that direction is counted as A→B, the opposite way as B→A.
      </p>

      {error && <p role="alert" className="mt-2 rounded-md bg-danger/10 px-3 py-2 text-sm text-danger">{error}</p>}

      <div className="relative mt-3 overflow-hidden rounded-md bg-black">
        {!frameFailed ? (
          <img
            src={camera ? api.cameraSnapshotUrl(camera.id, camera.frameTick || 0) : api.videoFrameUrl(video.id, 0)}
            alt="First video frame for drawing lines"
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
          data-testid="line-canvas"
          viewBox={`0 0 ${W} ${H}`}
          className={`absolute inset-0 h-full w-full ${mode === "drawing" && points.length < 2 ? "cursor-crosshair" : ""}`}
          onClick={onCanvasClick}
          onPointerMove={onPointerMove}
          onPointerUp={onPointerUp}
        >
          {lines
            .filter((l) => l.id !== editId)
            .map((l) => {
              const color = l.enabled ? "var(--ov-line)" : "var(--ov-off)";
              return (
                <g key={l.id}>
                  <line
                    data-testid={`line-seg-${l.id}`}
                    x1={l.points[0][0]} y1={l.points[0][1]} x2={l.points[1][0]} y2={l.points[1][1]}
                    stroke={color} strokeWidth={strokeW * 1.5}
                    strokeDasharray={l.enabled ? undefined : `${strokeW * 3} ${strokeW * 2}`}
                  />
                  <Direction points={l.points} color={color} arm={arm} strokeW={strokeW} fontSize={fontSize} />
                </g>
              );
            })}
          {active && points.length > 0 && (
            <>
              {points.length === 2 && (
                <>
                  <line data-testid="draft-line" x1={points[0][0]} y1={points[0][1]} x2={points[1][0]} y2={points[1][1]}
                    stroke="var(--ov-draft)" strokeWidth={strokeW * 1.5} />
                  <Direction points={points} color="var(--ov-draft)" arm={arm} strokeW={strokeW} fontSize={fontSize} />
                </>
              )}
              {points.map(([x, y], i) => (
                <circle
                  key={i}
                  data-testid={`endpoint-${i}`}
                  cx={x}
                  cy={y}
                  r={dotR}
                  fill="var(--ov-draft)"
                  stroke="white"
                  strokeWidth={strokeW / 2}
                  className="cursor-move"
                  onPointerDown={(e) => onVertexDown(e, i)}
                  onClick={(e) => e.stopPropagation()}
                />
              ))}
            </>
          )}
        </svg>
      </div>

      {active && (
        <div className="mt-3 space-y-2 rounded-md bg-warning/10 p-3">
          <p className="text-xs text-warning">
            {points.length < 2
              ? `Click on the frame to place the ${points.length === 0 ? "start (A)" : "end (B)"} point.`
              : "Drag the end points to adjust the line. Use Swap to flip which side is A and which is B."}
          </p>
          <div className="flex flex-wrap items-center gap-2">
            <label className="flex items-center gap-2 text-xs text-fg2">
              Name
              <input
                aria-label="Line name"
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
            <button type="button" onClick={() => setPoints((p) => [...p].reverse())} disabled={points.length !== 2}
              className="flex items-center gap-1 btn btn-outline btn-sm">
              <ArrowLeftRight className="h-3.5 w-3.5" /> Swap A/B
            </button>
            <button type="button" onClick={save} disabled={!canSave}
              className="btn btn-success btn-sm">
              {busy ? "Saving…" : "Save line"}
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
        <p className="mt-3 text-xs text-muted">Loading lines…</p>
      ) : lines.length === 0 ? (
        <p className="mt-3 text-xs text-muted">No lines yet. Without lines no crossings are counted.</p>
      ) : (
        <ul className="mt-3 divide-y divide-line rounded-md border border-line">
          {lines.map((l) => (
            <li key={l.id} className="flex flex-wrap items-center justify-between gap-2 px-3 py-2 text-sm">
              <span className="font-medium text-fg">{l.name}</span>
              <span className="flex items-center gap-3">
                <label className="flex items-center gap-1.5 text-xs text-fg2">
                  <input type="checkbox" checked={l.enabled} disabled={active} onChange={() => toggle(l)}
                    aria-label={`Count ${l.name}`} />
                  Counting
                </label>
                <button type="button" onClick={() => startEditing(l)} disabled={active} aria-label={`Edit ${l.name}`}
                  className="text-fg2 hover:text-fg disabled:opacity-40">
                  <Pencil className="h-4 w-4" />
                </button>
                <button type="button" onClick={() => del(l)} disabled={active} aria-label={`Delete ${l.name}`}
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
