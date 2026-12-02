// Thin API client. All backend access goes through here so pages never build
// URLs or parse errors themselves.
const BASE = "/api";
export const UNAUTHORIZED_EVENT = "bv:unauthorized";

export class ApiError extends Error {
  constructor(message, status, code) {
    super(message);
    this.status = status;
    this.code = code; // machine-readable reason from the server, e.g. "password_change_required"
  }
}

// FastAPI reports validation problems as {detail: [{msg: ...}]} and our own
// errors as {detail: "..."}; normalise both to a readable string.
function detailToMessage(body, fallback) {
  const d = body?.detail;
  if (typeof d === "string") return d;
  if (Array.isArray(d) && d.length) return d.map((x) => x.msg).join("; ");
  return fallback || "Request failed";
}

async function request(path, options = {}) {
  let res;
  try {
    res = await fetch(`${BASE}${path}`, options);
  } catch {
    throw new ApiError("Cannot reach the backend. Is the server running?", 0);
  }
  if (!res.ok) {
    let body = null;
    try {
      body = await res.json();
    } catch {
      /* non-JSON error body */
    }
    // A 401 anywhere except the login form means the session ended: tell the auth provider so it can show the sign-in page.
    if (res.status === 401 && !path.startsWith("/auth/login") && typeof window !== "undefined") {
      window.dispatchEvent(new Event(UNAUTHORIZED_EVENT));
    }
    throw new ApiError(detailToMessage(body, res.statusText), res.status, body?.code);
  }
  if (res.status === 204) return null;
  return res.json();
}

// fetch() cannot report upload progress, so uploads use XMLHttpRequest.
function uploadVideo(file, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${BASE}/videos`);
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable && onProgress) onProgress(Math.round((e.loaded / e.total) * 100));
    };
    // When the server rejects an upload early (e.g. file too large) it may close the
    // connection before the browser finishes sending; browsers and dev proxies then
    // report a network error / gateway error instead of the server's message.
    const CONNECTION_CLOSED =
      "Upload failed: the connection was closed before the upload finished. " +
      "The file may exceed the maximum size, or the server may be unavailable.";
    xhr.onerror = () => reject(new ApiError(CONNECTION_CLOSED, 0));
    xhr.onabort = () => reject(new ApiError("Upload cancelled.", 0));
    xhr.onload = () => {
      let body = null;
      try {
        body = JSON.parse(xhr.responseText);
      } catch {
        /* non-JSON body */
      }
      if (xhr.status >= 200 && xhr.status < 300) resolve(body);
      else if (body?.detail === undefined && [502, 503, 504].includes(xhr.status))
        reject(new ApiError(CONNECTION_CLOSED, xhr.status));
      else reject(new ApiError(detailToMessage(body, xhr.statusText), xhr.status));
    };
    const form = new FormData();
    form.append("file", file);
    xhr.send(form);
  });
}

function postJson(path, body) {
  return request(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body || {}),
  });
}

/** "?a=1&b=2" from an object, skipping empty values. */
export function queryString(params = {}) {
  const q = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== "") q.set(k, String(v));
  });
  const s = q.toString();
  return s ? `?${s}` : "";
}

export const api = {
  health: () => request("/health"),

  // Authentication and administration (Milestone 12). The session lives in an HttpOnly cookie the page cannot read.
  authConfig: () => request("/auth/config"),
  me: () => request("/auth/me"),
  login: (username, password) => postJson("/auth/login", { username, password }),
  logout: () => postJson("/auth/logout"),
  register: (body) => postJson("/auth/register", body),
  changePassword: (current_password, new_password) => postJson("/auth/change-password", { current_password, new_password }),
  listUsers: (params) => request(`/admin/users${queryString(params)}`),
  createUser: (body) => postJson("/admin/users", body),
  updateUser: (id, changes) =>
    request(`/admin/users/${id}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify(changes) }),
  resetUserPassword: (id) => postJson(`/admin/users/${id}/reset-password`),
  revokeUserSessions: (id) => postJson(`/admin/users/${id}/revoke-sessions`),
  listSessions: () => request("/admin/sessions"),
  auditLog: (params) => request(`/admin/audit${queryString(params)}`),
  auditActions: () => request("/admin/audit/actions"),

  uploadLimits: () => request("/videos/limits"),
  listVideos: () => request("/videos"),
  deleteVideo: (id) => request(`/videos/${id}`, { method: "DELETE" }),
  uploadVideo,
  videoStreamUrl: (id) => `${BASE}/videos/${id}/stream`,

  startAnalysis: (videoId, params) => postJson(`/videos/${videoId}/analyses`, params),
  listAnalyses: (videoId) => request(`/videos/${videoId}/analyses`),
  listAllAnalyses: (limit = 200) => request(`/analyses?limit=${limit}`),
  getAnalysis: (id) => request(`/analyses/${id}`),
  systemSettings: () => request("/system/settings"),
  getAnalysisResultsText: async (id) => {
    let res;
    try {
      res = await fetch(`${BASE}/analyses/${id}/results`);
    } catch {
      throw new ApiError("Cannot reach the backend. Is the server running?", 0);
    }
    if (!res.ok) throw new ApiError(res.status === 404 ? "No results file for this analysis." : res.statusText, res.status);
    return res.text();
  },
  stopAnalysis: (id) => postJson(`/analyses/${id}/stop`),
  analysisOutputUrl: (id) => `${BASE}/analyses/${id}/output`,
  getZoneEvents: (analysisId) => request(`/analyses/${analysisId}/zone-events`),

  videoFrameUrl: (id, index = 0) => `${BASE}/videos/${id}/frame?index=${index}`,
  listZones: (videoId) => request(`/videos/${videoId}/zones`),
  createZone: (videoId, zone) => postJson(`/videos/${videoId}/zones`, zone),
  updateZone: (id, changes) =>
    request(`/zones/${id}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(changes),
    }),
  deleteZone: (id) => request(`/zones/${id}`, { method: "DELETE" }),

  getLineEvents: (analysisId) => request(`/analyses/${analysisId}/line-events`),
  listLines: (videoId) => request(`/videos/${videoId}/lines`),
  createLine: (videoId, line) => postJson(`/videos/${videoId}/lines`, line),
  updateLine: (id, changes) =>
    request(`/lines/${id}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(changes),
    }),
  deleteLine: (id) => request(`/lines/${id}`, { method: "DELETE" }),

  // Alerts & incidents (Milestone 8)
  listAlerts: (params) => request(`/alerts${queryString(params)}`),
  alertSummary: () => request("/alerts/summary"),
  alertRules: () => request("/alerts/rules"),
  getAlert: (id) => request(`/alerts/${id}`),
  alertAction: (id, action, note) => postJson(`/alerts/${id}/${action}`, note ? { note } : {}),
  alertSnapshotUrl: (id) => `${BASE}/alerts/${id}/snapshot`,
  syncAnalysisAlerts: (analysisId) => postJson(`/analyses/${analysisId}/alerts/sync`),
  listIncidents: (params) => request(`/incidents${queryString(params)}`),
  getIncident: (id) => request(`/incidents/${id}`),
  createIncident: (body) => postJson("/incidents", body),
  incidentAction: (id, action) => postJson(`/incidents/${id}/${action}`),
  addIncidentNote: (id, text) => postJson(`/incidents/${id}/notes`, { text }),

  // Analytics & reports (Milestone 9). Downloads are plain links to the API so the browser saves the real file.
  analytics: (params) => request(`/analytics${queryString(params)}`),
  compareAnalyses: (a, b) => request(`/analytics/compare${queryString({ a, b })}`),
  report: (id, params) => request(`/reports/${id}${queryString(params)}`),
  reportUrl: (id, format, params) => `${BASE}/reports/${id}${queryString({ format, ...params })}`,
  analyticsExportUrl: (format, params) => `${BASE}/analytics/export${queryString({ format, ...params })}`,

  // Live cameras (Milestone 10). Credentials are write-only: no response carries them.
  listCameras: () => request("/cameras"),
  getCamera: (id) => request(`/cameras/${id}`),
  createCamera: (body) => postJson("/cameras", body),
  updateCamera: (id, changes) =>
    request(`/cameras/${id}`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(changes) }),
  deleteCamera: (id) => request(`/cameras/${id}`, { method: "DELETE" }),
  startCamera: (id) => postJson(`/cameras/${id}/start`),
  stopCamera: (id) => postJson(`/cameras/${id}/stop`),
  probeCamera: (id) => postJson(`/cameras/${id}/probe`),
  cameraFrameUrl: (id, tick = 0) => `${BASE}/cameras/${id}/frame?t=${tick}`,
  cameraSnapshotUrl: (id, tick = 0) => `${BASE}/cameras/${id}/snapshot?t=${tick}`,
  listCameraZones: (id) => request(`/cameras/${id}/zones`),
  createCameraZone: (id, zone) => postJson(`/cameras/${id}/zones`, zone),
  listCameraLines: (id) => request(`/cameras/${id}/lines`),
  createCameraLine: (id, line) => postJson(`/cameras/${id}/lines`, line),
  liveStatus: () => request("/live/status"),
  listCameraLinks: () => request("/camera-links"),
  createCameraLink: (body) => postJson("/camera-links", body),
  deleteCameraLink: (id) => request(`/camera-links/${id}`, { method: "DELETE" }),
  relatedForAlert: (id) => request(`/alerts/${id}/related`),
  liveRelated: (params) => request(`/live/related${queryString(params)}`),
};
