import { useState } from "react";
import { api } from "../../services/api";
import { Modal } from "../ui";
import { SOURCE_LABEL } from "./CameraBadges";

const EMPTY = { name: "", source_type: "rtsp", source: "", username: "", password: "", location: "", building: "", gate: "", floor: "", latitude: "", longitude: "", enabled: true, confidence: "", max_fps: "" };
const HINT = {
  rtsp: "rtsp://host:554/path",
  http: "http://host:port/stream.mjpg",
  webcam: "Device index, 0 to 9",
  video_file: "Id of an uploaded video",
};
const num = (v) => (v === "" || v === null || v === undefined ? null : Number(v));

function fromCamera(c) {
  return { ...EMPTY, name: c.name, source_type: c.source_type, source: c.source_type === "video_file" ? String(c.source).replace(/\D/g, "") : c.source, location: c.location, building: c.building, gate: c.gate, floor: c.floor,
    latitude: c.latitude ?? "", longitude: c.longitude ?? "", enabled: c.enabled, confidence: c.settings?.confidence ?? "", max_fps: c.settings?.max_fps ?? "" };
}

/** Add or edit a camera. Credentials are write-only: when editing, leaving them blank keeps the stored ones. */
export default function CameraForm({ camera, onClose, onSaved }) {
  const editing = Boolean(camera);
  const [f, setF] = useState(editing ? fromCamera(camera) : EMPTY);
  const [clearCreds, setClearCreds] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const set = (k) => (e) => setF((p) => ({ ...p, [k]: e.target.type === "checkbox" ? e.target.checked : e.target.value }));
  const noAuth = f.source_type === "webcam" || f.source_type === "video_file";

  async function submit(e) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    const settings = {};
    if (f.confidence !== "") settings.confidence = Number(f.confidence);
    if (f.max_fps !== "") settings.max_fps = Number(f.max_fps);
    const body = { name: f.name, source_type: f.source_type, source: f.source.trim(), location: f.location, building: f.building, gate: f.gate, floor: f.floor,
      latitude: num(f.latitude), longitude: num(f.longitude), enabled: f.enabled, settings };
    if (!editing) {
      if (!noAuth && f.username) body.username = f.username;
      if (!noAuth && f.password) body.password = f.password;
    } else if (clearCreds) {
      body.username = ""; body.password = "";
    } else if (!noAuth && (f.username || f.password)) {
      body.username = f.username; body.password = f.password;
    }
    try {
      const saved = editing ? await api.updateCamera(camera.id, body) : await api.createCamera(body);
      onSaved(saved);
    } catch (err) {
      setError(err.message);
      setBusy(false);
    }
  }

  const Field = ({ label, children, className = "" }) => <label className={`flex flex-col gap-1 text-xs text-muted ${className}`}>{label}{children}</label>;
  return (
    <Modal open onClose={onClose} title={editing ? `Edit ${camera.name}` : "Add camera"} wide>
      <form onSubmit={submit} className="grid gap-3 sm:grid-cols-2" aria-label="Camera form">
        {error && <p role="alert" className="rounded-md bg-danger/10 px-3 py-2 text-sm text-danger sm:col-span-2">{error}</p>}
        <Field label="Camera name"><input type="text" required maxLength={100} value={f.name} onChange={set("name")} aria-label="Camera name" placeholder="C01 North gate" /></Field>
        <Field label="Source type">
          <select value={f.source_type} onChange={set("source_type")} aria-label="Source type">{Object.entries(SOURCE_LABEL).map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select>
        </Field>
        <Field label="Source" className="sm:col-span-2"><input type="text" required value={f.source} onChange={set("source")} aria-label="Source" placeholder={HINT[f.source_type]} autoComplete="off" spellCheck="false" /></Field>
        {!noAuth && (
          <>
            <Field label={editing && camera.has_credentials ? "Username (stored; type to replace)" : "Username (optional)"}><input type="text" value={f.username} onChange={set("username")} aria-label="Username" autoComplete="off" disabled={clearCreds} /></Field>
            <Field label={editing && camera.has_credentials ? "Password (stored; type to replace)" : "Password (optional)"}><input type="password" value={f.password} onChange={set("password")} aria-label="Password" autoComplete="new-password" disabled={clearCreds} /></Field>
            {editing && camera.has_credentials && (
              <label className="flex items-center gap-2 text-xs text-muted sm:col-span-2"><input type="checkbox" checked={clearCreds} onChange={(e) => setClearCreds(e.target.checked)} /> Remove the stored credentials</label>
            )}
            <p className="text-xs text-muted sm:col-span-2">Credentials are write-only. They are never shown again, logged or included in exports.</p>
          </>
        )}
        <Field label="Location name"><input type="text" value={f.location} onChange={set("location")} aria-label="Location" placeholder="North perimeter" /></Field>
        <Field label="Building"><input type="text" value={f.building} onChange={set("building")} aria-label="Building" /></Field>
        <Field label="Gate"><input type="text" value={f.gate} onChange={set("gate")} aria-label="Gate" /></Field>
        <Field label="Floor"><input type="text" value={f.floor} onChange={set("floor")} aria-label="Floor" /></Field>
        <Field label="Latitude (optional)"><input type="number" step="any" value={f.latitude} onChange={set("latitude")} aria-label="Latitude" /></Field>
        <Field label="Longitude (optional)"><input type="number" step="any" value={f.longitude} onChange={set("longitude")} aria-label="Longitude" /></Field>
        <Field label="Detection confidence (optional)"><input type="number" step="0.01" min="0" max="1" value={f.confidence} onChange={set("confidence")} aria-label="Detection confidence" placeholder="default" /></Field>
        <Field label="Max processing FPS (optional)"><input type="number" step="0.5" min="0.5" max="60" value={f.max_fps} onChange={set("max_fps")} aria-label="Max processing FPS" placeholder="default" /></Field>
        <label className="flex items-center gap-2 text-sm text-fg sm:col-span-2"><input type="checkbox" checked={f.enabled} onChange={set("enabled")} /> Enabled</label>
        <div className="flex justify-end gap-2 sm:col-span-2">
          <button type="button" className="btn btn-outline" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn btn-primary" disabled={busy}>{busy ? "Saving…" : editing ? "Save changes" : "Add camera"}</button>
        </div>
      </form>
    </Modal>
  );
}
