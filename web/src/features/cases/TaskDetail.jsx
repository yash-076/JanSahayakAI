import { useEffect, useState } from "react";
import { api } from "../../api";
import IssueLocationMap from "../../components/IssueLocationMap";
import { useLang } from "../../context/LangContext";
import {
  Badge,
  Drawer,
  Icon,
  Loading,
  Notice,
  Status,
  dateTime,
  humanize,
} from "../../components/UI";
export default function TaskDetail({
  id,
  onClose,
  onUpdate,
  departments,
  onSelectTask,
  parentCandidates = [],
}) {
  const { t } = useLang();
  const [task, setTask] = useState(null),
    [resolution, setResolution] = useState(null),
    [duplicateTarget, setDuplicateTarget] = useState(""),
    [complaint, setComplaint] = useState(null),
    [selectedDepartments, setSelectedDepartments] = useState([]),
    [targetLevel, setTargetLevel] = useState(1),
    [workflow, setWorkflow] = useState(null),
    [estimate, setEstimate] = useState(null),
    [verification, setVerification] = useState(null),
    [history, setHistory] = useState([]),
    [cluster, setCluster] = useState(null),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [notice, setNotice] = useState(""),
    [officer, setOfficer] = useState("officer_1"),
    [assignee, setAssignee] = useState(""),
    [status, setStatus] = useState("in_progress"),
    [note, setNote] = useState(""),
    [department, setDepartment] = useState(""),
    [file, setFile] = useState(null),
    [kind, setKind] = useState("after");
  const load = async () => {
    const [a, b, c, d, e, f] = await Promise.all([
      api.getTask(id),
      api.workflow(id),
      api.estimate(id),
      api.getVerification(id),
      api.getTaskEscalations(id),
      api.resolutionStatus(id),
    ]);
    setComplaint(await api.getGrievance(a.public_id));
    setSelectedDepartments([]);
    setTargetLevel(Math.min((a.escalation_level || 0) + 1, 3));
    setWorkflow(b);
    setEstimate(c);
    setVerification(d);
    setHistory(e);
    setResolution(f);
    setAssignee(b.assigned_to || "");
    setDepartment(a.department || departments[0]?.code || "");
    setStatus(
      ["open", "scheduled", "in_progress", "awaiting_verification"].includes(
        a.status,
      )
        ? a.status
        : "in_progress",
    );
    setCluster(a.cluster_id ? await api.getCluster(a.cluster_id) : null);
    setTask(a);
  };
  useEffect(() => {
    setTask(null);
    setError("");
    load().catch((e) => setError(e.message));
  }, [id]);
  const action = async (fn, message) => {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await fn();
      setNotice(message);
      await load();
      await onUpdate();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Drawer
      title={
        task
          ? `${task.public_id}-${task.suffix}`
          : t("Case details", "कार्य विवरण")
      }
      onClose={onClose}
    >
      <Notice tone="error">{error}</Notice>
      <Notice tone="success">{notice}</Notice>
      {!task ? (
        !error && <Loading />
      ) : (
        <>
          <div className="detail-title">
            <h2>{humanize(task.category)}</h2>
            <div className="button-row">
              <Status value={task.status} />
              <Status value={task.urgency} />
              {task.needs_review && (
                <Badge tone="amber">{t("Needs review", "समीक्षा जरूरी")}</Badge>
              )}
            </div>
            <p>{task.summary}</p>
            <IssueLocationMap
              compact
              lat={task.lat}
              lng={task.lng}
              resolution={task.location_resolution}
              label={task.location_text}
              district={task.district}
            />
          </div>
          <div className="detail-section">
            <h3>{t("Reports & resolution", "शिकायतें और समाधान")}</h3>
            <Badge tone="amber">
              {resolution?.report_count || 1}{" "}
              {t("reports of this issue", "इस समस्या की शिकायतें")}
            </Badge>
            {resolution?.is_duplicate && (
              <Notice>
                {t("Duplicate linked to", "दोहराई शिकायत का मूल")}{" "}
                {resolution.parent_public_id}.{" "}
                <button
                  className="btn btn-outline btn-sm"
                  onClick={() => onSelectTask?.(resolution.root_task_id)}
                >
                  {t("Open parent work", "मूल कार्य खोलें")}
                </button>
              </Notice>
            )}
            {resolution?.request && (
              <div className="estimate-box">
                <div>
                  <strong>{humanize(resolution.request.status)}</strong>
                  <p>{resolution.request.note}</p>
                  <small>
                    {t("Officer approval", "अधिकारी की पुष्टि")}:{" "}
                    {dateTime(resolution.request.opened_at)} ·{" "}
                    {t("Citizen reply deadline", "नागरिक जवाब की समय सीमा")}:{" "}
                    {dateTime(resolution.request.due_at)}
                  </small>
                  {resolution.request.closure_reason && (
                    <p>{humanize(resolution.request.closure_reason)}</p>
                  )}
                </div>
              </div>
            )}
            <p className="caption">
              {t(
                "Mark the parent work resolved after completing it. Citizen agreement closes every duplicate; no reply within 48 hours closes it automatically. Any linked reporter can dispute and reopen the group. Separate departmental work remains independent.",
                "काम पूरा होने पर मूल कार्य को हल हुआ चिह्नित करें। नागरिक की सहमति से सभी दोहराई शिकायतें बंद होंगी; 48 घंटे में जवाब न मिलने पर स्वतः बंद होंगी। किसी जुड़े शिकायतकर्ता की असहमति पर समूह दोबारा खुलेगा। अन्य विभागों के कार्य अलग रहेंगे।",
              )}
            </p>
          </div>
          <div className="task-facts">
            <div>
              <small>{t("Reported through", "शिकायत का माध्यम")}</small>
              <strong>
                {complaint?.channel === "whatsapp"
                  ? "WhatsApp"
                  : complaint?.channel === "phone_call"
                    ? t("Phone call", "फोन कॉल")
                    : humanize(complaint?.channel || "web")}
              </strong>
            </div>
            <div>
              <small>{t("Desk", "विभाग")}</small>
              <strong>{task.department || "Review"}</strong>
            </div>
            <div>
              <small>{t("Service deadline · IST", "सेवा समय सीमा · IST")}</small>
              <strong>{dateTime(task.sla_due_at)}</strong>
            </div>
          </div>
          {complaint && (
            <div className="detail-section">
              <h3>
                {t(
                  "Departments working on this complaint",
                  "इस शिकायत पर कार्यरत विभाग",
                )}
              </h3>
              <div className="button-row">
                {complaint.departments?.map((code) => (
                  <Badge key={code}>{code}</Badge>
                ))}
              </div>
              <p className="caption">
                {t(
                  "One complaint reference. Every linked task must finish before the complaint can close.",
                  "एक शिकायत संख्या। शिकायत बंद होने से पहले सभी जुड़े कार्य पूरे होने चाहिए।",
                )}
              </p>
              {complaint.tasks?.map((item) => (
                <div className="coordination-card" key={item.id}>
                  <div className="button-row">
                    <strong>{item.department || t("Review", "समीक्षा")}</strong>
                    <Badge>
                      {item.related_task_id
                        ? t("Supporting desk", "सहयोगी विभाग")
                        : t("Primary responsibility", "मुख्य जिम्मेदारी")}
                    </Badge>
                    <Status value={item.status} />
                  </div>
                  <p>{item.summary}</p>
                  {item.routing_reason && (
                    <p className="caption">{item.routing_reason}</p>
                  )}
                  {item.id !== id && (
                    <button
                      className="btn btn-outline btn-sm"
                      onClick={() => onSelectTask?.(item.id)}
                    >
                      {t("Open departmental work", "विभागीय कार्य खोलें")} ·{" "}
                      {complaint.public_id}-{item.suffix}
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}
          <div className="detail-section">
            <h3>{t("Why this priority?", "यह प्राथमिकता क्यों?")}</h3>
            <div className="priority-components">
              {Object.entries(task.priority_breakdown || {}).map(
                ([key, value]) => (
                  <div key={key}>
                    <span>{humanize(key)}</span>
                    <strong>{Number(value).toFixed(1)}</strong>
                  </div>
                ),
              )}
            </div>
            <p className="caption">
              {t(
                "Score combines configured severity, age, linked reports, recurrence and escalation. Classification is an AI suggestion; routing follows the category-to-desk mapping.",
                "स्कोर में गंभीरता, समय, जुड़ी शिकायतें और एस्केलेशन शामिल हैं। वर्गीकरण एआई का सुझाव है; विभाग नियमों से तय होता है।",
              )}
            </p>
          </div>
          {estimate && (
            <div className="estimate-box">
              <Icon name="clock" />
              <div>
                <strong>{t("Resolution guidance", "समाधान समय")}</strong>
                <p>
                  {estimate.historical
                    ? `${estimate.historical.lower_hours}–${estimate.historical.upper_hours} hours · ${estimate.sample_count} verified closures`
                    : `${estimate.sla_hours} hour SLA target · ${estimate.sample_count} comparable verified closures`}
                </p>
                <small>{estimate.basis}</small>
              </div>
            </div>
          )}
          <div className="detail-section">
            <h3>{t("Assignment & progress", "जिम्मेदारी और प्रगति")}</h3>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                action(
                  () =>
                    api.updateWorkflow(id, {
                      officer,
                      assigned_to: assignee || null,
                      status,
                      note,
                    }),
                  t("Progress saved.", "प्रगति दर्ज हुई।"),
                );
              }}
            >
              <label className="field-label">
                {t("Acting officer", "कार्रवाई करने वाले अधिकारी")}
                <input
                  required
                  value={officer}
                  onChange={(e) => setOfficer(e.target.value)}
                  maxLength={100}
                />
              </label>
              <label className="field-label">
                {t("Assigned officer / team", "जिम्मेदार अधिकारी / टीम")}
                <input
                  value={assignee}
                  onChange={(e) => setAssignee(e.target.value)}
                  maxLength={100}
                />
              </label>
              <label className="field-label">
                {t("Work status", "कार्य की स्थिति")}
                <select
                  value={status}
                  onChange={(e) => setStatus(e.target.value)}
                >
                  {[
                    "open",
                    "scheduled",
                    "in_progress",
                    "awaiting_verification",
                  ].map((s) => (
                    <option key={s} value={s}>
                      {humanize(s)}
                    </option>
                  ))}
                </select>
              </label>
              <label className="field-label">
                {t("Action note / reason", "कार्रवाई / कारण")}
                <textarea
                  required
                  rows={3}
                  value={note}
                  onChange={(e) => setNote(e.target.value)}
                  maxLength={2000}
                />
              </label>
              <button
                className="btn btn-primary"
                disabled={
                  busy || task.status === "closed" || resolution?.is_duplicate
                }
              >
                {t("Save progress", "प्रगति दर्ज करें")}
              </button>
            </form>
            <button
              className="btn btn-primary"
              disabled={
                busy ||
                task.status === "closed" ||
                resolution?.is_duplicate ||
                resolution?.can_confirm ||
                !officer.trim() ||
                !note.trim()
              }
              onClick={() =>
                action(
                  () => api.officerResolved(id, { officer, note }),
                  t(
                    "Work marked resolved. The 48-hour citizen response window has started.",
                    "कार्य हल हुआ चिह्नित। नागरिक की पुष्टि के लिए 48 घंटे शुरू।",
                  ),
                )
              }
            >
              {t(
                "Mark work resolved · request citizen confirmation",
                "कार्य हल हुआ · नागरिक पुष्टि मांगें",
              )}
            </button>
            <p className="caption">
              {t(
                "Use the officer and action note fields above. Evidence assessments support review; they cannot close work on their own.",
                "ऊपर अधिकारी और कार्रवाई का विवरण भरें। साक्ष्य समीक्षा में मदद करते हैं; वे अकेले कार्य बंद नहीं करते।",
              )}
            </p>
            {!resolution?.is_duplicate && task.status !== "closed" && (
              <div className="detail-section">
                <h3>{t("Link a duplicate complaint", "दोहराई शिकायत जोड़ें")}</h3>
                <p className="caption">
                  {t(
                    "Choose the same incident after checking its location and description. The earliest report becomes the parent; references are retained. Use the action note to explain the match.",
                    "स्थान और विवरण जांचकर इसी घटना की शिकायत चुनें। सबसे पहली शिकायत मूल बनेगी; सभी आईडी रहेंगी। कार्रवाई के विवरण में कारण लिखें।",
                  )}
                </p>
                <label className="field-label">
                  {t("Matching report", "मिलती शिकायत")}
                  <select
                    value={duplicateTarget}
                    onChange={(e) => setDuplicateTarget(e.target.value)}
                  >
                    <option value="">
                      {t("Select a matching complaint", "मिलती शिकायत चुनें")}
                    </option>
                    {parentCandidates
                      .filter(
                        (item) =>
                          item.id !== id &&
                          item.grievance_id !== task.grievance_id &&
                          item.category === task.category &&
                          item.department === task.department &&
                          item.status !== "closed",
                      )
                      .map((item) => (
                        <option key={item.id} value={item.id}>
                          {item.public_id}-{item.suffix} · {item.summary}
                        </option>
                      ))}
                  </select>
                </label>
                <button
                  className="btn btn-outline"
                  disabled={
                    busy || !duplicateTarget || !officer.trim() || !note.trim()
                  }
                  onClick={() =>
                    action(
                      () =>
                        api.markDuplicate(id, {
                          parent_task_id: Number(duplicateTarget),
                          officer,
                          note,
                        }),
                      t(
                        "Duplicate linked to the earliest report.",
                        "दोहराई शिकायत सबसे पहली शिकायत से जुड़ गई।",
                      ),
                    )
                  }
                >
                  {t("Confirm duplicate", "दोहराव की पुष्टि करें")}
                </button>
              </div>
            )}
          </div>
          <div className="detail-section">
            <h3>
              {t("Correct routing or request help", "विभाग सुधारें या मदद लें")}
            </h3>
            <label className="field-label">
              {t("Destination department", "संबंधित विभाग")}
              <select
                value={department}
                onChange={(e) => setDepartment(e.target.value)}
              >
                {departments.map((d) => (
                  <option key={d.code} value={d.code}>
                    {d.name}
                  </option>
                ))}
              </select>
            </label>
            <div className="button-row">
              <button
                className="btn btn-outline"
                disabled={
                  busy ||
                  task.status === "closed" ||
                  !officer.trim() ||
                  !department
                }
                onClick={() =>
                  action(
                    () =>
                      api.rerouteTask(id, {
                        department_code: department,
                        officer,
                      }),
                    t("Routing corrected.", "विभाग सुधारा गया।"),
                  )
                }
              >
                {t("Reroute", "विभाग बदलें")}
              </button>
            </div>
            <h4>
              {t("Coordinate additional departments", "अन्य विभागों का सहयोग")}
            </h4>
            <p className="caption">
              {t(
                "Select every desk needed for this issue. Each receives linked work under the same complaint; your current desk keeps its responsibility. Add the reason in the action note above.",
                "इस समस्या के लिए सभी आवश्यक विभाग चुनें। हर विभाग को इसी शिकायत में जुड़ा कार्य मिलेगा; वर्तमान विभाग की जिम्मेदारी बनी रहेगी। ऊपर कार्रवाई का कारण लिखें।",
              )}
            </p>
            <div
              className="department-options"
              role="group"
              aria-label={t("Supporting departments", "सहयोगी विभाग")}
            >
              {departments
                .filter((d) => d.code !== task.department)
                .map((d) => (
                  <label key={d.code} className="department-choice">
                    <input
                      type="checkbox"
                      disabled={busy || task.status === "closed"}
                      checked={selectedDepartments.includes(d.code)}
                      onChange={(e) =>
                        setSelectedDepartments((current) =>
                          e.target.checked
                            ? [...current, d.code]
                            : current.filter((code) => code !== d.code),
                        )
                      }
                    />
                    <span>
                      {d.name} <small>{d.code}</small>
                    </span>
                  </label>
                ))}
            </div>
            <button
              className="btn btn-outline"
              disabled={
                busy ||
                task.status === "closed" ||
                !selectedDepartments.length ||
                !note.trim() ||
                !officer.trim()
              }
              onClick={() =>
                action(
                  () =>
                    api.referMany(id, {
                      department_codes: selectedDepartments,
                      officer,
                      reason: note,
                    }),
                  t(
                    "Department work created; existing active referrals were reused.",
                    "विभागीय कार्य भेजा गया; पहले से सक्रिय कार्य दोबारा नहीं बनाए गए।",
                  ),
                )
              }
            >
              {t("Send to selected departments", "चुने गए विभागों को भेजें")}
            </button>
            <h4>{t("Escalate to a higher authority", "उच्च अधिकारी को भेजें")}</h4>
            <p className="caption">
              {t("Current authority", "वर्तमान स्तर")}: {task.escalation_label}.{" "}
              {t(
                "The responsible desk stays assigned. A reason and acting officer are required.",
                "विभाग की जिम्मेदारी बनी रहेगी। कारण और कार्रवाई करने वाले अधिकारी जरूरी हैं।",
              )}
            </p>
            {task.escalation_level < 3 && (
              <label className="field-label">
                {t("Target authority", "उच्च अधिकारी का स्तर")}
                <select
                  aria-label={t("Target authority", "उच्च अधिकारी का स्तर")}
                  disabled={busy || task.status === "closed"}
                  value={targetLevel}
                  onChange={(e) => setTargetLevel(Number(e.target.value))}
                >
                  {[
                    { level: 1, label: t("Department head", "विभाग प्रमुख") },
                    { level: 2, label: t("District admin", "जिला प्रशासन") },
                    { level: 3, label: t("Field audit", "स्थलीय जांच") },
                  ]
                    .filter((item) => item.level > (task.escalation_level || 0))
                    .map((item) => (
                      <option value={item.level} key={item.level}>
                        {item.label}
                      </option>
                    ))}
                </select>
              </label>
            )}
            <button
              className="btn btn-outline"
              disabled={
                busy ||
                task.status === "closed" ||
                !note.trim() ||
                !officer.trim() ||
                task.escalation_level >= 3
              }
              onClick={() =>
                action(
                  () =>
                    api.escalateTask(id, {
                      officer,
                      reason: note,
                      target_level: targetLevel,
                    }),
                  t(
                    "Sent to the selected higher authority.",
                    "चुने गए उच्च अधिकारी को भेजा गया।",
                  ),
                )
              }
            >
              {t("Escalate", "उच्च अधिकारी को भेजें")}
            </button>
          </div>
          <div className="detail-section">
            <h3>{t("Evidence & verification", "साक्ष्य और सत्यापन")}</h3>
            {verification?.verification && (
              <Notice>
                <Status value={verification.verification.outcome} />
                <ul>
                  {(verification.verification.reasons || []).map(
                    (reason, i) => (
                      <li key={i}>{reason}</li>
                    ),
                  )}
                </ul>
              </Notice>
            )}
            <label className="field-label">
              {t("Evidence type", "साक्ष्य का प्रकार")}
              <select value={kind} onChange={(e) => setKind(e.target.value)}>
                <option value="after">
                  {t("After repair", "मरम्मत के बाद")}
                </option>
                <option value="before">
                  {t("Before repair", "मरम्मत से पहले")}
                </option>
              </select>
            </label>
            <input
              aria-label="Evidence photo"
              type="file"
              accept="image/jpeg,image/png"
              onChange={(e) => setFile(e.target.files?.[0] || null)}
            />
            <button
              className="btn btn-primary"
              disabled={!file || busy}
              onClick={() =>
                action(
                  () => api.uploadEvidence(id, { kind, file }),
                  t(
                    "Evidence recorded and verification updated.",
                    "साक्ष्य दर्ज और सत्यापन अपडेट हुआ।",
                  ),
                )
              }
            >
              {t("Upload evidence", "साक्ष्य अपलोड करें")}
            </button>
            <p className="caption">
              {t(
                "Metadata inconsistencies are flagged for review. Missing EXIF does not establish wrongdoing.",
                "मेटाडेटा में अंतर समीक्षा के लिए चिह्नित होता है। EXIF न होना गलत काम का प्रमाण नहीं है।",
              )}
            </p>
          </div>
          {cluster && (
            <div className="detail-section">
              <h3>
                {t("Related complaints", "संबंधित शिकायतें")}{" "}
                <Badge>{cluster.size}</Badge>
              </h3>
              <p>{cluster.title}</p>
              {cluster.tasks?.map((item) => (
                <div className="list-row" key={item.task_id}>
                  <span>
                    {item.public_id}-{item.suffix}
                  </span>
                  <Status value={item.status} />
                </div>
              ))}
              <button
                className="btn btn-outline"
                disabled={busy || !officer.trim()}
                onClick={() =>
                  action(
                    () =>
                      api.setClusterStatus(cluster.id, {
                        status: "in_progress",
                        officer,
                      }),
                    t("Linked work marked in progress.", "जुड़ा कार्य शुरू हुआ।"),
                  )
                }
              >
                {t("Start linked work", "जुड़ा कार्य शुरू करें")}
              </button>
            </div>
          )}
          {history.length > 0 && (
            <div className="detail-section">
              <h3>{t("Escalation history", "एस्केलेशन इतिहास")}</h3>
              {history.map((item) => (
                <div className="history-row" key={item.id}>
                  <strong>{humanize(item.kind)}</strong>
                  <p>{item.reason}</p>
                  <small>{dateTime(item.created_at)}</small>
                </div>
              ))}
            </div>
          )}
          <small>
            {t("Last update", "अंतिम अपडेट")}: {dateTime(workflow?.updated_at)}
          </small>
        </>
      )}
    </Drawer>
  );
}
