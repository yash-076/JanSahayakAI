const BASE_URL = (
  import.meta.env.VITE_API_BASE_URL || "http://localhost:8000"
).replace(/\/$/, "");

async function request(path, options = {}) {
  let res;
  try {
    const token = sessionStorage.getItem('jansahayak.session');
    const headers = new Headers(options.headers || {});
    if (token) headers.set('Authorization', `Bearer ${token}`);
    res = await fetch(`${BASE_URL}${path}`, { ...options, headers });
  } catch (error) {
    if (error.name === "AbortError") throw error;
    throw new Error(
      "Unable to reach the server. Please check your connection and try again.",
    );
  }

  let payload = null;
  const contentType = res.headers.get("content-type") || "";
  if (res.ok && contentType.startsWith("audio/")) return res.blob();
  if (contentType.includes("application/json")) {
    try {
      payload = await res.json();
    } catch {
      payload = null;
    }
  }

  if (!res.ok) {
    if (res.status === 401 || res.status === 403) {
      if (res.status === 401 && !['/auth/telegram','/auth/staff'].includes(path)) window.dispatchEvent(new Event('jansahayak.session-expired'));
      throw new Error(payload?.detail || 'Sign in to continue.');
    }
    if (payload?.code === "location_required") throw new Error(payload.detail);
    if (res.status >= 500 && typeof payload?.detail === "string") {
      throw new Error(payload.detail);
    }
    if (res.status === 404) {
      throw new Error(
        payload?.detail ||
          "Record not found. Please check the ID and try again.",
      );
    }
    if (res.status === 400) {
      throw new Error(
        payload?.detail || "Please check your input and try again.",
      );
    }
    if (res.status === 409)
      throw new Error(
        payload?.detail || "This record has changed. Please refresh.",
      );
    if (res.status === 422)
      throw new Error("Please check all required fields and file limits.");
    throw new Error(
      "Something went wrong on our end. Please try again in a moment.",
    );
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
  signInTelegram: (code) => request('/auth/telegram', { method: 'POST', ...jsonBody({ code }) }),
  signInStaff: (code) => request('/auth/staff', { method: 'POST', ...jsonBody({ code }) }),
  session: () => request('/auth/session'),
  logout: () => request('/auth/logout', { method: 'POST' }),
  myComplaints: (page = 1) => request(`/citizen/complaints?page=${page}`),
  privateTracking: (id) => request(`/citizen/complaints/${encodeURIComponent(id)}`),
  channelStatus: () => request("/channels/status"),
  resolveLocation: (text, district) =>
    request("/location/resolve", {
      method: "POST",
      ...jsonBody({ text, district: district || null }),
    }),
  catalog: () => request("/catalog"),
  overview: ({ district = "", category = "", days = 14 } = {}) =>
    request(
      `/intelligence/overview?${new URLSearchParams({ ...(district && { district }), ...(category && { category }), days })}`,
    ),
  estimate: (id) => request(`/tasks/${id}/estimate`),
  workflow: (id) => request(`/tasks/${id}/workflow`),
  updateWorkflow: (id, data) =>
    request(`/tasks/${id}/workflow`, { method: "POST", ...jsonBody(data) }),
  timeline: (id) => request(`/grievance/${encodeURIComponent(id)}/timeline`),
  qualityRuns: () => request("/quality/runs"),
  evaluateTranscripts: (data) =>
    request("/quality/transcripts", { method: "POST", ...jsonBody(data) }),
  benchmarkRouting: (samples) =>
    request("/quality/routing", { method: "POST", ...jsonBody({ samples }) }),
  transcribeAudio: (blob, filename, language_hint, dialect) => {
    const form = new FormData();
    form.append("audio", blob, filename);
    form.append("language_hint", language_hint);
    form.append("dialect", dialect);
    return request("/speech/transcribe", { method: "POST", body: form });
  },
  analyzePhoto: (image, caption, language) => {
    const form = new FormData();
    form.append("image", image);
    form.append("caption", caption);
    form.append("language", language);
    return request("/intake/photo/analyze", { method: "POST", body: form });
  },
  synthesizeSpeech: (text, language, signal) =>
    request("/speech/synthesize", {
      method: "POST",
      ...jsonBody({ text, language }),
      signal,
    }),
  health: () => request("/health"),
  healthDb: () => request("/health/db"),

  // Conversational intake (text & audio)
  intakeStart: (data) =>
    request("/intake/start", { method: "POST", ...jsonBody(data) }),
  intakeStartAudio: ({
    audioBlob,
    filename = "complaint.webm",
    lat,
    lng,
    language_hint,
  }) => {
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
  intakeReplyAudio: (
    sessionId,
    { audioBlob, filename = "reply.webm", language_hint },
  ) => {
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
  createGrievanceAudio: ({
    audioBlob,
    filename = "grievance.webm",
    lat,
    lng,
    location_text,
    language_hint,
  }) => {
    const fd = new FormData();
    fd.append("audio", audioBlob, filename);
    if (lat != null) fd.append("lat", String(lat));
    if (lng != null) fd.append("lng", String(lng));
    if (location_text) fd.append("location_text", location_text);
    if (language_hint) fd.append("language_hint", language_hint);
    return request("/grievance/audio", { method: "POST", body: fd });
  },
  getGrievance: (publicId) =>
    request(`/grievance/${encodeURIComponent(publicId)}`),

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
  referMany: (taskId, data) =>
    request(`/tasks/${taskId}/refer-many`, {
      method: "POST",
      ...jsonBody(data),
    }),
  referTask: (taskId, data) =>
    request(`/tasks/${taskId}/refer`, { method: "POST", ...jsonBody(data) }),
  getTaskEscalations: (taskId) => request(`/tasks/${taskId}/escalations`),
  getEscalated: (level) =>
    request(`/escalated${level != null ? `?level=${level}` : ""}`),

  // Clusters
  getClusters: () => request("/clusters"),
  getCluster: (clusterId) => request(`/clusters/${clusterId}`),
  setClusterStatus: (clusterId, data) =>
    request(`/clusters/${clusterId}/status`, {
      method: "POST",
      ...jsonBody(data),
    }),

  resolutionStatus: (id) => request(`/tasks/${id}/resolution`),
  officerResolved: (id, data) =>
    request(`/tasks/${id}/officer-resolved`, {
      method: "POST",
      ...jsonBody(data),
    }),
  markDuplicate: (id, data) =>
    request(`/tasks/${id}/duplicate`, { method: "POST", ...jsonBody(data) }),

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

  adminOperations: (days = 0) => request(`/admin/operations?days=${days}`),
  periodicRca: (runId) =>
    request(`/rootcause/periodic${runId ? `?run_id=${runId}` : ""}`),
  queuePeriodicRca: () =>
    request("/rootcause/periodic/run", { method: "POST" }),
  updateRcaInspection: (id, data) =>
    request(`/rootcause/inspections/${id}`, {
      method: "POST",
      ...jsonBody(data),
    }),

  // Root-cause alerts
  runRootcause: () => request("/rootcause/run", { method: "POST" }),
  getRootcauseAlerts: (status) =>
    request(
      `/rootcause/alerts${status ? `?status=${encodeURIComponent(status)}` : ""}`,
    ),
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
