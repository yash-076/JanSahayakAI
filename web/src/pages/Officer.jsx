import { useEffect, useState } from "react";
import { api } from "../api";
import { useLang } from "../context/LangContext";

const DEPARTMENTS = [
  { code: "", en: "All Departments", hi: "सभी विभाग" },
  { code: "PWD", en: "PWD (Public Works)", hi: "लोक निर्माण (PWD)" },
  { code: "MC", en: "MC (Municipal Corp.)", hi: "नगर निगम (MC)" },
  { code: "ELEC", en: "ELEC (Electricity)", hi: "बिजली विभाग (ELEC)" },
  { code: "WATER", en: "WATER (Water Board)", hi: "जल बोर्ड (WATER)" },
];

const LEVEL_LABELS = {
  0: "Officer",
  1: "Department head",
  2: "District admin",
  3: "Field audit",
};

function fmtDate(iso) {
  if (!iso) return "—";
  try {
    return new Date(iso).toLocaleString();
  } catch {
    return iso;
  }
}

export default function Officer() {
  const { t } = useLang();
  const [tab, setTab] = useState("tasks");
  const [department, setDepartment] = useState("");
  const [statusFilter, setStatusFilter] = useState("open");
  const [officerName, setOfficerName] = useState("officer_1");
  const [tasks, setTasks] = useState([]);
  const [reviewQueue, setReviewQueue] = useState([]);
  const [reviewDetails, setReviewDetails] = useState({});
  const [reroutePick, setReroutePick] = useState({});
  const [expandedWhy, setExpandedWhy] = useState({});

  const [selectedTask, setSelectedTask] = useState(null);
  const [clusterInfo, setClusterInfo] = useState(null);
  const [escalations, setEscalations] = useState([]);
  const [verificationData, setVerificationData] = useState(null);

  const [evKind, setEvKind] = useState("after");
  const [evFile, setEvFile] = useState(null);
  const [evPreview, setEvPreview] = useState("");
  const [evResult, setEvResult] = useState(null);

  const [rerouteDept, setRerouteDept] = useState("PWD");
  const [escalateReason, setEscalateReason] = useState("");
  const [referDept, setReferDept] = useState("WATER");
  const [referReason, setReferReason] = useState("");
  const [clusterStatus, setClusterStatus] = useState("in_progress");

  const [loading, setLoading] = useState(false);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  useEffect(() => {
    return () => {
      if (evPreview) URL.revokeObjectURL(evPreview);
    };
  }, [evPreview]);

  const loadTasks = async () => {
    setLoading(true);
    setErr("");
    try {
      const list = await api.getTasks({
        department: department || undefined,
        status: statusFilter || undefined,
        sort: "priority",
      });
      setTasks(list);
    } catch (e) {
      setErr(e.message);
    } finally {
      setLoading(false);
    }
  };

  const loadReviewQueue = async () => {
    setLoading(true);
    setErr("");
    try {
      const q = await api.getReviewQueue();
      setReviewQueue(q);
    } catch (e) {
      setErr(e.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (tab === "tasks") loadTasks();
    else loadReviewQueue();
  }, [tab, department, statusFilter]);

  const openTaskDetail = async (taskId) => {
    setErr("");
    setMsg("");
    setEvResult(null);
    try {
      const detail = await api.getTask(taskId);
      setSelectedTask(detail);
      setRerouteDept(detail.department || "PWD");
      const [esc, ver] = await Promise.all([
        api.getTaskEscalations(taskId).catch(() => []),
        api.getVerification(taskId).catch(() => null),
      ]);
      setEscalations(esc);
      setVerificationData(ver);

      if (detail.cluster_id) {
        const cl = await api.getCluster(detail.cluster_id).catch(() => null);
        setClusterInfo(cl);
      } else {
        setClusterInfo(null);
      }
    } catch (e) {
      setErr(e.message);
    }
  };

  const handleRefreshPriority = async () => {
    setErr("");
    setMsg("");
    try {
      const res = await api.refreshPriority();
      setMsg(
        t(
          `Priorities refreshed (${res.updated} tasks checked, ${res.newly_escalated} newly escalated).`,
          `प्राथमिकता अपडेट की गई (${res.updated} कार्य, ${res.newly_escalated} एस्केलेट हुए)।`
        )
      );
      await loadTasks();
    } catch (e) {
      setErr(e.message);
    }
  };

  const handleFileChange = (e) => {
    const f = e.target.files?.[0];
    if (!f) return;
    if (evPreview) URL.revokeObjectURL(evPreview);
    setEvFile(f);
    setEvPreview(URL.createObjectURL(f));
  };

  const handleUploadEvidence = async () => {
    if (!selectedTask || !evFile) return;
    setErr("");
    setMsg("");
    try {
      const res = await api.uploadEvidence(selectedTask.id, { kind: evKind, file: evFile });
      setEvResult(res);
      await openTaskDetail(selectedTask.id);
      await loadTasks();
    } catch (e) {
      setErr(e.message);
    }
  };

  const handleReroute = async () => {
    if (!selectedTask) return;
    setErr("");
    setMsg("");
    try {
      await api.rerouteTask(selectedTask.id, {
        department_code: rerouteDept,
        officer: officerName || "officer_1",
      });
      setMsg(t(`Task rerouted to ${rerouteDept}.`, `कार्य ${rerouteDept} को पुनः भेजा गया।`));
      await openTaskDetail(selectedTask.id);
      await loadTasks();
    } catch (e) {
      setErr(e.message);
    }
  };

  const handleEscalate = async () => {
    if (!selectedTask) return;
    setErr("");
    setMsg("");
    try {
      await api.escalateTask(selectedTask.id, {
        officer: officerName || "officer_1",
        reason: escalateReason,
      });
      setEscalateReason("");
      setMsg(t("Task escalated to higher authority.", "कार्य उच्च अधिकारी को भेजा गया।"));
      await openTaskDetail(selectedTask.id);
      await loadTasks();
    } catch (e) {
      setErr(e.message);
    }
  };

  const handleRefer = async () => {
    if (!selectedTask) return;
    setErr("");
    setMsg("");
    try {
      await api.referTask(selectedTask.id, {
        officer: officerName || "officer_1",
        to_department_code: referDept,
        reason: referReason,
      });
      setReferReason("");
      setMsg(t(`Help requested from ${referDept}.`, `${referDept} विभाग से सहायता माँगी गई।`));
      await openTaskDetail(selectedTask.id);
      await loadTasks();
    } catch (e) {
      setErr(e.message);
    }
  };

  const handleClusterStatusUpdate = async () => {
    if (!clusterInfo) return;
    setErr("");
    setMsg("");
    try {
      const res = await api.setClusterStatus(clusterInfo.id, {
        status: clusterStatus,
        officer: officerName || "officer_1",
      });
      setMsg(t(`Cluster status updated to ${res.status} (${res.updated_tasks} tasks).`, `क्लस्टर स्थिति ${res.status} की गई।`));
      await openTaskDetail(selectedTask.id);
      await loadTasks();
    } catch (e) {
      setErr(e.message);
    }
  };

  const expandReviewItem = async (publicId) => {
    if (reviewDetails[publicId]) return;
    try {
      const detail = await api.getGrievance(publicId);
      setReviewDetails((prev) => ({ ...prev, [publicId]: detail }));
    } catch (e) {
      setErr(e.message);
    }
  };

  const routeReviewTask = async (taskId, publicId) => {
    const dept = reroutePick[taskId] || "PWD";
    setErr("");
    setMsg("");
    try {
      await api.rerouteTask(taskId, {
        department_code: dept,
        officer: officerName || "officer_1",
      });
      setMsg(t(`Task #${taskId} routed to ${dept}.`, `कार्य #${taskId} को ${dept} में भेजा गया।`));
      setReviewDetails((prev) => {
        const copy = { ...prev };
        delete copy[publicId];
        return copy;
      });
      await loadReviewQueue();
    } catch (e) {
      setErr(e.message);
    }
  };

  const assistTasks = selectedTask
    ? tasks.filter((x) => x.related_task_id === selectedTask.id)
    : [];

  return (
    <div>
      <div className="tabs">
        <button
          type="button"
          className={`tab-btn ${tab === "tasks" ? "active" : ""}`}
          onClick={() => setTab("tasks")}
        >
          📋 {t("Department Tasks", "विभागीय कार्य")}
        </button>
        <button
          type="button"
          className={`tab-btn ${tab === "review" ? "active" : ""}`}
          onClick={() => setTab("review")}
        >
          🧐 {t("Review Queue", "समीक्षा कतार")}
        </button>
      </div>

      {err && <div className="alert alert-danger">{err}</div>}
      {msg && <div className="alert alert-ok">{msg}</div>}

      {tab === "tasks" ? (
        <>
          <div className="card">
            <div style={{ display: "flex", gap: "0.65rem", flexWrap: "wrap", alignItems: "center" }}>
              <select
                className="text-input"
                style={{ width: "auto", minWidth: "190px" }}
                value={department}
                onChange={(e) => setDepartment(e.target.value)}
                aria-label="Department filter"
              >
                {DEPARTMENTS.map((d) => (
                  <option key={d.code} value={d.code}>
                    {t(d.en, d.hi)}
                  </option>
                ))}
              </select>

              <select
                className="text-input"
                style={{ width: "auto" }}
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
                aria-label="Status filter"
              >
                <option value="open">{t("Open", "खुले")}</option>
                <option value="">{t("All statuses", "सभी स्थितियाँ")}</option>
                <option value="reopened">{t("Reopened", "पुनः खुले")}</option>
                <option value="closed">{t("Closed", "बंद")}</option>
              </select>

              <input
                type="text"
                className="text-input"
                style={{ width: "150px" }}
                value={officerName}
                onChange={(e) => setOfficerName(e.target.value)}
                placeholder={t("Officer ID", "अधिकारी आईडी")}
              />

              <button type="button" className="btn btn-saffron" onClick={handleRefreshPriority}>
                ↻ {t("Refresh SLA & Priority", "प्राथमिकता रिफ्रेश करें")}
              </button>
            </div>
          </div>

          {loading ? (
            <div className="card">{t("Loading tasks...", "कार्य लोड हो रहे हैं...")}</div>
          ) : tasks.length === 0 ? (
            <div className="card">{t("No tasks found for this filter.", "इस फ़िल्टर के लिए कोई कार्य नहीं मिला।")}</div>
          ) : (
            tasks.map((task) => {
              const bd = task.priority_breakdown || {};
              const showWhy = !!expandedWhy[task.id];
              return (
                <div
                  key={task.id}
                  className="card"
                  style={{
                    borderColor: selectedTask?.id === task.id ? "var(--saffron)" : "var(--border)",
                    borderWidth: selectedTask?.id === task.id ? "2px" : "1px",
                  }}
                >
                  <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: "0.5rem" }}>
                    <div>
                      <strong>
                        {task.public_id}-{task.suffix}
                      </strong>{" "}
                      · {task.category} · <span className="badge">{task.department || "—"}</span>
                    </div>
                    <div style={{ display: "flex", gap: "0.4rem", flexWrap: "wrap" }}>
                      <span className="badge badge-warn">{task.urgency}</span>
                      <span className="badge">
                        {t("Priority", "प्राथमिकता")}: {Number(task.priority_score || 0).toFixed(1)}
                      </span>
                      {task.overdue && (
                        <span className="badge" style={{ background: "var(--danger-bg)", color: "var(--danger)" }}>
                          {t("Overdue", "समय सीमा पार")}
                        </span>
                      )}
                      {task.escalation_level > 0 && (
                        <span className="badge badge-warn">
                          {t("Escalated", "एस्केलेटेड")}: {task.escalation_label || LEVEL_LABELS[task.escalation_level]}
                        </span>
                      )}
                      {task.cluster_id && (
                        <span className="badge badge-ok">Cluster #{task.cluster_id}</span>
                      )}
                    </div>
                  </div>

                  <p style={{ margin: "0.4rem 0" }}>{task.summary}</p>

                  <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "0.5rem", fontSize: "0.88rem", color: "var(--muted)" }}>
                    <span>SLA: {fmtDate(task.sla_due_at)} · {t("Status", "स्थिति")}: {task.status}</span>
                    <div style={{ display: "flex", gap: "0.45rem" }}>
                      <button
                        type="button"
                        className="btn btn-outline"
                        style={{ padding: "0.3rem 0.65rem", fontSize: "0.88rem" }}
                        onClick={() =>
                          setExpandedWhy((prev) => ({ ...prev, [task.id]: !prev[task.id] }))
                        }
                      >
                        {showWhy ? t("Hide why", "छुपाएं") : t("Why?", "क्यों?")}
                      </button>
                      <button
                        type="button"
                        className="btn btn-primary"
                        style={{ padding: "0.3rem 0.75rem", fontSize: "0.88rem" }}
                        onClick={() => openTaskDetail(task.id)}
                      >
                        {t("Open Task", "खोलें")}
                      </button>
                    </div>
                  </div>

                  {showWhy && (
                    <div className="privacy-box" style={{ marginTop: "0.6rem" }}>
                      <strong>{t("Priority Breakdown", "प्राथमिकता विवरण")}:</strong>{" "}
                      Severity: {bd.severity ?? 0} · Cluster: {bd.cluster_bonus ?? 0} · Age: {bd.age_bonus ?? 0} · Recurrence: {bd.recurrence_bonus ?? 0} · Overdue: {bd.overdue_bonus ?? 0}
                    </div>
                  )}
                </div>
              );
            })
          )}

          {selectedTask && (
            <div className="card" style={{ borderTop: "4px solid var(--navy)" }}>
              <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: "0.5rem" }}>
                <h2 style={{ margin: 0 }}>
                  {selectedTask.public_id}-{selectedTask.suffix} ({selectedTask.category})
                </h2>
                <button type="button" className="btn btn-outline" onClick={() => setSelectedTask(null)}>
                  ✕
                </button>
              </div>
              <p>{selectedTask.summary}</p>
              <p style={{ fontSize: "0.92rem", color: "var(--muted)" }}>
                {t("Current level", "वर्तमान स्तर")}: <strong>{selectedTask.escalation_label}</strong> ·{" "}
                {t("Status", "स्थिति")}: <strong>{selectedTask.status}</strong>
              </p>

              {clusterInfo && (
                <div className="privacy-box" style={{ marginBottom: "0.85rem" }}>
                  <strong>
                    {t("Cluster", "क्लस्टर")} #{clusterInfo.id}: {clusterInfo.size}{" "}
                    {t("linked complaints", "जुड़ी हुई शिकायतें")}
                  </strong>
                  <div className="input-row" style={{ marginTop: "0.5rem" }}>
                    <select
                      className="text-input"
                      style={{ width: "auto" }}
                      value={clusterStatus}
                      onChange={(e) => setClusterStatus(e.target.value)}
                    >
                      <option value="in_progress">in_progress</option>
                      <option value="scheduled">scheduled</option>
                      <option value="closed">closed</option>
                    </select>
                    <button type="button" className="btn btn-outline" onClick={handleClusterStatusUpdate}>
                      {t("Update Cluster Status", "क्लस्टर स्थिति बदलें")}
                    </button>
                  </div>
                </div>
              )}

              {/* Evidence Upload & Verification */}
              <div style={{ borderTop: "1px solid var(--border)", paddingTop: "0.75rem", marginTop: "0.75rem" }}>
                <h3 style={{ marginTop: 0 }}>{t("Upload Before / After Evidence", "पहले / बाद की फोटो अपलोड करें")}</h3>
                <div className="input-row" style={{ flexWrap: "wrap" }}>
                  <select
                    className="text-input"
                    style={{ width: "auto" }}
                    value={evKind}
                    onChange={(e) => setEvKind(e.target.value)}
                  >
                    <option value="after">after</option>
                    <option value="before">before</option>
                  </select>
                  <input type="file" accept="image/jpeg,image/png" onChange={handleFileChange} />
                  <button
                    type="button"
                    className="btn btn-primary"
                    disabled={!evFile}
                    onClick={handleUploadEvidence}
                  >
                    {t("Upload & Verify", "अपलोड और सत्यापित करें")}
                  </button>
                </div>
                {evPreview && <img src={evPreview} alt="Evidence preview" className="photo-preview" />}

                {(evResult?.outcome || verificationData?.verification) && (
                  <div
                    className={`alert ${
                      (evResult?.outcome || verificationData?.verification?.outcome) === "approve"
                        ? "alert-ok"
                        : "alert-warn"
                    }`}
                    style={{ marginTop: "0.65rem" }}
                  >
                    <strong>
                      {t("Verification Result", "सत्यापन परिणाम")}:{" "}
                      {(evResult?.outcome || verificationData?.verification?.outcome) === "review"
                        ? t("flagged for review", "समीक्षा के लिए चिह्नित")
                        : evResult?.outcome || verificationData?.verification?.outcome}
                    </strong>
                    <ul style={{ margin: "0.35rem 0 0", paddingLeft: "1.2rem" }}>
                      {(evResult?.reasons || verificationData?.verification?.reasons || []).map((r, i) => (
                        <li key={i}>{r}</li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>

              {/* Reroute */}
              <div style={{ borderTop: "1px solid var(--border)", paddingTop: "0.75rem", marginTop: "0.75rem" }}>
                <h3 style={{ marginTop: 0 }}>{t("Reject & Reroute (Wrong Department)", "गलत विभाग — पुनः भेजें")}</h3>
                <div className="input-row" style={{ flexWrap: "wrap" }}>
                  <select
                    className="text-input"
                    style={{ width: "auto" }}
                    value={rerouteDept}
                    onChange={(e) => setRerouteDept(e.target.value)}
                  >
                    {DEPARTMENTS.filter((d) => d.code).map((d) => (
                      <option key={d.code} value={d.code}>
                        {d.code}
                      </option>
                    ))}
                  </select>
                  <button type="button" className="btn btn-outline" onClick={handleReroute}>
                    {t("Reroute Task", "विभाग बदलें")}
                  </button>
                </div>
              </div>

              {/* Escalate Up */}
              <div style={{ borderTop: "1px solid var(--border)", paddingTop: "0.75rem", marginTop: "0.75rem" }}>
                <h3 style={{ marginTop: 0 }}>{t("Escalate to Higher Authority", "उच्च अधिकारी को एस्केलेट करें")}</h3>
                <div className="input-row" style={{ flexWrap: "wrap" }}>
                  <input
                    type="text"
                    className="text-input"
                    placeholder={t("Reason (required)", "कारण (आवश्यक)")}
                    value={escalateReason}
                    onChange={(e) => setEscalateReason(e.target.value)}
                  />
                  <button type="button" className="btn btn-saffron" onClick={handleEscalate}>
                    {t("Escalate Up", "एस्केलेट करें")}
                  </button>
                </div>
              </div>

              {/* Refer to another department */}
              <div style={{ borderTop: "1px solid var(--border)", paddingTop: "0.75rem", marginTop: "0.75rem" }}>
                <h3 style={{ marginTop: 0 }}>{t("Request Help from Another Department", "दूसरे विभाग से सहायता माँगें")}</h3>
                <div className="input-row" style={{ flexWrap: "wrap" }}>
                  <select
                    className="text-input"
                    style={{ width: "auto" }}
                    value={referDept}
                    onChange={(e) => setReferDept(e.target.value)}
                  >
                    {DEPARTMENTS.filter((d) => d.code && d.code !== selectedTask.department).map((d) => (
                      <option key={d.code} value={d.code}>
                        {d.code}
                      </option>
                    ))}
                  </select>
                  <input
                    type="text"
                    className="text-input"
                    placeholder={t("Reason for assist request (required)", "सहायता का कारण (आवश्यक)")}
                    value={referReason}
                    onChange={(e) => setReferReason(e.target.value)}
                  />
                  <button type="button" className="btn btn-outline" onClick={handleRefer}>
                    {t("Request Help", "सहायता माँगें")}
                  </button>
                </div>
                {assistTasks.length > 0 && (
                  <div style={{ marginTop: "0.5rem" }}>
                    <strong>{t("Linked Assist Tasks", "जुड़े सहायता कार्य")}:</strong>
                    <ul>
                      {assistTasks.map((at) => (
                        <li key={at.id}>
                          {at.public_id}-{at.suffix} ({at.department}) — {at.status}: {at.summary}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>

              {/* Escalation History Timeline */}
              {escalations.length > 0 && (
                <div style={{ borderTop: "1px solid var(--border)", paddingTop: "0.75rem", marginTop: "0.75rem" }}>
                  <h3 style={{ marginTop: 0 }}>{t("Escalation & Referral History", "एस्केलेशन और रेफरल इतिहास")}</h3>
                  <ul style={{ paddingLeft: "1.2rem" }}>
                    {escalations.map((e) => (
                      <li key={e.id} style={{ marginBottom: "0.35rem" }}>
                        <span className="badge">
                          {e.kind === "auto" ? t("Automatic (SLA)", "स्वचालित (SLA)") : e.kind === "manual_up" ? t("Manual", "मैनुअल") : t("Referral", "रेफरल")}
                        </span>{" "}
                        {e.kind === "referral"
                          ? `${e.from_department} → ${e.to_department}`
                          : `${LEVEL_LABELS[e.from_level] || e.from_level} → ${LEVEL_LABELS[e.to_level] || e.to_level}`}{" "}
                        · <em>{e.reason}</em> ({e.actor}, {fmtDate(e.created_at)})
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          )}
        </>
      ) : (
        <div>
          {loading ? (
            <div className="card">{t("Loading review queue...", "समीक्षा कतार लोड हो रही है...")}</div>
          ) : reviewQueue.length === 0 ? (
            <div className="card">{t("No grievances currently flagged for review.", "अभी कोई शिकायत समीक्षा के लिए लंबित नहीं है।")}</div>
          ) : (
            reviewQueue.map((g) => {
              const detail = reviewDetails[g.public_id];
              return (
                <div key={g.id} className="card">
                  <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: "0.5rem" }}>
                    <strong>{g.public_id}</strong>
                    <div style={{ display: "flex", gap: "0.4rem" }}>
                      <span className="badge badge-warn">
                        {t("Confidence", "विश्वास स्कोर")}: {Number(g.overall_confidence || 0).toFixed(2)}
                      </span>
                      <span className="badge badge-warn">{g.review_reason || t("flagged for review", "समीक्षा के लिए चिह्नित")}</span>
                    </div>
                  </div>
                  <p style={{ margin: "0.4rem 0" }}>{g.masked_text}</p>
                  <button
                    type="button"
                    className="btn btn-outline"
                    onClick={() => expandReviewItem(g.public_id)}
                  >
                    {detail ? t("Loaded Tasks", "कार्य लोड किए गए") : t("Inspect & Route Tasks", "कार्य देखें और भेजें")}
                  </button>

                  {detail && (
                    <div style={{ marginTop: "0.65rem" }}>
                      {(detail.tasks || []).map((tk) => (
                        <div key={tk.id} className="input-row" style={{ marginTop: "0.45rem", flexWrap: "wrap" }}>
                          <span style={{ flex: 1 }}>
                            {detail.public_id}-{tk.suffix} ({tk.category}) — {tk.summary}
                          </span>
                          <select
                            className="text-input"
                            style={{ width: "auto" }}
                            value={reroutePick[tk.id] || tk.department || "PWD"}
                            onChange={(e) =>
                              setReroutePick((prev) => ({ ...prev, [tk.id]: e.target.value }))
                            }
                          >
                            {DEPARTMENTS.filter((d) => d.code).map((d) => (
                              <option key={d.code} value={d.code}>
                                {d.code}
                              </option>
                            ))}
                          </select>
                          <button
                            type="button"
                            className="btn btn-primary"
                            onClick={() => routeReviewTask(tk.id, g.public_id)}
                          >
                            {t("Route", "भेजें")}
                          </button>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              );
            })
          )}
        </div>
      )}
    </div>
  );
}
