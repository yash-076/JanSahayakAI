import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api } from "../../api";
import { useLang } from "../../context/LangContext";
import TaskDetail from "./TaskDetail";
import {
  Badge,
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
export default function Officer({
  initialTab = "tasks",
  initialAuthority = "",
}) {
  const navigate = useNavigate();
  const { t } = useLang();
  const [tasks, setTasks] = useState([]),
    [reviews, setReviews] = useState([]),
    [departments, setDepartments] = useState([]),
    [tab] = useState(initialTab),
    [department, setDepartment] = useState(""),
    [status, setStatus] = useState("active"),
    [authority, setAuthority] = useState(initialAuthority),
    [query, setQuery] = useState(""),
    [includeDuplicates, setIncludeDuplicates] = useState(false),
    [selected, setSelected] = useState(null),
    [reviewDetails, setReviewDetails] = useState({}),
    [loading, setLoading] = useState(true),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [notice, setNotice] = useState("");
  const load = async () => {
    setError("");
    setLoading(true);
    try {
      const [items, queue, catalog] = await Promise.all([
        api.getTasks(),
        api.getReviewQueue(),
        api.catalog(),
      ]);
      setTasks(items);
      setReviews(queue);
      setDepartments(catalog.departments);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  };
  useEffect(() => {
    load();
  }, []);
  const primaryTasks = tasks.filter((item) => !item.is_duplicate);
  const filtered = tasks.filter(
    (item) =>
      (includeDuplicates || !item.is_duplicate) &&
      (!department || item.department === department) &&
      (!authority ||
        (authority === "escalated"
          ? item.escalation_level > 0
          : item.escalation_level === Number(authority))) &&
      (status === "active"
        ? item.status !== "closed"
        : !status || item.status === status) &&
      `${item.public_id} ${item.summary} ${item.category}`
        .toLowerCase()
        .includes(query.toLowerCase()),
  );
  const inspect = async (id) => {
    setError("");
    try {
      const detail = await api.getGrievance(id);
      setReviewDetails((previous) => ({ ...previous, [id]: detail }));
    } catch (e) {
      setError(e.message);
    }
  };
  const refresh = async () => {
    setBusy(true);
    setError("");
    try {
      const result = await api.refreshPriority();
      setNotice(
        t(
          `Updated ${result.updated} tasks; ${result.newly_escalated} newly escalated.`,
          `कार्य अपडेट: ${result.updated}; नए एस्केलेशन: ${result.newly_escalated}।`,
        ),
      );
      await load();
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <>
      <PageHeading
        eyebrow={t("CASE MANAGEMENT", "कार्य प्रबंधन")}
        title={t(
          "The right action. At the right time.",
          "सही समय पर सही कार्रवाई।",
        )}
        description={t(
          "A prioritized work queue, with the context to make better decisions.",
          "प्राथमिकता के अनुसार कार्य और निर्णय के लिए जरूरी जानकारी।",
        )}
        actions={
          <button className="btn btn-outline" disabled={busy} onClick={refresh}>
            <Icon name="refresh" />
            {t("Refresh SLA & priority", "समय सीमा और प्राथमिकता अपडेट करें")}
          </button>
        }
      />
      <div className="stats-grid">
        <Stat
          label={t("Active tasks", "सक्रिय कार्य")}
          value={
            loading
              ? null
              : primaryTasks.filter((i) => i.status !== "closed").length
          }
          note={t("Across all desks", "सभी विभागों में")}
          icon="inbox"
        />
        <Stat
          label={t("Overdue", "समय सीमा पार")}
          value={loading ? null : primaryTasks.filter((i) => i.overdue).length}
          note={t("Require immediate attention", "तुरंत ध्यान जरूरी")}
          tone="red"
          icon="clock"
        />
        <Stat
          label={t("Human review", "अधिकारी समीक्षा")}
          value={loading ? null : reviews.length}
          note={t("Complaints awaiting a decision", "निर्णय की प्रतीक्षा में")}
          tone="amber"
          icon="shield"
        />
        <Stat
          label={t("Completed tasks", "पूरे हुए कार्य")}
          value={
            loading
              ? null
              : primaryTasks.filter((i) => i.status === "closed").length
          }
          note={t("Recorded as closed", "बंद किए गए कार्य")}
          icon="check"
        />
      </div>
      <Notice tone="error">{error}</Notice>
      <Notice tone="success">{notice}</Notice>
      <section className="panel table-panel">
        <div className="panel-heading">
          <div className="underlined-tabs">
            <button
              className={tab === "tasks" ? "active" : ""}
              onClick={() => navigate("/officer")}
            >
              {t("Work queue", "कार्य सूची")} <Badge>{primaryTasks.length}</Badge>
            </button>
            <button
              className={tab === "reviews" ? "active" : ""}
              onClick={() => navigate("/officer/review")}
            >
              {t("Review inbox", "समीक्षा सूची")}{" "}
              <Badge tone="amber">{reviews.length}</Badge>
            </button>
          </div>
          <button className="icon-btn" onClick={load} aria-label="Reload queue">
            <Icon name="refresh" />
          </button>
        </div>
        {tab === "tasks" ? (
          <>
            <label className="department-choice">
              <input
                type="checkbox"
                checked={includeDuplicates}
                onChange={(e) => setIncludeDuplicates(e.target.checked)}
              />
              {t("Show linked duplicate reports", "जुड़ी दोहराई शिकायतें दिखाएं")} ·{" "}
              {tasks.length - primaryTasks.length}
            </label>
            <div className="table-toolbar">
              <div className="search-input">
                <Icon name="search" />
                <input
                  aria-label="Search cases"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder={t(
                    "Search reference, issue or category…",
                    "आईडी, समस्या या श्रेणी खोजें…",
                  )}
                />
              </div>
              <select
                aria-label="Filter department"
                value={department}
                onChange={(e) => setDepartment(e.target.value)}
              >
                <option value="">{t("All departments", "सभी विभाग")}</option>
                {departments.map((d) => (
                  <option key={d.code} value={d.code}>
                    {d.name}
                  </option>
                ))}
              </select>
              <select
                aria-label="Filter authority"
                value={authority}
                onChange={(e) => setAuthority(e.target.value)}
              >
                <option value="">
                  {t("All authority levels", "सभी अधिकारी स्तर")}
                </option>
                <option value="escalated">
                  {t("All escalated work", "सभी एस्केलेट किए कार्य")}
                </option>
                <option value="1">{t("Department head", "विभाग प्रमुख")}</option>
                <option value="2">{t("District admin", "जिला प्रशासन")}</option>
                <option value="3">{t("Field audit", "स्थलीय जांच")}</option>
              </select>
              <select
                aria-label="Filter status"
                value={status}
                onChange={(e) => setStatus(e.target.value)}
              >
                <option value="active">
                  {t("Active tasks", "सक्रिय कार्य")}
                </option>
                <option value="">{t("All statuses", "सभी स्थितियां")}</option>
                {[
                  "open",
                  "scheduled",
                  "in_progress",
                  "awaiting_verification",
                  "reopened",
                  "closed",
                ].map((s) => (
                  <option key={s} value={s}>
                    {humanize(s)}
                  </option>
                ))}
              </select>
            </div>
            {loading ? (
              <Loading />
            ) : filtered.length ? (
              <>
                <div className="table-scroll">
                  <table>
                    <thead>
                      <tr>
                        <th>{t("Case / issue", "कार्य / समस्या")}</th>
                        <th>{t("Department", "विभाग")}</th>
                        <th>{t("Priority", "प्राथमिकता")}</th>
                        <th>{t("Status", "स्थिति")}</th>
                        <th>
                          {t("Service target · IST", "सेवा समय सीमा · IST")}
                        </th>
                        <th>
                          <span className="sr-only">Open</span>
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {filtered.map((task) => (
                        <tr key={task.id}>
                          <td>
                            <button
                              className="case-link"
                              onClick={() => setSelected(task.id)}
                            >
                              {task.public_id}-{task.suffix}
                            </button>
                            {task.report_count > 1 && (
                              <Badge tone="amber">
                                {task.report_count} {t("reports", "शिकायतें")}
                              </Badge>
                            )}
                            {task.is_duplicate && (
                              <small className="block">
                                {t("Linked to", "मूल शिकायत")}{" "}
                                {task.parent_public_id}
                              </small>
                            )}
                            <p className="table-summary">
                              {task.summary || humanize(task.category)}
                            </p>
                            <small>
                              {humanize(task.category)}
                              {task.cluster_id &&
                                ` · Cluster #${task.cluster_id}`}
                            </small>
                          </td>
                          <td>
                            <Badge>{task.department || "Review"}</Badge>
                            {task.related_task_id && (
                              <Badge>
                                {t("Supporting desk", "सहयोगी विभाग")}
                              </Badge>
                            )}
                          </td>
                          <td>
                            <Status value={task.urgency} />
                            <small className="block">
                              {t("Score", "स्कोर")}{" "}
                              {Number(task.priority_score || 0).toFixed(1)}
                            </small>
                          </td>
                          <td>
                            <Status value={task.status} />
                            {task.escalation_level > 0 && (
                              <small className="block">
                                {task.escalation_label}
                              </small>
                            )}
                          </td>
                          <td>
                            <span className={task.overdue ? "danger-text" : ""}>
                              {dateTime(task.sla_due_at)}
                            </span>
                            {task.overdue && (
                              <small className="block danger-text">
                                {t("Overdue", "समय सीमा पार")}
                              </small>
                            )}
                          </td>
                          <td>
                            <button
                              className="btn btn-small btn-outline"
                              onClick={() => setSelected(task.id)}
                            >
                              {t("Open", "खोलें")}
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                <div className="table-footer">
                  {t(
                    `${filtered.length} matching tasks · Highest priority first`,
                    `${filtered.length} कार्य · सबसे जरूरी पहले`,
                  )}
                </div>
              </>
            ) : (
              <Empty
                title={t("Your queue is clear", "कोई कार्य नहीं मिला")}
                description={t(
                  "Try another filter to find more cases.",
                  "दूसरा फ़िल्टर चुनकर कार्य खोजें।",
                )}
              />
            )}
          </>
        ) : loading ? (
          <Loading />
        ) : reviews.length ? (
          <div className="review-list">
            {reviews.map((item) => (
              <article className="review-item" key={item.id}>
                <div className="panel-heading">
                  <div>
                    <strong>{item.public_id}</strong>
                    <p>{item.masked_text}</p>
                  </div>
                  <Badge tone="amber">{t("Needs review", "समीक्षा जरूरी")}</Badge>
                </div>
                <small>
                  {humanize(item.review_reason)} · {dateTime(item.created_at)}
                </small>
                <div className="button-row">
                  <button
                    className="btn btn-outline"
                    onClick={() => inspect(item.public_id)}
                  >
                    {t("Inspect routing", "विभाग की समीक्षा करें")}
                  </button>
                </div>
                {reviewDetails[item.public_id]?.tasks.map((task) => (
                  <div className="list-row" key={task.id}>
                    <div>
                      <strong>{humanize(task.category)}</strong>
                      <p>{task.summary}</p>
                    </div>
                    <button
                      className="btn btn-small btn-primary"
                      onClick={() => setSelected(task.id)}
                    >
                      {t("Review task", "कार्य देखें")}
                    </button>
                  </div>
                ))}
              </article>
            ))}
          </div>
        ) : (
          <Empty
            icon="shield"
            title={t("No complaints awaiting review", "कोई समीक्षा लंबित नहीं")}
            description={t(
              "Uncertain classifications appear here for a human decision.",
              "अनिश्चित मामले अधिकारी के निर्णय के लिए यहां दिखेंगे।",
            )}
          />
        )}
      </section>
      {selected && (
        <TaskDetail
          key={selected}
          id={selected}
          departments={departments}
          parentCandidates={primaryTasks}
          onSelectTask={setSelected}
          onClose={() => setSelected(null)}
          onUpdate={load}
        />
      )}
    </>
  );
}
