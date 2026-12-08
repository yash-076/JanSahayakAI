import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { MapContainer, TileLayer, CircleMarker, Popup } from "react-leaflet";
import { api } from "../../api";
import { useLang } from "../../context/LangContext";
import TrendChart from "../../components/TrendChart";
import {
  Badge,
  Drawer,
  Empty,
  Icon,
  Loading,
  Notice,
  PageHeading,
  Stat,
  Status,
  dateTime,
  humanize,
} from "../../components/UI";
import AdminOverview from "./AdminOverview";
import PeriodicRCA from "./PeriodicRCA";
export default function Admin({ initialTab = "overview" }) {
  if (initialTab === "overview") return <AdminOverview />;
  if (initialTab === "rootcause") return <PeriodicRCA />;
  return <LegacyAdmin initialTab={initialTab} />;
}
function LegacyAdmin({ initialTab }) {
  const navigate = useNavigate();
  const { t } = useLang();
  const [tab] = useState(initialTab),
    [data, setData] = useState(null),
    [catalog, setCatalog] = useState({ districts: [], categories: [] }),
    [district, setDistrict] = useState(""),
    [category, setCategory] = useState(""),
    [days, setDays] = useState(14),
    [clusters, setClusters] = useState([]),
    [alerts, setAlerts] = useState([]),
    [audit, setAudit] = useState([]),
    [selected, setSelected] = useState(null),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [auditQuery, setAuditQuery] = useState(""),
    [officer, setOfficer] = useState("admin_1"),
    [decisionNote, setDecisionNote] = useState("");
  const load = async () => {
    setBusy(true);
    setError("");
    try {
      if (tab === "overview") {
        const [overview, options] = await Promise.all([
          api.overview({ district, category, days }),
          api.catalog(),
        ]);
        setData(overview);
        setCatalog(options);
      }
      if (tab === "clusters") setClusters(await api.getClusters());
      if (tab === "rootcause") setAlerts(await api.getRootcauseAlerts());
      if (tab === "audit") setAudit(await api.getAudit({ limit: 200 }));
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };
  useEffect(() => {
    load();
  }, [tab, district, category, days]);
  const inspect = async (id) => {
    try {
      setSelected(await api.getCluster(id));
    } catch (e) {
      setError(e.message);
    }
  };
  const runDetection = async () => {
    setBusy(true);
    setError("");
    try {
      await api.runRootcause();
      setAlerts(await api.getRootcauseAlerts());
      setNotice(
        t(
          "Recurrence detection finished. Suggestions need officer confirmation.",
          "आवर्ती समस्याओं की जांच पूरी हुई। सुझावों पर अधिकारी की पुष्टि जरूरी है।",
        ),
      );
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };
  const decide = async (id, decision) => {
    setBusy(true);
    setError("");
    try {
      await api.decideRootcauseAlert(id, {
        decision,
        officer,
        note: decisionNote,
      });
      setAlerts(await api.getRootcauseAlerts());
      setNotice(
        t("Decision recorded in the audit trail.", "निर्णय ऑडिट में दर्ज हुआ।"),
      );
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <PageHeading
        eyebrow={t("OPERATIONS INTELLIGENCE", "प्रशासनिक विश्लेषण")}
        title={t(
          "See the patterns. Improve the response.",
          "रुझान समझें। सेवा बेहतर करें।",
        )}
        description={t(
          "A shared view of service demand, backlogs, and recurring problems.",
          "सेवा मांग, लंबित कार्य और बार-बार आने वाली समस्याओं का साझा दृश्य।",
        )}
        actions={
          <button className="btn btn-outline" disabled={busy} onClick={load}>
            <Icon name="refresh" />
            {t("Refresh data", "डेटा अपडेट करें")}
          </button>
        }
      />
      <div className="section-tabs">
        {[
          ["overview", t("Overview", "सारांश")],
          ["clusters", t("Related complaints", "संबंधित शिकायतें")],
          ["rootcause", t("Root-cause analysis", "मूल कारण विश्लेषण")],
          ["audit", t("Audit trail", "ऑडिट रिकॉर्ड")],
        ].map(([value, label]) => (
          <button
            className={tab === value ? "active" : ""}
            onClick={() =>
              navigate(
                {
                  overview: "/admin",
                  clusters: "/admin/clusters",
                  rootcause: "/admin/patterns",
                  audit: "/admin/audit",
                }[value],
              )
            }
            key={value}
          >
            {label}
          </button>
        ))}
      </div>
      <Notice tone="error">{error}</Notice>
      <Notice tone="success">{notice}</Notice>
      {tab === "overview" && (
        <>
          <div className="filter-row">
            <label>
              {t("District", "जिला")}
              <select
                value={district}
                onChange={(e) => setDistrict(e.target.value)}
              >
                <option value="">{t("All districts", "सभी जिले")}</option>
                {catalog.districts.map((d) => (
                  <option key={d}>{d}</option>
                ))}
              </select>
            </label>
            <label>
              {t("Category", "श्रेणी")}
              <select
                value={category}
                onChange={(e) => setCategory(e.target.value)}
              >
                <option value="">{t("All categories", "सभी श्रेणियां")}</option>
                {catalog.categories.map((c) => (
                  <option key={c} value={c}>
                    {humanize(c)}
                  </option>
                ))}
              </select>
            </label>
            <label>
              {t("Trend window", "रुझान अवधि")}
              <select
                value={days}
                onChange={(e) => setDays(Number(e.target.value))}
              >
                <option value={14}>14 days</option>
                <option value={30}>30 days</option>
                <option value={90}>90 days</option>
              </select>
            </label>
            <span className="filter-caption">
              {t("Task counts · current filters", "कार्य संख्या · चुने हुए फ़िल्टर")}
            </span>
          </div>
          {busy && !data ? (
            <Loading />
          ) : (
            data && (
              <>
                <div className="stats-grid">
                  <Stat
                    label={t("Total tasks", "कुल कार्य")}
                    value={data.total}
                    note={t(
                      "All recorded tasks in this cohort",
                      "चुने हुए समूह के सभी कार्य",
                    )}
                    icon="inbox"
                  />
                  <Stat
                    label={t("Active backlog", "लंबित कार्य")}
                    value={data.open}
                    note={`${data.closed} ${t("recorded closed", "बंद दर्ज")}`}
                    icon="layers"
                  />
                  <Stat
                    label={t("Overdue tasks", "समय सीमा पार")}
                    value={data.overdue}
                    note={t("Past the configured SLA", "तय समय सीमा से अधिक")}
                    icon="clock"
                    tone="red"
                  />
                  <Stat
                    label={t("Linked reports", "जुड़ी हुई रिपोर्ट")}
                    value={data.linked}
                    note={t(
                      "Connected to related-issue clusters",
                      "संबंधित समस्याओं के समूह में",
                    )}
                    icon="people"
                  />
                </div>
                <div className="analytics-grid">
                  <section className="panel">
                    <div className="panel-heading">
                      <div>
                        <h2>{t("Demand & resolution", "मांग और समाधान")}</h2>
                        <p>
                          {t(
                            "Daily task arrivals and recorded closures",
                            "प्रतिदिन आए और बंद हुए कार्य",
                          )}
                        </p>
                      </div>
                      <Badge>{days} days</Badge>
                    </div>
                    <TrendChart
                      data={data.trend}
                      receivedLabel={t("Received", "आए")}
                      resolvedLabel={t("Resolved", "बंद हुए")}
                    />
                  </section>
                  <section className="panel">
                    <div className="panel-heading">
                      <div>
                        <h2>{t("Backlog age", "लंबित कार्यों की उम्र")}</h2>
                        <p>
                          {t(
                            "How long active tasks have waited",
                            "सक्रिय कार्य कब से लंबित हैं",
                          )}
                        </p>
                      </div>
                      <Icon name="clock" />
                    </div>
                    <div className="age-chart">
                      {data.backlog_age.map((row) => (
                        <div key={row.label}>
                          <div>
                            <span>{row.label}</span>
                            <strong>{row.count}</strong>
                          </div>
                          <div className="bar-track">
                            <span
                              style={{
                                width: `${(row.count / Math.max(1, data.open)) * 100}%`,
                              }}
                            />
                          </div>
                        </div>
                      ))}
                    </div>
                    <p className="caption">
                      {t(
                        "Includes every active task in the selected district and category.",
                        "चुने जिले और श्रेणी के सभी सक्रिय कार्य शामिल हैं।",
                      )}
                    </p>
                  </section>
                </div>
                <div className="analytics-grid">
                  <section className="panel table-panel">
                    <div className="panel-heading">
                      <div>
                        <h2>{t("Department workload", "विभागीय कार्यभार")}</h2>
                        <p>
                          {t(
                            "Where attention and capacity are needed",
                            "जहां ध्यान और क्षमता की जरूरत है",
                          )}
                        </p>
                      </div>
                    </div>
                    <div className="table-scroll">
                      <table>
                        <thead>
                          <tr>
                            <th>{t("Department", "विभाग")}</th>
                            <th>{t("Active", "सक्रिय")}</th>
                            <th>{t("Overdue", "सीमा पार")}</th>
                            <th>{t("Review", "समीक्षा")}</th>
                          </tr>
                        </thead>
                        <tbody>
                          {data.departments.map((row) => (
                            <tr key={row.department}>
                              <td>
                                <Badge>{row.department}</Badge>
                              </td>
                              <td>{row.open}</td>
                              <td className={row.overdue ? "danger-text" : ""}>
                                {row.overdue}
                              </td>
                              <td>{row.review}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                    {!data.departments.length && (
                      <Empty
                        title={t(
                          "No tasks in this cohort",
                          "इस समूह में कोई कार्य नहीं",
                        )}
                      />
                    )}
                  </section>
                  <section className="panel">
                    <div className="panel-heading">
                      <div>
                        <h2>{t("Emerging demand", "बढ़ती हुई मांग")}</h2>
                        <p>
                          {t(
                            "This week compared with last week",
                            "इस सप्ताह की पिछले सप्ताह से तुलना",
                          )}
                        </p>
                      </div>
                      <span className="stat-icon amber">
                        <Icon name="chart" />
                      </span>
                    </div>
                    {data.spikes.length ? (
                      data.spikes.map((spike) => (
                        <div className="spike-row" key={spike.category}>
                          <div>
                            <strong>{humanize(spike.category)}</strong>
                            <p>
                              {spike.recent} {t("this week", "इस सप्ताह")} ·{" "}
                              {spike.previous}{" "}
                              {t("previous week", "पिछले सप्ताह")}
                            </p>
                          </div>
                          <Badge tone="amber">
                            {spike.change_percent === null
                              ? t("New demand", "नई मांग")
                              : `+${spike.change_percent}%`}
                          </Badge>
                        </div>
                      ))
                    ) : (
                      <Empty
                        title={t("No notable spikes", "कोई बड़ा उछाल नहीं")}
                        description={t(
                          "At least 3 tasks and a 50% increase trigger a flag.",
                          "कम से कम 3 कार्य और 50% वृद्धि पर संकेत मिलता है।",
                        )}
                      />
                    )}
                    <p className="caption">
                      {t(
                        "A demand signal, not a seasonal forecast. Longer history is needed for seasonal analysis.",
                        "यह मांग का संकेत है, मौसमी पूर्वानुमान नहीं।",
                      )}
                    </p>
                  </section>
                </div>
                <section className="panel">
                  <div className="panel-heading">
                    <div>
                      <h2>{t("Seasonal context", "मौसमी संदर्भ")}</h2>
                      <p>
                        {t(
                          "Equal month-to-date windows, compared with the prior year",
                          "पिछले साल की समान अवधि से इस महीने की तुलना",
                        )}
                      </p>
                    </div>
                    <Badge>{t("History-dependent", "इतिहास पर आधारित")}</Badge>
                  </div>
                  {data.seasonal?.available ? (
                    data.seasonal.comparisons.map((row) => (
                      <div className="spike-row" key={row.category}>
                        <div>
                          <strong>{humanize(row.category)}</strong>
                          <p>
                            {row.current} {t("this year", "इस साल")} ·{" "}
                            {row.previous} {t("prior year", "पिछले साल")}
                          </p>
                        </div>
                        <Badge
                          tone={row.change_percent > 0 ? "amber" : "green"}
                        >
                          {row.change_percent > 0 ? "+" : ""}
                          {row.change_percent}%
                        </Badge>
                      </div>
                    ))
                  ) : (
                    <Empty
                      icon="clock"
                      title={t(
                        "More history is needed",
                        "अधिक इतिहास की जरूरत है",
                      )}
                      description={t(
                        "A comparison appears when a category has at least five reports in the same prior-year window.",
                        "पिछले साल की समान अवधि में कम से कम पांच रिपोर्ट होने पर तुलना दिखाई देगी।",
                      )}
                    />
                  )}
                  <p className="caption">
                    {data.seasonal?.baseline} · {data.seasonal?.note}
                  </p>
                </section>
                <Notice>{data.data_note}</Notice>
                <p className="caption">
                  {t("Last refreshed", "अंतिम अपडेट")}:{" "}
                  {dateTime(data.generated_at)}
                </p>
              </>
            )
          )}
        </>
      )}
      {tab === "clusters" &&
        (busy ? (
          <Loading />
        ) : (
          <>
            <section className="panel">
              <div className="panel-heading">
                <div>
                  <h2>
                    {t(
                      "Shared problems, connected reports",
                      "एक समस्या से जुड़ी कई शिकायतें",
                    )}
                  </h2>
                  <p>
                    {t(
                      "Related complaints stay linked. Each citizen keeps their own reference.",
                      "संबंधित शिकायतें जुड़ती हैं। हर नागरिक की आईडी सुरक्षित रहती है।",
                    )}
                  </p>
                </div>
                <Badge>{clusters.length} clusters</Badge>
              </div>
              {clusters.some((c) => c.centroid) && (
                <div className="operations-map">
                  <MapContainer
                    center={[26.4499, 80.3319]}
                    zoom={12}
                    style={{ height: "100%", width: "100%" }}
                  >
                    <TileLayer
                      attribution="© OpenStreetMap"
                      url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
                    />
                    {clusters
                      .filter((c) => c.centroid)
                      .map((c) => (
                        <CircleMarker
                          key={c.id}
                          center={[c.centroid.lat, c.centroid.lng]}
                          radius={Math.min(25, 7 + Number(c.size || 0))}
                          pathOptions={{ color: "#176b54", fillOpacity: 0.35 }}
                        >
                          <Popup>
                            <strong>{humanize(c.category)}</strong>
                            <p>{c.size} linked reports</p>
                            <button onClick={() => inspect(c.id)}>
                              Inspect cluster
                            </button>
                          </Popup>
                        </CircleMarker>
                      ))}
                  </MapContainer>
                </div>
              )}
            </section>
            <div className="cluster-grid">
              {clusters.map((c) => (
                <button
                  className="cluster-card"
                  key={c.id}
                  onClick={() => inspect(c.id)}
                >
                  <span className="cluster-icon">
                    <Icon name="layers" />
                  </span>
                  <Badge tone="green">
                    {c.size} {t("linked reports", "जुड़ी शिकायतें")}
                  </Badge>
                  <h3>{c.title || humanize(c.category)}</h3>
                  <p>
                    {humanize(c.category)} · {c.department_code}
                  </p>
                  <Status value={c.status} />
                </button>
              ))}
            </div>
            {!clusters.length && (
              <Empty
                title={t(
                  "No related-issue clusters yet",
                  "अभी कोई संबंधित समूह नहीं",
                )}
              />
            )}
          </>
        ))}
      {tab === "rootcause" && (
        <>
          <section className="panel">
            <div className="panel-heading">
              <div>
                <h2>
                  {t("Look beyond repeat repairs", "बार-बार की मरम्मत के आगे देखें")}
                </h2>
                <p>
                  {t(
                    "Find recurring issues and review AI-generated hypotheses.",
                    "बार-बार होने वाली समस्याएं और एआई के संभावित कारण देखें।",
                  )}
                </p>
              </div>
              <button
                className="btn btn-primary"
                disabled={busy}
                onClick={runDetection}
              >
                {t("Run detection", "जांच चलाएं")}
              </button>
            </div>
            <div className="location-fields">
              <label className="field-label">
                {t("Reviewing officer", "समीक्षा करने वाले अधिकारी")}
                <input
                  value={officer}
                  onChange={(e) => setOfficer(e.target.value)}
                />
              </label>
              <label className="field-label">
                {t("Decision note", "निर्णय का कारण")}
                <input
                  value={decisionNote}
                  onChange={(e) => setDecisionNote(e.target.value)}
                />
              </label>
            </div>
          </section>
          {busy ? (
            <Loading />
          ) : alerts.length ? (
            alerts.map((alert) => (
              <section className="panel" key={alert.id}>
                <div className="panel-heading">
                  <h3>{alert.asset_ref || humanize(alert.category)}</h3>
                  <Status value={alert.status} />
                </div>
                <Badge tone="amber">
                  {t(
                    "AI-generated suggestion · officer to confirm",
                    "एआई सुझाव · अधिकारी की पुष्टि जरूरी",
                  )}
                </Badge>
                <p>{alert.hypothesis || alert.summary}</p>
                <div className="estimate-box">
                  <Icon name="shield" />
                  <div>
                    <strong>
                      {t("Suggested next action", "अगली कार्रवाई का सुझाव")}
                    </strong>
                    <p>{alert.recommendation}</p>
                    <small>{alert.caveats}</small>
                  </div>
                </div>
                <div className="button-row">
                  <button
                    className="btn btn-primary"
                    disabled={
                      busy ||
                      !officer.trim() ||
                      !decisionNote.trim() ||
                      alert.status !== "open"
                    }
                    onClick={() => decide(alert.id, "accept")}
                  >
                    {t("Accept for investigation", "जांच के लिए स्वीकारें")}
                  </button>
                  <button
                    className="btn btn-outline"
                    disabled={
                      busy ||
                      !officer.trim() ||
                      !decisionNote.trim() ||
                      alert.status !== "open"
                    }
                    onClick={() => decide(alert.id, "reject")}
                  >
                    {t("Reject suggestion", "सुझाव अस्वीकार करें")}
                  </button>
                </div>
              </section>
            ))
          ) : (
            <Empty
              title={t("No recurrence alerts", "कोई आवर्ती समस्या संकेत नहीं")}
              description={t(
                "Run detection to check the available repair and complaint history.",
                "उपलब्ध शिकायत और मरम्मत इतिहास की जांच चलाएं।",
              )}
            />
          )}
        </>
      )}
      {tab === "audit" && (
        <section className="panel table-panel">
          <div className="panel-heading">
            <div>
              <h2>{t("Every action, accountable", "हर कार्रवाई का रिकॉर्ड")}</h2>
              <p>
                {t(
                  "AI decisions and human actions, recorded with timestamps.",
                  "एआई निर्णय और अधिकारी की कार्रवाई, समय के साथ।",
                )}
              </p>
            </div>
          </div>
          <div className="table-toolbar">
            <div className="search-input">
              <Icon name="search" />
              <input
                aria-label="Search audit log"
                placeholder={t(
                  "Search action, actor, or reference…",
                  "कार्रवाई, अधिकारी या आईडी खोजें…",
                )}
                value={auditQuery}
                onChange={(e) => setAuditQuery(e.target.value)}
              />
            </div>
          </div>
          {busy ? (
            <Loading />
          ) : (
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Action</th>
                    <th>Actor</th>
                    <th>Reference</th>
                    <th>Time · IST</th>
                  </tr>
                </thead>
                <tbody>
                  {audit
                    .filter((row) =>
                      `${row.action} ${row.actor} ${row.entity_id}`
                        .toLowerCase()
                        .includes(auditQuery.toLowerCase()),
                    )
                    .map((row) => (
                      <tr key={row.id}>
                        <td>
                          <strong>{humanize(row.action)}</strong>
                          <small className="block">{row.entity}</small>
                        </td>
                        <td>{row.actor}</td>
                        <td>{row.entity_id}</td>
                        <td>{dateTime(row.created_at)}</td>
                      </tr>
                    ))}
                </tbody>
              </table>
            </div>
          )}
          <div className="table-footer">
            {t("Up to 200 recent actions", "हाल की 200 कार्रवाइयां तक")}
          </div>
        </section>
      )}
      {selected && (
        <Drawer
          title={`Cluster #${selected.id}`}
          onClose={() => setSelected(null)}
        >
          <h2>{selected.title || humanize(selected.category)}</h2>
          <p>
            {selected.size}{" "}
            {t(
              "linked reports. Every reference is preserved.",
              "जुड़ी शिकायतें। हर आईडी सुरक्षित है।",
            )}
          </p>
          {selected.tasks?.map((task) => (
            <div className="list-row" key={task.task_id}>
              <div>
                <strong>
                  {task.public_id}-{task.suffix}
                </strong>
                <p>{task.summary}</p>
              </div>
              <Status value={task.status} />
            </div>
          ))}
        </Drawer>
      )}
    </>
  );
}
