const BASE_URL = (import.meta.env.VITE_API_BASE_URL || "http://localhost:8000").replace(/\/$/, "");

async function request(path, options = {}) {
  let res;
  try {
    res = await fetch(`${BASE_URL}${path}`, options);
  } catch {
    throw new Error("Unable to reach the server. Please check your connection and try again.");
  }

  let payload = null;
  const contentType = res.headers.get("content-type") || "";
  if (contentType.includes("application/json")) {
    try {
      payload = await res.json();
    } catch {
      payload = null;
    }
  }

  if (!res.ok) {
    if (res.status === 404) {
      throw new Error(payload?.detail || "Record not found. Please check the ID and try again.");
    }
    if (res.status === 400) {
      throw new Error(payload?.detail || "Please check your input and try again.");
    }
    throw new Error("Something went wrong on our end. Please try again in a moment.");
  }

  return payload;
}

function jsonBody(data) {
  return {
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  };
}

export const api = {
  health: () => request("/health"),
  healthDb: () => request("/health/db"),

  // Conversational intake (text & audio)
  intakeStart: (data) =>
    request("/intake/start", { method: "POST", ...jsonBody(data) }),
  intakeStartAudio: ({ audioBlob, filename = "complaint.webm", lat, lng, language_hint }) => {
    const fd = new FormData();
    fd.append("audio", audioBlob, filename);
    if (lat != null) fd.append("lat", String(lat));
    if (lng != null) fd.append("lng", String(lng));
    if (language_hint) fd.append("language_hint", language_hint);
    return request("/intake/start-audio", { method: "POST", body: fd });
  },
  intakeReply: (sessionId, data) =>
    request(`/intake/${encodeURIComponent(sessionId)}/reply`, {
      method: "POST",
      ...jsonBody(data),
    }),
  intakeReplyAudio: (sessionId, { audioBlob, filename = "reply.webm", language_hint }) => {
    const fd = new FormData();
    fd.append("audio", audioBlob, filename);
    if (language_hint) fd.append("language_hint", language_hint);
    return request(`/intake/${encodeURIComponent(sessionId)}/reply-audio`, {
      method: "POST",
      body: fd,
    });
  },
  intakeGet: (sessionId) => request(`/intake/${encodeURIComponent(sessionId)}`),

  // Direct grievance & tracking
  createGrievance: (data) =>
    request("/grievance", { method: "POST", ...jsonBody(data) }),
  createGrievanceAudio: ({ audioBlob, filename = "grievance.webm", lat, lng, location_text, language_hint }) => {
    const fd = new FormData();
    fd.append("audio", audioBlob, filename);
    if (lat != null) fd.append("lat", String(lat));
    if (lng != null) fd.append("lng", String(lng));
    if (location_text) fd.append("location_text", location_text);
    if (language_hint) fd.append("language_hint", language_hint);
    return request("/grievance/audio", { method: "POST", body: fd });
  },
  getGrievance: (publicId) => request(`/grievance/${encodeURIComponent(publicId)}`),

  // Review queue, tasks, priority, escalations
  getReviewQueue: () => request("/review-queue"),
  rerouteTask: (taskId, data) =>
    request(`/tasks/${taskId}/reroute`, { method: "POST", ...jsonBody(data) }),
  getTasks: ({ department, status, sort = "priority" } = {}) => {
    const params = new URLSearchParams();
    if (department) params.set("department", department);
    if (status) params.set("status", status);
    if (sort) params.set("sort", sort);
    const qs = params.toString();
    return request(`/tasks${qs ? `?${qs}` : ""}`);
  },
  getTask: (taskId) => request(`/tasks/${taskId}`),
  refreshPriority: () => request("/priority/refresh", { method: "POST" }),
  escalateTask: (taskId, data) =>
    request(`/tasks/${taskId}/escalate`, { method: "POST", ...jsonBody(data) }),
  referTask: (taskId, data) =>
    request(`/tasks/${taskId}/refer`, { method: "POST", ...jsonBody(data) }),
  getTaskEscalations: (taskId) => request(`/tasks/${taskId}/escalations`),
  getEscalated: (level) =>
    request(`/escalated${level != null ? `?level=${level}` : ""}`),

  // Clusters
  getClusters: () => request("/clusters"),
  getCluster: (clusterId) => request(`/clusters/${clusterId}`),
  setClusterStatus: (clusterId, data) =>
    request(`/clusters/${clusterId}/status`, { method: "POST", ...jsonBody(data) }),

  // Verification
  uploadEvidence: (taskId, { kind, file }) => {
    const fd = new FormData();
    fd.append("kind", kind);
    fd.append("file", file);
    return request(`/tasks/${taskId}/evidence`, { method: "POST", body: fd });
  },
  citizenConfirm: (taskId, { resolved }) =>
    request(`/tasks/${taskId}/citizen-confirm`, {
      method: "POST",
      ...jsonBody({ resolved }),
    }),
  getVerification: (taskId) => request(`/tasks/${taskId}/verification`),

  // Root-cause alerts
  runRootcause: () => request("/rootcause/run", { method: "POST" }),
  getRootcauseAlerts: (status) =>
    request(`/rootcause/alerts${status ? `?status=${encodeURIComponent(status)}` : ""}`),
  decideRootcauseAlert: (alertId, data) =>
    request(`/rootcause/alerts/${alertId}/decision`, {
      method: "POST",
      ...jsonBody(data),
    }),

  // Admin stats & audit
  getDepartmentStats: () => request("/stats/departments"),
  getAudit: ({ entity, action, limit = 100 } = {}) => {
    const params = new URLSearchParams();
    if (entity) params.set("entity", entity);
    if (action) params.set("action", action);
    if (limit) params.set("limit", String(limit));
    const qs = params.toString();
    return request(`/audit${qs ? `?${qs}` : ""}`);
  },
};
