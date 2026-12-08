import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { api } from "../../api";
import { useLang } from "../../context/LangContext";
import {
  Badge,
  Drawer,
  Empty,
  Icon,
  Loading,
  Notice,
  PageHeading,
  Stat,
  dateTime,
  humanize,
} from "../../components/UI";
import ComplaintMap, { departmentColor } from "./ComplaintMap";

export default function PeriodicRCA() {
  const { t } = useLang();
  const [data, setData] = useState(null),
    [runId, setRunId] = useState(""),
    [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [busy, setBusy] = useState(false),
    [department, setDepartment] = useState(""),
    [selected, setSelected] = useState(null),
    [reduction, setReduction] = useState(25);
  const [officer, setOfficer] = useState("admin_1"),
    [note, setNote] = useState(""),
    [inspectionStatus, setInspectionStatus] = useState("scheduled"),
    [authority, setAuthority] = useState("2"),
    [scheduledFor, setScheduledFor] = useState("");
  const load = async () => {
    try {
      const result = await api.periodicRca(runId);
      setData(result);
      setError("");
    } catch (e) {
      setError(e.message);
    }
  };
  useEffect(() => {
    load();
    const timer = setInterval(
      load,
      !data || data.runs.some((r) => ["queued", "running"].includes(r.status))
        ? 5000
        : 30000,
    );
    return () => clearInterval(timer);
  }, [runId, data?.runs.some((r) => ["queued", "running"].includes(r.status))]);
  const run = async () => {
    setBusy(true);
    setError("");
    try {
      const result = await api.queuePeriodicRca();
      setRunId(String(result.run.id));
      setNotice(
        result.existing
          ? t(
              "An analysis is already queued or running.",
              "एक विश्लेषण पहले से चल रहा या प्रतीक्षा में है।",
            )
          : t(
              "Analysis queued. This screen updates automatically; the 45-day schedule is unchanged.",
              "विश्लेषण कतार में है। यह स्क्रीन अपने आप अपडेट होगी; 45 दिन का कार्यक्रम नहीं बदलेगा।",
            ),
      );
      await load();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };
  const exportReport = () => {
    const payload = {
      report: data.run,
      findings: data.findings,
      methodology:
        "45-day registration cohort; current status snapshot. Radius-bounded department hotspots, previous-window comparison, AI hypotheses requiring field confirmation. Impact scenarios assume unchanged reporting rate; intervention reductions are assumptions.",
    };
    const url = URL.createObjectURL(
      new Blob([JSON.stringify(payload, null, 2)], {
        type: "application/json",
      }),
    );
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `JanSahayak-RCA-${data.run.id}.json`;
    anchor.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
  const choose = (finding) => {
    setSelected(finding);
    setNote(finding.inspection_note || "");
    setAuthority(String(finding.authority_level || 2));
    setInspectionStatus(
      finding.inspection_status === "completed" ? "completed" : "scheduled",
    );
    setScheduledFor("");
  };
  const saveInspection = async (e) => {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await api.updateRcaInspection(selected.inspection_id, {
        officer,
        note,
        status: inspectionStatus,
        authority_level: Number(authority),
        scheduled_for: scheduledFor
          ? new Date(scheduledFor).toISOString()
          : null,
      });
      setNotice(
        t(
          "Inspection updated and audited. Complaint closure is unchanged.",
          "निरीक्षण अपडेट और ऑडिट हुआ। शिकायतों की स्थिति नहीं बदली।",
        ),
      );
      setSelected(null);
      await load();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };
  const findings =
    data?.findings.filter(
      (f) => !department || f.department_code === department,
    ) || [];
  const metrics = data?.run?.summary;
  const running = data?.runs.some((r) =>
    ["queued", "running"].includes(r.status),
  );
  return (
    <>
      <PageHeading
        eyebrow={t(
          "FLAGSHIP · PREVENTIVE GOVERNANCE",
          "मुख्य सुविधा · निवारक प्रशासन",
        )}
        title={t("Root-cause intelligence", "मूल कारण विश्लेषण")}
        description={t(
          "A 45-day evidence review of departmental hotspots, previous recurrence and the inspections needed for a lasting fix.",
          "विभागीय समूहों, पिछली आवृत्ति और स्थायी समाधान के निरीक्षण का 45 दिन का साक्ष्य विश्लेषण।",
        )}
        actions={
          <button
            className="btn btn-primary"
            disabled={busy || running}
            onClick={run}
          >
            <Icon name="refresh" />
            {running
              ? t("Analysis in progress…", "विश्लेषण जारी…")
              : t("Analyse previous 45 days", "पिछले 45 दिन का विश्लेषण")}
          </button>
        }
      />
      <Notice tone="error">{error}</Notice>
      <Notice tone="success">{notice}</Notice>
      <section className="panel rca-schedule">
        <div>
          <span className="eyebrow">
            {t("AUTOMATIC REVIEW CYCLE", "स्वचालित समीक्षा चक्र")}
          </span>
          <h2>{t("Every 45 days", "हर 45 दिन")}</h2>
          <p>
            {t(
              "Each scheduled window reviews every complaint registered in that period, including resolved reports and duplicates. Location hotspots are compared with the preceding 45 days.",
              "हर निर्धारित अवधि में दर्ज सभी शिकायतों का विश्लेषण होता है, हल हुई और दोहराई गई शिकायतें भी। स्थानीय समूहों की उससे पिछले 45 दिन से तुलना होती है।",
            )}
          </p>
        </div>
        <div>
          <Badge tone={data?.schedule?.worker_active ? "green" : "amber"}>
            {data?.schedule?.worker_active
              ? t("Worker active", "वर्कर सक्रिय")
              : t("Waiting for worker", "वर्कर की प्रतीक्षा")}
          </Badge>
          <p>
            <small>{t("Next scheduled window ends", "अगली अवधि समाप्त")}</small>
            <br />
            <strong>{dateTime(data?.schedule?.next_due_at)}</strong>
          </p>
          <small>
            {t(
              "Manual previews do not move the schedule. After downtime, missed windows are processed in order.",
              "मैनुअल विश्लेषण कार्यक्रम नहीं बदलता। रुकावट के बाद छूटी अवधियां क्रम से पूरी होती हैं।",
            )}
          </small>
        </div>
      </section>
      {!data ? (
        <Loading />
      ) : (
        <>
          <div className="filter-row">
            <label className="field-label">
              {t("Analysis report", "विश्लेषण रिपोर्ट")}
              <select
                aria-label="Analysis report"
                value={runId}
                onChange={(e) => setRunId(e.target.value)}
              >
                <option value="">{t("Latest run", "नवीनतम विश्लेषण")}</option>
                {data.runs.map((r) => (
                  <option key={r.id} value={r.id}>
                    #{r.id} · {humanize(r.trigger)} · {humanize(r.status)} ·{" "}
                    {dateTime(r.window_end)}
                  </option>
                ))}
              </select>
            </label>
            <label className="field-label">
              {t("Department", "विभाग")}
              <select
                aria-label="RCA department"
                value={department}
                onChange={(e) => setDepartment(e.target.value)}
              >
                <option value="">{t("All departments", "सभी विभाग")}</option>
                {[...new Set(data.findings.map((f) => f.department_code))]
                  .sort()
                  .map((code) => (
                    <option key={code}>{code}</option>
                  ))}
              </select>
            </label>
          </div>
          {data.run?.status === "completed" && (
            <div className="button-row">
              <button className="btn btn-outline" onClick={exportReport}>
                <Icon name="file" />
                {t("Download RCA report", "आरसीए रिपोर्ट डाउनलोड करें")}
              </button>
              <small className="caption">
                {metrics?.ai_advisory_findings ?? 0}{" "}
                {t("AI drafts", "एआई मसौदे")} ·{" "}
                {metrics?.rules_based_findings ?? 0}{" "}
                {t("rules-based summaries", "नियम आधारित सार")}
              </small>
            </div>
          )}
          {data.run && (
            <div className="rca-window">
              <Badge>
                #{data.run.id} · {humanize(data.run.status)}
              </Badge>
              <span>
                {dateTime(data.run.window_start)} →{" "}
                {dateTime(data.run.window_end)}
              </span>
              <small>
                {t(
                  "Registration window · current status at analysis time",
                  "दर्ज होने की अवधि · विश्लेषण के समय वर्तमान स्थिति",
                )}
              </small>
            </div>
          )}
          {data.run?.status === "failed" && (
            <Notice tone="error">
              {t(
                "This run did not finish. Any findings below are partial. Retry a manual analysis; scheduled failures retry after one hour.",
                "यह विश्लेषण पूरा नहीं हुआ। नीचे के परिणाम अधूरे हैं। मैनुअल विश्लेषण दोबारा चलाएं; निर्धारित विफलता एक घंटे बाद फिर चलेगी।",
              )}{" "}
              {data.run.error_code}
            </Notice>
          )}
          {["queued", "running"].includes(data.run?.status) && (
            <Notice>
              {t(
                "Analysis is running in the background. Findings appear as they are saved; final totals appear when the run completes.",
                "विश्लेषण पृष्ठभूमि में चल रहा है। परिणाम सहेजते ही दिखेंगे; पूरे होने पर अंतिम कुल दिखेगा।",
              )}
            </Notice>
          )}
          {data.run?.status === "completed" && (
            <div className="stats-grid">
              <Stat
                label={t("Window complaints", "अवधि की शिकायतें")}
                value={metrics.total}
                note={t("All registration references", "सभी दर्ज आईडी")}
                icon="inbox"
              />
              <Stat
                label={t("Local hotspots", "स्थानीय समूह")}
                value={metrics.hotspot_count}
                note={`${metrics.radius_m}m · ${metrics.minimum_reports}+ ${t("reports", "शिकायतें")}`}
                icon="pin"
              />
              <Stat
                label={t("Inspection hotspots", "निरीक्षण समूह")}
                value={metrics.inspection_hotspots}
                note={t(
                  "New or existing authority requests",
                  "नई या पहले से मौजूद निरीक्षण मांग",
                )}
                icon="shield"
                tone="amber"
              />
              <Stat
                label={t("Unresolved reports", "लंबित शिकायतें")}
                value={metrics.unresolved}
                note={t("Within the analysed cohort", "विश्लेषित अवधि में")}
                icon="clock"
              />
            </div>
          )}
          {findings.length > 0 && (
            <section className="panel">
              <div className="panel-heading">
                <h2>{t("Areas for investigation", "जांच के क्षेत्र")}</h2>
                <Badge>
                  {findings.length} {t("hotspots", "समूह")}
                </Badge>
              </div>
              <ComplaintMap points={[]} hotspots={findings} />
              <p className="caption">
                {t(
                  "Circles show the actual analysis radius from a reported anchor. Proximity suggests an investigation area; it does not prove one shared asset or physical cause.",
                  "वृत्त दर्ज स्थान से विश्लेषण की वास्तविक दूरी दिखाते हैं। निकटता जांच का क्षेत्र सुझाती है; यह समान संपत्ति या भौतिक कारण का प्रमाण नहीं है।",
                )}
              </p>
            </section>
          )}
          <div className="rca-finding-grid">
            {findings.map((f) => {
              const facts = f.facts;
              return (
                <article
                  key={f.id}
                  className="panel rca-finding"
                  style={{ borderTopColor: departmentColor(f.department_code) }}
                >
                  <div className="panel-heading">
                    <Badge>{f.department_code}</Badge>
                    <Badge tone={facts.priority_score >= 60 ? "red" : "amber"}>
                      {t("Inspection priority", "निरीक्षण प्राथमिकता")}{" "}
                      {facts.priority_score}/100
                    </Badge>
                  </div>
                  <h2>{facts.location_label}</h2>
                  <p className="caption">
                    {facts.radius_m}m ·{" "}
                    {Object.keys(facts.categories).map(humanize).join(" / ")}
                  </p>
                  <div className="rca-counts">
                    <div>
                      <strong>{facts.report_count}</strong>
                      <small>{t("reports now", "इस अवधि में")}</small>
                    </div>
                    <div>
                      <strong>{facts.previous_reports}</strong>
                      <small>{t("previous window", "पिछली अवधि में")}</small>
                    </div>
                    <div>
                      <strong>{facts.impact.independent_issue_count}</strong>
                      <small>{t("independent issues", "अलग समस्याएं")}</small>
                    </div>
                  </div>
                  <div className="button-row">
                    <Badge tone="amber">
                      {facts.unresolved} {t("unresolved", "लंबित")}
                    </Badge>
                    <Badge>
                      {facts.resolved} {t("resolved", "हल हुई")}
                    </Badge>
                    {facts.previous_reports >= 3 && (
                      <Badge tone="red">
                        {t("Recurring location", "बार-बार की समस्या")}
                      </Badge>
                    )}
                  </div>
                  <h3>
                    {t(
                      "Possible cause · requires field confirmation",
                      "संभावित कारण · मौके पर पुष्टि जरूरी",
                    )}
                  </h3>
                  <p>{f.hypothesis.probable_cause}</p>
                  <p className="caption">
                    {f.hypothesis.source === "ai_advisory"
                      ? t("AI-generated hypothesis", "एआई द्वारा सुझाया कारण")
                      : t(
                          "Rules-based summary · AI drafting unavailable",
                          "नियम आधारित सार · एआई उपलब्ध नहीं",
                        )}
                  </p>
                  <div className="rca-impact-mini">
                    <small>
                      {t(
                        "Next 45 days · unchanged reporting rate",
                        "अगले 45 दिन · समान रिपोर्ट दर",
                      )}
                    </small>
                    <strong>
                      {facts.impact.next_45_days_baseline_reports}{" "}
                      {t("reports", "शिकायतें")}
                    </strong>
                    <small>
                      {t(
                        "Planning baseline, not a validated forecast",
                        "योजना का आधार, प्रमाणित पूर्वानुमान नहीं",
                      )}
                    </small>
                  </div>
                  {f.inspection_id && (
                    <p>
                      <Icon name="shield" size={16} />{" "}
                      {t("Inspection", "निरीक्षण")} #{f.inspection_id} ·{" "}
                      {humanize(f.inspection_status)} ·{" "}
                      {f.authority_level === 2
                        ? t("District authority", "जिला अधिकारी")
                        : f.authority_level === 3
                          ? t("Field audit authority", "स्थलीय जांच अधिकारी")
                          : t("Department head", "विभाग प्रमुख")}
                    </p>
                  )}
                  <button className="btn btn-outline" onClick={() => choose(f)}>
                    {t("Review evidence & impact", "साक्ष्य और प्रभाव देखें")}{" "}
                    <Icon name="layers" size={16} />
                  </button>
                </article>
              );
            })}
          </div>
          {data.run?.status === "completed" && !findings.length && (
            <Empty
              title={t(
                "No qualifying hotspots in this view",
                "इस दृश्य में योग्य समूह नहीं मिला",
              )}
              description={t(
                "All reports still contribute to window totals. Hotspots require enough precisely located references for the same department.",
                "सभी शिकायतें कुल में शामिल हैं। समूह के लिए एक विभाग की पर्याप्त सटीक स्थान वाली शिकायतें चाहिए।",
              )}
            />
          )}
          {!data.run && (
            <Empty
              title={t(
                "The first review is ready to run",
                "पहली समीक्षा शुरू की जा सकती है",
              )}
              description={t(
                "The automatic worker will analyse the previous 45 days, or use the button above to queue a manual preview.",
                "स्वचालित वर्कर पिछले 45 दिनों का विश्लेषण करेगा, या ऊपर बटन से मैनुअल विश्लेषण चलाएं।",
              )}
            />
          )}
          <p className="caption">
            {metrics?.analysis_note}{" "}
            {metrics?.total != null &&
              t(
                `${metrics.mapped} of ${metrics.total} references have precise locations for hotspot analysis.`,
                `${metrics.total} में ${metrics.mapped} आईडी के सटीक स्थान समूह विश्लेषण के लिए उपलब्ध हैं।`,
              )}{" "}
            {t(
              "The data may include development/demo records. Hypotheses and benefit scenarios require independent validation.",
              "डेटा में विकास/डेमो रिकॉर्ड हो सकते हैं। कारणों और लाभ परिदृश्यों का स्वतंत्र सत्यापन जरूरी है।",
            )}
          </p>
        </>
      )}
      {selected && (
        <Drawer
          title={`${selected.department_code} · ${selected.facts.location_label}`}
          onClose={() => setSelected(null)}
        >
          <Notice tone="error">{error}</Notice>
          <div className="detail-section">
            <h2>{t("Recommended investigation", "सुझाई गई जांच")}</h2>
            <p>{selected.hypothesis.recommendation}</p>
            <Notice tone="warning">{selected.hypothesis.caveats}</Notice>
            <p className="caption">
              {selected.hypothesis.confidence != null
                ? `${t("AI self-rated confidence", "एआई का स्वयं आंका विश्वास")}: ${Math.round(selected.hypothesis.confidence * 100)}% · ${t("not calibrated accuracy", "प्रमाणित सटीकता नहीं")}`
                : t("AI confidence unavailable", "एआई का विश्वास स्तर उपलब्ध नहीं")}
            </p>
          </div>
          <div className="detail-section">
            <h3>{t("Future impact scenario", "भविष्य के प्रभाव का परिदृश्य")}</h3>
            <p>{selected.facts.impact.basis}</p>
            <label className="field-label">
              {t(
                "Assumed reporting reduction after a permanent fix",
                "स्थायी समाधान के बाद रिपोर्ट में मानी गई कमी",
              )}{" "}
              · {reduction}%
              <input
                aria-label="Assumed reporting reduction"
                type="range"
                min="0"
                max="100"
                step="5"
                value={reduction}
                onChange={(e) => setReduction(Number(e.target.value))}
              />
            </label>
            <div className="rca-counts">
              <div>
                <strong>{selected.facts.report_count}</strong>
                <small>
                  {t("baseline next 45 days", "अगले 45 दिन का आधार")}
                </small>
              </div>
              <div>
                <strong>
                  {((selected.facts.report_count * reduction) / 100).toFixed(1)}
                </strong>
                <small>
                  {t("reports potentially avoided", "संभवतः कम रिपोर्ट")}
                </small>
              </div>
              <div>
                <strong>
                  {(
                    selected.facts.report_count *
                    (1 - reduction / 100)
                  ).toFixed(1)}
                </strong>
                <small>
                  {t("remaining under assumption", "अनुमान के अनुसार बाकी")}
                </small>
              </div>
            </div>
            <Notice>{selected.facts.impact.limitations}</Notice>
          </div>
          <div className="detail-section">
            <h3>{t("Why this priority?", "यह प्राथमिकता क्यों?")}</h3>
            {Object.entries(selected.facts.impact.score_components).map(
              ([key, value]) => (
                <div className="category-rank" key={key}>
                  <span>{humanize(key)}</span>
                  <progress value={value} max="30" />
                  <strong>{value}</strong>
                </div>
              ),
            )}
            <p>
              {t(
                "Recent prior inspections at this location",
                "इस स्थान पर पिछले निरीक्षण",
              )}
              : {selected.facts.prior_inspections.length}
            </p>
            {selected.facts.prior_inspections.map((i) => (
              <Badge key={i.id}>
                #{i.id} · {humanize(i.status)}
              </Badge>
            ))}
          </div>
          <div className="detail-section">
            <h3>{t("Complaint evidence", "शिकायत साक्ष्य")}</h3>
            <p>
              {selected.facts.report_count}{" "}
              {t(
                "references; duplicate reports do not establish separate failures.",
                "आईडी; दोहराई शिकायतें अलग विफलताओं का प्रमाण नहीं हैं।",
              )}
            </p>
            <div className="button-row">
              {selected.facts.evidence_references.map((ref) => (
                <Link
                  className="case-link"
                  key={ref}
                  to={`/citizen/track?id=${encodeURIComponent(ref)}`}
                >
                  {ref}
                </Link>
              ))}
            </div>
          </div>
          {selected.inspection_id ? (
            <form className="detail-section" onSubmit={saveInspection}>
              <h3>
                {t("Higher-authority inspection", "उच्च अधिकारी का निरीक्षण")} #
                {selected.inspection_id}
              </h3>
              <label className="field-label">
                {t("Acting authority / officer", "कार्रवाई करने वाले अधिकारी")}
                <input
                  required
                  value={officer}
                  onChange={(e) => setOfficer(e.target.value)}
                  maxLength="100"
                />
              </label>
              <label className="field-label">
                {t("Authority level", "अधिकारी स्तर")}
                <select
                  aria-label={t("Authority level", "अधिकारी स्तर")}
                  value={authority}
                  onChange={(e) => setAuthority(e.target.value)}
                >
                  <option value="1">
                    {t("Department head", "विभाग प्रमुख")}
                  </option>
                  <option value="2">
                    {t("District authority", "जिला अधिकारी")}
                  </option>
                  <option value="3">
                    {t("Higher field audit", "उच्च स्थलीय जांच")}
                  </option>
                </select>
              </label>
              <label className="field-label">
                {t("Inspection status", "निरीक्षण स्थिति")}
                <select
                  aria-label={t("Inspection status", "निरीक्षण स्थिति")}
                  value={inspectionStatus}
                  onChange={(e) => setInspectionStatus(e.target.value)}
                >
                  {["requested", "scheduled", "completed", "dismissed"].map(
                    (s) => (
                      <option key={s} value={s}>
                        {humanize(s)}
                      </option>
                    ),
                  )}
                </select>
              </label>
              {inspectionStatus === "scheduled" && (
                <label className="field-label">
                  {t(
                    "Inspection date · your local time",
                    "निरीक्षण तिथि · आपका स्थानीय समय",
                  )}
                  <input
                    type="datetime-local"
                    required
                    value={scheduledFor}
                    onChange={(e) => setScheduledFor(e.target.value)}
                  />
                </label>
              )}
              <label className="field-label">
                {t(
                  "Inspection findings / action note",
                  "निरीक्षण निष्कर्ष / कार्रवाई",
                )}
                <textarea
                  required
                  rows="4"
                  value={note}
                  onChange={(e) => setNote(e.target.value)}
                  maxLength="2000"
                />
              </label>
              <button className="btn btn-primary" disabled={busy}>
                {t("Save inspection action", "निरीक्षण कार्रवाई सहेजें")}
              </button>
              <p className="caption">
                {t(
                  "This records an internal inspection request. It does not notify external authorities or close citizen complaints.",
                  "यह आंतरिक निरीक्षण कार्रवाई दर्ज करता है। बाहरी अधिकारियों को संदेश नहीं भेजता और नागरिक शिकायतें बंद नहीं करता।",
                )}
              </p>
            </form>
          ) : (
            <Notice>
              {t(
                "Monitor this hotspot. It did not meet the recurrence, criticality or unresolved-volume inspection rules in this run.",
                "इस समूह पर नजर रखें। इस विश्लेषण में इसने आवृत्ति, गंभीरता या लंबित संख्या के निरीक्षण नियम पूरे नहीं किए।",
              )}
            </Notice>
          )}
        </Drawer>
      )}
    </>
  );
}
