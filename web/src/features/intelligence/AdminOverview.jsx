import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../api";
import { useLang } from "../../context/LangContext";
import {
  Badge,
  Empty,
  Icon,
  Loading,
  Notice,
  PageHeading,
  Stat,
  humanize,
  dateTime,
} from "../../components/UI";
import TrendChart from "../../components/TrendChart";
import ComplaintMap, { departmentColor } from "./ComplaintMap";

export default function AdminOverview() {
  const { t } = useLang();
  const [data, setData] = useState(null),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false),
    [days, setDays] = useState("0"),
    [department, setDepartment] = useState(""),
    [status, setStatus] = useState(""),
    [query, setQuery] = useState(""),
    [selected, setSelected] = useState(null),
    [rca, setRca] = useState(null);
  const load = async () => {
    setBusy(true);
    setError("");
    try {
      const [d, r] = await Promise.all([
        api.adminOperations(Number(days)),
        api.periodicRca(),
      ]);
      setData(d);
      setRca(r);
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };
  useEffect(() => {
    load();
  }, [days]);
  const points = useMemo(
    () =>
      data?.points.filter(
        (p) =>
          (!department || p.departments.some((d) => d.code === department)) &&
          (!status || (status === "resolved") == p.resolved) &&
          `${p.public_id} ${p.location_text} ${p.district}`
            .toLowerCase()
            .includes(query.toLowerCase()),
      ) || [],
    [data, department, status, query],
  );
  const mapped = useMemo(
    () => points.filter((p) => p.lat != null && p.lng != null),
    [points],
  );
  const stats = data?.analysis;
  const activeFindings = rca?.run?.status === "completed" ? rca.findings : [];
  return (
    <>
      <PageHeading
        eyebrow={t("ADMIN · SERVICE INTELLIGENCE", "प्रशासन · सेवा विश्लेषण")}
        title={t(
          "Every location. A clearer picture.",
          "हर स्थान। सेवा की पूरी तस्वीर।",
        )}
        description={t(
          "Follow complaints on the map, compare department demand and direct attention to recurring local problems.",
          "नक्शे पर शिकायतें देखें, विभागों की मांग समझें और बार-बार आने वाली स्थानीय समस्याओं पर कार्रवाई करें।",
        )}
        actions={
          <button className="btn btn-outline" disabled={busy} onClick={load}>
            <Icon name="refresh" />
            {t("Refresh", "अपडेट करें")}
          </button>
        }
      />
      <Notice tone="error">{error}</Notice>
      <div className="oversight-period">
        <label className="field-label">
          {t("Complaint registration period", "शिकायत दर्ज होने की अवधि")}
          <select value={days} onChange={(e) => setDays(e.target.value)}>
            <option value="0">{t("All time", "सभी शिकायतें")}</option>
            <option value="45">{t("Last 45 days", "पिछले 45 दिन")}</option>
            <option value="90">{t("Last 90 days", "पिछले 90 दिन")}</option>
            <option value="365">{t("Last year", "पिछला वर्ष")}</option>
          </select>
        </label>
        <small>
          {data &&
            t(
              `Updated ${dateTime(data.generated_at)} · Current status of the selected registration cohort.`,
              `अपडेट: ${dateTime(data.generated_at)} · चुनी अवधि में दर्ज शिकायतों की वर्तमान स्थिति।`,
            )}
        </small>
      </div>
      {busy && !data ? (
        <Loading />
      ) : (
        stats && (
          <>
            <div className="stats-grid">
              <Stat
                label={t("Complaint references", "शिकायत आईडी")}
                value={stats.total}
                note={t("Includes linked duplicate reports", "जुड़े दोहराव सहित")}
                icon="inbox"
              />
              <Stat
                label={t("Unresolved", "लंबित")}
                value={stats.unresolved}
                note={t(
                  "One or more tasks remain open",
                  "एक या अधिक कार्य बाकी",
                )}
                icon="clock"
                tone="amber"
              />
              <Stat
                label={t("Resolved", "हल हुई")}
                value={stats.resolved}
                note={t("All departmental tasks closed", "सभी विभागीय कार्य बंद")}
                icon="check"
              />
              <Stat
                label={t("Resolution rate", "समाधान दर")}
                value={`${stats.total ? Math.round((stats.resolved / stats.total) * 100) : 0}%`}
                note={t(
                  `${stats.mapped} precise complaint locations`,
                  `${stats.mapped} सटीक शिकायत स्थान`,
                )}
                icon="pin"
              />
            </div>
            <section className="panel oversight-map-panel">
              <div className="panel-heading">
                <div>
                  <div className="eyebrow">
                    {t("GEOGRAPHIC OVERSIGHT", "स्थान आधारित निरीक्षण")}
                  </div>
                  <h2>{t("Complaint map", "शिकायत मानचित्र")}</h2>
                </div>
                <Badge>
                  {mapped.length} {t("locations shown", "स्थान दिख रहे हैं")}
                </Badge>
              </div>
              <div className="table-toolbar">
                <input
                  aria-label="Search complaint locations"
                  placeholder={t(
                    "Search reference or location…",
                    "आईडी या स्थान खोजें…",
                  )}
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                />
                <select
                  aria-label="Map department"
                  value={department}
                  onChange={(e) => setDepartment(e.target.value)}
                >
                  <option value="">{t("All departments", "सभी विभाग")}</option>
                  {stats.departments.map((d) => (
                    <option key={d.department}>{d.department}</option>
                  ))}
                </select>
                <select
                  aria-label="Map resolution status"
                  value={status}
                  onChange={(e) => setStatus(e.target.value)}
                >
                  <option value="">{t("All statuses", "सभी स्थितियां")}</option>
                  <option value="unresolved">
                    {t("Unresolved ○", "लंबित ○")}
                  </option>
                  <option value="resolved">{t("Resolved ×", "हल हुई ×")}</option>
                </select>
              </div>
              <div className="map-legend">
                <strong>× {t("Resolved", "हल हुई")}</strong>
                <strong>○ {t("Unresolved", "लंबित")}</strong>
                {stats.departments.map((d) => (
                  <span key={d.department}>
                    <i
                      className="dept-dot"
                      style={{ background: departmentColor(d.department) }}
                    />
                    {d.department}
                  </span>
                ))}
              </div>
              <ComplaintMap points={mapped} selected={selected} />
              <p className="caption">
                {t(
                  "Colours identify departments; multicolour marks involve several departments. A cross appears only after every task closes. Nearby reports may overlap: select a reference below to inspect it. Map filters apply to the map and its list.",
                  "रंग विभाग दिखाते हैं; कई रंगों में कई विभाग शामिल हैं। सभी कार्य बंद होने पर ही क्रॉस दिखता है। पास की शिकायतें एक-दूसरे पर दिख सकती हैं: नीचे आईडी चुनें। फ़िल्टर नक्शे और उसकी सूची पर लागू हैं।",
                )}
              </p>
              {points.length > mapped.length && (
                <Notice tone="warning">
                  {points.length - mapped.length}{" "}
                  {t(
                    "complaints have no recorded coordinates and cannot be placed on the map.",
                    "शिकायतों के निर्देशांक नहीं हैं, इसलिए वे नक्शे पर नहीं दिख सकतीं।",
                  )}
                </Notice>
              )}
              <details className="map-reference-list">
                <summary>
                  {t("Browse complaint locations", "शिकायत स्थानों की सूची")} ·{" "}
                  {points.length}
                </summary>
                <div className="table-scroll">
                  <table>
                    <thead>
                      <tr>
                        <th>{t("Reference", "आईडी")}</th>
                        <th>{t("Location", "स्थान")}</th>
                        <th>{t("Departments", "विभाग")}</th>
                        <th>{t("Status", "स्थिति")}</th>
                        <th>{t("Map", "नक्शा")}</th>
                      </tr>
                    </thead>
                    <tbody>
                      {points.map((p) => (
                        <tr key={p.grievance_id}>
                          <td>
                            <Link
                              to={`/citizen/track?id=${encodeURIComponent(p.public_id)}`}
                            >
                              {p.public_id}
                            </Link>
                          </td>
                          <td>{p.location_text || p.district || "—"}</td>
                          <td>{p.departments.map((d) => d.code).join(", ")}</td>
                          <td>{p.resolved ? "× Resolved" : "○ Unresolved"}</td>
                          <td>
                            <button
                              className="btn btn-outline btn-sm"
                              disabled={p.lat == null || p.lng == null}
                              onClick={() => setSelected(p)}
                            >
                              {t("Locate", "स्थान देखें")}
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </details>
            </section>
            <div className="oversight-charts">
              <section className="panel">
                <div className="eyebrow">
                  {t("DEPARTMENT DEMAND", "विभागीय मांग")}
                </div>
                <h2>{t("Where work is waiting", "कहां कार्य बाकी है")}</h2>
                <div className="chart-legend">
                  <span>● {t("Unresolved", "लंबित")}</span>
                  <span className="caption">▧ {t("Resolved", "हल हुई")}</span>
                </div>
                <div
                  className="department-bars"
                  role="img"
                  aria-label="Resolved and unresolved complaints by department"
                >
                  {stats.departments.map((d) => (
                    <div className="department-bar-row" key={d.department}>
                      <div>
                        <strong
                          style={{ color: departmentColor(d.department) }}
                        >
                          {d.department}
                        </strong>
                        <small>
                          {d.total} {t("reports", "शिकायतें")} · {d.overdue}{" "}
                          {t("overdue", "समय सीमा पार")}
                        </small>
                      </div>
                      <div
                        className="department-bar-track"
                        style={{
                          width: `${Math.max(2, (d.total / Math.max(1, ...stats.departments.map((i) => i.total))) * 100)}%`,
                        }}
                      >
                        <span
                          style={{
                            width: `${(d.unresolved / d.total) * 100}%`,
                            background: departmentColor(d.department),
                          }}
                          title={`${d.unresolved} unresolved`}
                        />
                        <span
                          className="resolved-bar"
                          style={{
                            width: `${(d.resolved / d.total) * 100}%`,
                            background: departmentColor(d.department),
                          }}
                          title={`${d.resolved} resolved`}
                        />
                      </div>
                      <small>
                        {d.unresolved} {t("open", "लंबित")} / {d.resolved}{" "}
                        {t("closed", "बंद")}
                      </small>
                    </div>
                  ))}
                </div>
                {!stats.departments.length && (
                  <Empty
                    title={t("No department data yet", "अभी विभागीय डेटा नहीं")}
                  />
                )}
                <p className="caption">
                  {t(
                    "One complaint can involve several desks. Each reference counts once per department.",
                    "एक शिकायत में कई विभाग हो सकते हैं। हर विभाग में एक आईडी एक बार गिनी जाती है।",
                  )}
                </p>
              </section>
              <section className="panel">
                <div className="eyebrow">
                  {t("45-DAY ACTIVITY", "45 दिनों की गतिविधि")}
                </div>
                <h2>{t("Received and resolved", "दर्ज और हल हुई")}</h2>
                <TrendChart
                  data={stats.trend}
                  receivedLabel={t("Received", "दर्ज")}
                  resolvedLabel={t("Fully resolved", "पूरी तरह हल")}
                />
              </section>
              <section className="panel">
                <div className="eyebrow">
                  {t("ISSUE MIX", "समस्याओं का प्रकार")}
                </div>
                <h2>{t("Most reported issues", "सबसे अधिक दर्ज समस्याएं")}</h2>
                {stats.categories.slice(0, 8).map((c) => (
                  <div className="category-rank" key={c.category}>
                    <span>{humanize(c.category)}</span>
                    <progress
                      value={c.count}
                      max={Math.max(1, ...stats.categories.map((i) => i.count))}
                    />
                    <strong>{c.count}</strong>
                  </div>
                ))}
                <p className="caption">
                  {t(
                    "Distinct references per category; multi-issue complaints can appear in several categories.",
                    "हर श्रेणी में अलग आईडी; कई समस्याओं वाली शिकायत कई श्रेणियों में आ सकती है।",
                  )}
                </p>
              </section>
              <section className="panel rca-promo">
                <div className="eyebrow">
                  {t(
                    "FLAGSHIP · ROOT CAUSE ANALYSIS",
                    "मुख्य सुविधा · मूल कारण विश्लेषण",
                  )}
                </div>
                <h2>
                  {t(
                    "From repeated reports to a lasting fix.",
                    "बार-बार की शिकायत से स्थायी समाधान तक।",
                  )}
                </h2>
                <p>
                  {t(
                    "Every 45 days, compare local department hotspots with the previous window and direct higher-authority inspections.",
                    "हर 45 दिन स्थानीय विभागीय समूहों की पिछली अवधि से तुलना और उच्च अधिकारियों का निरीक्षण।",
                  )}
                </p>
                <div className="button-row">
                  <Badge>
                    {rca?.schedule?.worker_active
                      ? t("Automation active", "स्वचालन सक्रिय")
                      : t("Worker not recently seen", "वर्कर का हालिया संकेत नहीं")}
                  </Badge>
                  {rca?.run && <Badge>{humanize(rca.run.status)}</Badge>}
                </div>
                <p className="caption">
                  {t("Next automatic window", "अगला स्वचालित विश्लेषण")}:{" "}
                  {dateTime(rca?.schedule?.next_due_at)}
                </p>
                <Link className="btn btn-primary" to="/admin/patterns">
                  {t("Open root-cause intelligence", "मूल कारण विश्लेषण खोलें")}{" "}
                  <Icon name="layers" />
                </Link>
                {activeFindings.length > 0 && (
                  <p>
                    {activeFindings.length}{" "}
                    {t("hotspots in the latest report", "नवीनतम रिपोर्ट में समूह")}
                  </p>
                )}
              </section>
            </div>
            <p className="caption">
              {data.note}{" "}
              {t(
                "Includes development/demo records; these charts are not field impact evidence.",
                "विकास/डेमो रिकॉर्ड शामिल हैं; ये चार्ट वास्तविक प्रभाव के प्रमाण नहीं हैं।",
              )}
            </p>
          </>
        )
      )}
    </>
  );
}
