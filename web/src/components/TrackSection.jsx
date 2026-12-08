import { useState } from "react";
import { api } from "../api";
import { useLang } from "../context/LangContext";

const DEPT_NAMES = {
  PWD: { en: "Public Works", hi: "लोक निर्माण विभाग (PWD)" },
  MC: { en: "Municipal Corporation", hi: "नगर निगम" },
  ELEC: { en: "Electricity Department", hi: "बिजली विभाग" },
  WATER: { en: "Water Board", hi: "जल बोर्ड" },
};

const LEVEL_NAMES = {
  0: { en: "Officer", hi: "अधिकारी" },
  1: { en: "Department head", hi: "विभाग प्रमुख" },
  2: { en: "District admin", hi: "जिला प्रशासन" },
  3: { en: "Field audit", hi: "फील्ड ऑडिट" },
};

export default function TrackSection({ initialId = "" }) {
  const { lang, t } = useLang();
  const [queryId, setQueryId] = useState(initialId);
  const [grievance, setGrievance] = useState(null);
  const [escalationsByTask, setEscalationsByTask] = useState({});
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [confirmMsg, setConfirmMsg] = useState("");

  const deptLabel = (code) => (DEPT_NAMES[code] ? DEPT_NAMES[code][lang] : code || t("Pending review", "समीक्षा लंबित"));
  const levelLabel = (lvl) => (LEVEL_NAMES[lvl] ? LEVEL_NAMES[lvl][lang] : `Level ${lvl}`);

  const lookup = async (e) => {
    if (e) e.preventDefault();
    const id = queryId.trim().toUpperCase();
    if (!id) return;
    setLoading(true);
    setError("");
    setConfirmMsg("");
    try {
      const data = await api.getGrievance(id);
      setGrievance(data);
      const escMap = {};
      await Promise.all(
        (data.tasks || []).map(async (task) => {
          try {
            escMap[task.id] = await api.getTaskEscalations(task.id);
          } catch {
            escMap[task.id] = [];
          }
        })
      );
      setEscalationsByTask(escMap);
    } catch (err) {
      setGrievance(null);
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  const handleConfirm = async (taskId, resolved) => {
    setError("");
    setConfirmMsg("");
    try {
      const res = await api.citizenConfirm(taskId, { resolved });
      setConfirmMsg(
        resolved
          ? t(`Thank you! Confirmation recorded (${res.outcome}).`, `धन्यवाद! आपकी पुष्टि दर्ज हो गई (${res.outcome})।`)
          : t("Issue reopened and flagged for review.", "शिकायत पुनः खोली गई और समीक्षा के लिए भेजी गई।")
      );
      await lookup();
    } catch (err) {
      setError(err.message);
    }
  };

  return (
    <div>
      <form onSubmit={lookup} className="card">
        <label htmlFor="track-id" style={{ fontWeight: 700, display: "block", marginBottom: "0.4rem" }}>
          {t("Enter Complaint ID", "शिकायत आईडी दर्ज करें")}
        </label>
        <div className="input-row">
          <input
            id="track-id"
            className="text-input"
            placeholder="JS-1000"
            value={queryId}
            onChange={(e) => setQueryId(e.target.value)}
          />
          <button type="submit" className="btn btn-primary" disabled={loading}>
            {loading ? t("Checking...", "खोज रहे हैं...") : t("Track", "स्थिति देखें")}
          </button>
        </div>
      </form>

      {error && <div className="alert alert-danger">{error}</div>}
      {confirmMsg && <div className="alert alert-ok">{confirmMsg}</div>}

      {grievance && (
        <div className="card">
          <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: "0.5rem" }}>
            <h3 style={{ margin: 0 }}>{grievance.public_id}</h3>
            <div style={{ display: "flex", gap: "0.4rem" }}>
              <span className={`badge ${grievance.status === "closed" ? "badge-ok" : ""}`}>
                {t("Status", "स्थिति")}: {grievance.status}
              </span>
              {grievance.needs_review && (
                <span className="badge badge-warn">{t("Flagged for review", "समीक्षा के लिए चिह्नित")}</span>
              )}
            </div>
          </div>
          {grievance.location_text && (
            <p style={{ color: "var(--muted)", margin: "0.4rem 0 0.8rem" }}>
              📍 {grievance.location_text}
            </p>
          )}

          {(grievance.tasks || []).map((task) => {
            const history = escalationsByTask[task.id] || [];
            return (
              <div
                key={task.id}
                style={{
                  border: "1px solid var(--border)",
                  borderRadius: "10px",
                  padding: "0.85rem",
                  marginTop: "0.75rem",
                }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: "0.5rem" }}>
                  <strong>
                    {grievance.public_id}-{task.suffix}: {task.category}
                  </strong>
                  <span className="badge">{deptLabel(task.department)}</span>
                </div>
                <p style={{ margin: "0.35rem 0" }}>{task.summary}</p>
                <div style={{ display: "flex", gap: "0.4rem", flexWrap: "wrap", fontSize: "0.88rem" }}>
                  <span className="badge">{t("Status", "स्थिति")}: {task.status}</span>
                  <span className="badge">{t("Urgency", "तात्कालिकता")}: {task.urgency}</span>
                  {task.escalation_level > 0 && (
                    <span className="badge badge-warn">
                      {t(`Escalated to ${levelLabel(task.escalation_level)}`, `${levelLabel(task.escalation_level)} को भेजा गया`)}
                    </span>
                  )}
                </div>

                {history.length > 0 && (
                  <ul style={{ margin: "0.5rem 0 0", paddingLeft: "1.2rem", fontSize: "0.9rem", color: "var(--muted)" }}>
                    {history.map((h) => (
                      <li key={h.id}>
                        {h.kind === "referral"
                          ? t(
                              `${deptLabel(h.from_department)} asked ${deptLabel(h.to_department)} to help`,
                              `${deptLabel(h.from_department)} ने ${deptLabel(h.to_department)} से सहायता माँगी`
                            )
                          : t(
                              `Escalated to ${levelLabel(h.to_level)} (${h.reason})`,
                              `${levelLabel(h.to_level)} स्तर पर भेजा गया (${h.reason})`
                            )}
                      </li>
                    ))}
                  </ul>
                )}

                {task.status !== "closed" && (
                  <div style={{ marginTop: "0.75rem", display: "flex", gap: "0.5rem", flexWrap: "wrap" }}>
                    <button
                      type="button"
                      className="btn btn-ok"
                      onClick={() => handleConfirm(task.id, true)}
                    >
                      ✓ {t("Resolved", "समस्या हल हो गई")}
                    </button>
                    <button
                      type="button"
                      className="btn btn-danger"
                      onClick={() => handleConfirm(task.id, false)}
                    >
                      ✕ {t("Not resolved", "अभी हल नहीं हुई")}
                    </button>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
