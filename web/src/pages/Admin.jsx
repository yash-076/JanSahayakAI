import { useEffect, useState } from "react";
import { CircleMarker, MapContainer, Popup, TileLayer, Tooltip } from "react-leaflet";
import { api } from "../api";
import { useLang } from "../context/LangContext";

const CATEGORY_COLORS = {
  pothole: "#b42318",
  road_damage: "#d97706",
  drain_blockage: "#0e7490",
  garbage: "#65a30d",
  sewage: "#7c3aed",
  streetlight: "#eab308",
  power_fault: "#dc2626",
  water_supply: "#2563eb",
  water_leak: "#0284c7",
  other: "#475569",
};

const LEVEL_NAMES = {
  1: "Department head",
  2: "District admin",
  3: "Field audit",
};

export default function Admin() {
  const { t } = useLang();
  const [tab, setTab] = useState("map");
  const [officerName, setOfficerName] = useState("admin_1");

  const [stats, setStats] = useState(null);
  const [clusters, setClusters] = useState([]);
  const [soloTasks, setSoloTasks] = useState([]);
  const [clusterDetails, setClusterDetails] = useState({});
  const [alerts, setAlerts] = useState([]);
  const [topTasks, setTopTasks] = useState([]);
  const [escalated, setEscalated] = useState([]);
  const [escHistories, setEscHistories] = useState({});
  const [reviewQueue, setReviewQueue] = useState([]);
  const [auditRows, setAuditRows] = useState([]);
  const [auditEntity, setAuditEntity] = useState("");
  const [auditAction, setAuditAction] = useState("");

  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  const loadOverview = async () => {
    setErr("");
    try {
      const [st, cl, tk] = await Promise.all([
        api.getDepartmentStats(),
        api.getClusters(),
        api.getTasks(),
      ]);
      setStats(st);
      setClusters(cl);
      setSoloTasks(
        (tk || []).filter((item) => item.cluster_id == null && item.lat != null && item.lng != null)
      );
    } catch (e) {
      setErr(e.message);
    }
  };

  const loadTab = async (activeTab) => {
    setErr("");
    try {
      if (activeTab === "rootcause") {
        setAlerts(await api.getRootcauseAlerts());
      } else if (activeTab === "performance") {
        const [st, tk, esc] = await Promise.all([
          api.getDepartmentStats(),
          api.getTasks({ status: "open", sort: "priority" }),
          api.getEscalated(),
        ]);
        setStats(st);
        setTopTasks(tk.slice(0, 10));
        setEscalated(esc);
        const histMap = {};
        await Promise.all(
          esc.slice(0, 15).map(async (item) => {
            try {
              histMap[item.id] = await api.getTaskEscalations(item.id);
            } catch {
              histMap[item.id] = [];
            }
          })
        );
        setEscHistories(histMap);
      } else if (activeTab === "audit") {
        const [rq, aud] = await Promise.all([
          api.getReviewQueue(),
          api.getAudit({
            entity: auditEntity || undefined,
            action: auditAction || undefined,
          }),
        ]);
        setReviewQueue(rq);
        setAuditRows(aud);
      }
    } catch (e) {
      setErr(e.message);
    }
  };

  useEffect(() => {
    loadOverview();
  }, []);

  useEffect(() => {
    loadTab(tab);
  }, [tab]);

  const fetchClusterDetail = async (cid) => {
    if (clusterDetails[cid]) return;
    try {
      const d = await api.getCluster(cid);
      setClusterDetails((prev) => ({ ...prev, [cid]: d }));
    } catch (e) {
      setErr(e.message);
    }
  };

  const handleRunDetection = async () => {
    setBusy(true);
    setErr("");
    setMsg("");
    try {
      const res = await api.runRootcause();
      setMsg(
        t(
          `Root-cause detection complete: ${res.alerts_upserted} alert(s) upserted.`,
          `मूल कारण जांच पूरी हुई: ${res.alerts_upserted} अलर्ट मिले।`
        )
      );
      setAlerts(await api.getRootcauseAlerts());
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const handleAlertDecision = async (alertId, decision) => {
    setErr("");
    setMsg("");
    try {
      await api.decideRootcauseAlert(alertId, {
        decision,
        officer: officerName || "admin_1",
        note: `${decision}ed via Admin console`,
      });
      setMsg(t(`Alert #${alertId} ${decision}ed.`, `अलर्ट #${alertId} पर निर्णय दर्ज किया गया।`));
      setAlerts(await api.getRootcauseAlerts());
    } catch (e) {
      setErr(e.message);
    }
  };

  const handleRunSlaCheck = async () => {
    setBusy(true);
    setErr("");
    setMsg("");
    try {
      const res = await api.refreshPriority();
      setMsg(
        t(
          `SLA check complete: ${res.updated} open tasks refreshed, ${res.newly_escalated} newly escalated.`,
          `SLA जांच पूरी: ${res.updated} कार्य अपडेट, ${res.newly_escalated} नए एस्केलेट हुए।`
        )
      );
      await loadTab("performance");
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  const handleAuditFilter = async (e) => {
    e.preventDefault();
    await loadTab("audit");
  };

  const impact = stats?.impact;
  const escalatedByLevel = [1, 2, 3].map((lvl) => ({
    level: lvl,
    label: LEVEL_NAMES[lvl],
    items: escalated.filter((x) => x.escalation_level === lvl),
  }));

  return (
    <div>
      {impact && (
        <div className="card" style={{ borderLeft: "5px solid var(--saffron)" }}>
          <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: "0.75rem" }}>
            <div>
              <strong>{t("Complaints", "कुल शिकायतें")}:</strong> {impact.total_complaints} →{" "}
              <strong>{t("Work Orders", "कार्य आदेश")}:</strong> {impact.work_orders_after_clustering}{" "}
              <span className="badge badge-ok">
                {impact.duplicate_reduction_pct}% {t("duplicate reduction", "डुप्लिकेट कमी")}
              </span>
            </div>
            <div>
              <span className="badge">{t("Auto-routed", "ऑटो-रूट")}: {impact.auto_routed}</span>{" "}
              <span className="badge badge-warn">{t("Sent to review", "समीक्षा हेतु")}: {impact.sent_to_review}</span>
            </div>
          </div>
        </div>
      )}

      <div className="tabs" style={{ flexWrap: "wrap" }}>
        <button type="button" className={`tab-btn ${tab === "map" ? "active" : ""}`} onClick={() => setTab("map")}>
          🗺️ {t("Hotspot Map", "हॉटस्पॉट मानचित्र")}
        </button>
        <button type="button" className={`tab-btn ${tab === "clusters" ? "active" : ""}`} onClick={() => setTab("clusters")}>
          🔗 {t("Clusters", "क्लस्टर")}
        </button>
        <button type="button" className={`tab-btn ${tab === "rootcause" ? "active" : ""}`} onClick={() => setTab("rootcause")}>
          🔎 {t("Root Cause", "मूल कारण")}
        </button>
        <button type="button" className={`tab-btn ${tab === "performance" ? "active" : ""}`} onClick={() => setTab("performance")}>
          📊 {t("Performance & SLA", "प्रदर्शन व SLA")}
        </button>
        <button type="button" className={`tab-btn ${tab === "audit" ? "active" : ""}`} onClick={() => setTab("audit")}>
          🧾 {t("Review & Audit", "समीक्षा व ऑडिट")}
        </button>
      </div>

      {err && <div className="alert alert-danger">{err}</div>}
      {msg && <div className="alert alert-ok">{msg}</div>}

      {tab === "map" && (
        <div className="card">
          <h2 style={{ marginTop: 0 }}>{t("Civic Hotspot & Cluster Map", "नागरिक हॉटस्पॉट और क्लस्टर मानचित्र")}</h2>
          <div style={{ display: "flex", gap: "0.4rem", flexWrap: "wrap", marginBottom: "0.6rem" }}>
            {Object.entries(CATEGORY_COLORS).map(([cat, col]) => (
              <span key={cat} className="badge" style={{ borderLeft: `6px solid ${col}` }}>
                {cat}
              </span>
            ))}
          </div>
          <div className="map-box" style={{ height: "400px" }}>
            <MapContainer center={[26.4499, 80.3319]} zoom={12} style={{ height: "100%", width: "100%" }}>
              <TileLayer attribution="&copy; OpenStreetMap" url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" />
              {clusters
                .filter((c) => c.centroid && c.centroid.lat != null && c.centroid.lng != null)
                .map((c) => {
                  const color = CATEGORY_COLORS[c.category] || CATEGORY_COLORS.other;
                  const detail = clusterDetails[c.id];
                  return (
                    <CircleMarker
                      key={c.id}
                      center={[c.centroid.lat, c.centroid.lng]}
                      radius={Math.min(12 + c.size * 1.5, 34)}
                      pathOptions={{ color, fillColor: color, fillOpacity: 0.55 }}
                      eventHandlers={{ click: () => fetchClusterDetail(c.id) }}
                    >
                      <Tooltip permanent direction="center">
                        <strong>{c.size}</strong>
                      </Tooltip>
                      <Popup>
                        <div>
                          <strong>Cluster #{c.id} · {c.category}</strong>
                          <div>{t("Linked complaints", "जुड़ी शिकायतें")}: {c.size}</div>
                          {detail ? (
                            <ul style={{ margin: "0.35rem 0 0", paddingLeft: "1rem", maxHeight: "140px", overflowY: "auto" }}>
                              {detail.tasks.map((tk) => (
                                <li key={tk.task_id}>
                                  {tk.public_id}-{tk.suffix} ({tk.status})
                                </li>
                              ))}
                            </ul>
                          ) : (
                            <div>{t("Loading linked IDs...", "आईडी लोड हो रहे हैं...")}</div>
                          )}
                        </div>
                      </Popup>
                    </CircleMarker>
                  );
                })}
              {soloTasks.map((tk) => {
                const color = CATEGORY_COLORS[tk.category] || CATEGORY_COLORS.other;
                return (
                  <CircleMarker
                    key={`task-${tk.id}`}
                    center={[tk.lat, tk.lng]}
                    radius={8}
                    pathOptions={{ color, fillColor: color, fillOpacity: 0.65 }}
                  >
                    <Popup>
                      <div>
                        <strong>
                          {tk.public_id}-{tk.suffix} · {tk.category}
                        </strong>
                        <div>{tk.summary}</div>
                        <div style={{ fontSize: "0.85em", marginTop: "0.25rem" }}>
                          {tk.department} · {tk.urgency} · {tk.status}
                        </div>
                      </div>
                    </Popup>
                  </CircleMarker>
                );
              })}
            </MapContainer>
          </div>
        </div>
      )}

      {tab === "clusters" && (
        <div>
          {clusters.length === 0 ? (
            <div className="card">{t("No clusters formed yet.", "अभी कोई क्लस्टर नहीं बना है।")}</div>
          ) : (
            clusters.map((c) => {
              const detail = clusterDetails[c.id];
              return (
                <div key={c.id} className="card">
                  <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: "0.5rem" }}>
                    <strong>
                      Cluster #{c.id} · {c.category} ({c.department_code})
                    </strong>
                    <div style={{ display: "flex", gap: "0.4rem" }}>
                      <span className="badge badge-ok">{c.size} {t("complaints", "शिकायतें")}</span>
                      <span className="badge">{c.status}</span>
                    </div>
                  </div>
                  {(c.sample_summaries || []).length > 0 && (
                    <p style={{ color: "var(--muted)", margin: "0.4rem 0" }}>{c.sample_summaries[0]}</p>
                  )}
                  <button type="button" className="btn btn-outline" onClick={() => fetchClusterDetail(c.id)}>
                    {detail ? t("Linked Complaints Loaded", "जुड़ी शिकायतें नीचे देखें") : t("Show Linked Complaints", "जुड़ी शिकायतें दिखाएं")}
                  </button>
                  {detail && (
                    <ul style={{ marginTop: "0.6rem" }}>
                      {detail.tasks.map((tk) => (
                        <li key={tk.task_id}>
                          <strong>{tk.public_id}-{tk.suffix}</strong> · {tk.status} · {tk.summary}
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              );
            })
          )}
        </div>
      )}

      {tab === "rootcause" && (
        <div>
          <div className="card" style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "0.5rem" }}>
            <div className="input-row" style={{ width: "auto" }}>
              <input
                type="text"
                className="text-input"
                style={{ width: "150px" }}
                value={officerName}
                onChange={(e) => setOfficerName(e.target.value)}
                placeholder={t("Officer ID", "अधिकारी आईडी")}
              />
              <button type="button" className="btn btn-saffron" disabled={busy} onClick={handleRunDetection}>
                {busy ? "..." : "🔎 " + t("Run Detection", "मूल कारण जांच चलाएं")}
              </button>
            </div>
            <span className="badge badge-warn">{t("AI-generated suggestion: officer to confirm", "एआई-जनित सुझाव: अधिकारी पुष्टि करें")}</span>
          </div>

          {alerts.length === 0 ? (
            <div className="card">{t("No root-cause alerts yet. Click 'Run Detection'.", "अभी कोई अलर्ट नहीं है। 'मूल कारण जांच चलाएं' दबाएं।")}</div>
          ) : (
            alerts.map((a) => (
              <div key={a.id} className="card">
                <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: "0.5rem" }}>
                  <strong>{a.asset_ref} · {a.category}</strong>
                  <div style={{ display: "flex", gap: "0.4rem" }}>
                    <span className="badge">{t("Score", "स्कोर")}: {Number(a.score || 0).toFixed(1)}</span>
                    <span className={`badge ${a.status === "accepted" ? "badge-ok" : a.status === "rejected" ? "badge-warn" : ""}`}>
                      {a.status}
                    </span>
                  </div>
                </div>
                <p style={{ margin: "0.4rem 0", fontSize: "0.88rem", color: "var(--muted)" }}>
                  <em>{a.ai_label || "AI-generated suggestion: officer to confirm"}</em>
                </p>
                <p style={{ margin: "0.35rem 0" }}><strong>{t("Hypothesis", "परिकल्पना")}:</strong> {a.hypothesis}</p>
                <p style={{ margin: "0.35rem 0" }}><strong>{t("Recommendation", "सुझाव")}:</strong> {a.recommendation}</p>
                {a.caveats && <p style={{ margin: "0.35rem 0", color: "var(--muted)" }}><strong>{t("Caveats", "सीमाएं")}:</strong> {a.caveats}</p>}
                {a.evidence_summary && (
                  <p style={{ fontSize: "0.88rem", color: "var(--muted)" }}>
                    {t("Repeat repairs", "दोहराई गई मरम्मत")}: {a.evidence_summary.repeat_repairs ?? 0} ·{" "}
                    {t("Unique complaints", "शिकायतें")}: {a.evidence_summary.unique_complaints ?? 0} ·{" "}
                    {t("Citizens affected", "प्रभावित नागरिक")}: {a.evidence_summary.citizens_affected ?? 0}
                  </p>
                )}
                <div style={{ display: "flex", gap: "0.5rem", marginTop: "0.6rem" }}>
                  <button type="button" className="btn btn-ok" onClick={() => handleAlertDecision(a.id, "accept")}>
                    ✓ {t("Accept", "स्वीकार करें")}
                  </button>
                  <button type="button" className="btn btn-danger" onClick={() => handleAlertDecision(a.id, "reject")}>
                    ✕ {t("Reject", "अस्वीकार करें")}
                  </button>
                </div>
              </div>
            ))
          )}
        </div>
      )}

      {tab === "performance" && (
        <div>
          <div className="card">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "0.5rem", marginBottom: "0.75rem" }}>
              <h2 style={{ margin: 0 }}>{t("Department Performance", "विभागीय प्रदर्शन")}</h2>
              <button type="button" className="btn btn-saffron" disabled={busy} onClick={handleRunSlaCheck}>
                ↻ {t("Run SLA check", "SLA जांच चलाएं")}
              </button>
            </div>
            <div style={{ overflowX: "auto" }}>
              <table style={{ width: "100%", borderCollapse: "collapse", textAlign: "left" }}>
                <thead>
                  <tr style={{ borderBottom: "2px solid var(--border)" }}>
                    <th>{t("Dept", "विभाग")}</th>
                    <th>{t("Open", "खुले")}</th>
                    <th>{t("Closed", "बंद")}</th>
                    <th>{t("Reopen %", "पुनः खुलने %")}</th>
                    <th>{t("Overdue", "समय पार")}</th>
                    <th>{t("SLA Adherence", "SLA पालन")}</th>
                  </tr>
                </thead>
                <tbody>
                  {(stats?.departments || []).map((d) => (
                    <tr key={d.department_code} style={{ borderBottom: "1px solid var(--border)" }}>
                      <td style={{ padding: "0.5rem 0.25rem" }}><strong>{d.department_code}</strong> ({d.department_name})</td>
                      <td>{d.open_count}</td>
                      <td>{d.closed_count}</td>
                      <td>{d.reopen_rate_pct}%</td>
                      <td>{d.overdue_count}</td>
                      <td><strong>{d.sla_adherence_pct}%</strong></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <div className="card">
            <h3 style={{ marginTop: 0 }}>{t("Top Priority Open Tasks", "शीर्ष प्राथमिकता वाले खुले कार्य")}</h3>
            {topTasks.map((tk) => (
              <div key={tk.id} style={{ display: "flex", justifyContent: "space-between", padding: "0.4rem 0", borderBottom: "1px solid var(--border)", flexWrap: "wrap", gap: "0.4rem" }}>
                <span><strong>{tk.public_id}-{tk.suffix}</strong> ({tk.department}) · {tk.summary}</span>
                <span>
                  <span className="badge">{Number(tk.priority_score || 0).toFixed(1)}</span>{" "}
                  {tk.overdue && <span className="badge badge-warn">{t("Overdue", "समय पार")}</span>}
                </span>
              </div>
            ))}
          </div>

          <div className="card">
            <h3 style={{ marginTop: 0 }}>{t("Escalated Tasks by Level", "स्तर के अनुसार एस्केलेटेड कार्य")}</h3>
            {escalatedByLevel.map((grp) => (
              <div key={grp.level} style={{ marginBottom: "0.75rem" }}>
                <strong>Level {grp.level}: {grp.label} ({grp.items.length})</strong>
                {grp.items.length > 0 && (
                  <ul>
                    {grp.items.map((item) => {
                      const hist = escHistories[item.id] || [];
                      const lastKind = hist.length > 0 ? hist[hist.length - 1].kind : "auto";
                      return (
                        <li key={item.id}>
                          <strong>{item.public_id}-{item.suffix}</strong> ({item.department}) · Priority {Number(item.priority_score || 0).toFixed(1)}{" "}
                          <span className="badge">{lastKind === "auto" ? "Auto (SLA)" : "Manual"}</span>
                        </li>
                      );
                    })}
                  </ul>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {tab === "audit" && (
        <div>
          <div className="card">
            <h3 style={{ marginTop: 0 }}>{t("Human Review Queue", "मानव समीक्षा कतार")} ({reviewQueue.length})</h3>
            {reviewQueue.map((g) => (
              <div key={g.id} style={{ padding: "0.45rem 0", borderBottom: "1px solid var(--border)" }}>
                <strong>{g.public_id}</strong> · <span className="badge badge-warn">{g.review_reason}</span>
                <div>{g.masked_text}</div>
              </div>
            ))}
          </div>

          <div className="card">
            <h3 style={{ marginTop: 0 }}>{t("Audit Log", "ऑडिट लॉग")}</h3>
            <form onSubmit={handleAuditFilter} className="input-row" style={{ marginBottom: "0.75rem", flexWrap: "wrap" }}>
              <input
                type="text"
                className="text-input"
                style={{ width: "160px" }}
                placeholder={t("Entity (e.g. task, grievance)", "इकाई (जैसे task)")}
                value={auditEntity}
                onChange={(e) => setAuditEntity(e.target.value)}
              />
              <input
                type="text"
                className="text-input"
                style={{ width: "180px" }}
                placeholder={t("Action (e.g. routed)", "क्रिया (जैसे routed)")}
                value={auditAction}
                onChange={(e) => setAuditAction(e.target.value)}
              />
              <button type="submit" className="btn btn-primary">{t("Filter", "फ़िल्टर")}</button>
            </form>
            <div style={{ maxHeight: "360px", overflowY: "auto" }}>
              {auditRows.map((row) => (
                <div key={row.id} style={{ padding: "0.4rem 0", borderBottom: "1px solid var(--border)", fontSize: "0.9rem" }}>
                  <span className="badge">{row.action}</span>{" "}
                  <strong>{row.entity}:{row.entity_id}</strong> by <em>{row.actor}</em>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
