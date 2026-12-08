import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { api } from "../../api";
import IssueLocationMap from "../../components/IssueLocationMap";
import { useLang } from "../../context/LangContext";
import {
  Badge,
  Empty,
  Icon,
  Loading,
  Notice,
  PageHeading,
  Status,
  dateTime,
  humanize,
} from "../../components/UI";
export default function TrackSection() {
  const { t } = useLang();
  const [params, setParams] = useSearchParams();
  const [query, setQuery] = useState(params.get("id") || ""),
    [data, setData] = useState(null),
    [events, setEvents] = useState([]),
    [estimates, setEstimates] = useState({}),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [notice, setNotice] = useState("");
  const load = async (id) => {
    if (!id.trim()) return;
    setBusy(true);
    setError("");
    try {
      const result = await api.getGrievance(id.trim().toUpperCase());
      setData(result);
      const [timeline, ...targets] = await Promise.all([
        api.timeline(result.public_id),
        ...result.tasks.map((task) => api.estimate(task.id)),
      ]);
      setEvents(timeline);
      setEstimates(
        Object.fromEntries(
          result.tasks.map((task, index) => [task.id, targets[index]]),
        ),
      );
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  };
  useEffect(() => {
    const id = params.get("id");
    if (id) {
      setQuery(id);
      load(id);
    }
  }, [params.get("id")]);
  const confirm = async (id, resolved) => {
    setBusy(true);
    setError("");
    try {
      const response = await api.citizenConfirm(id, { resolved });
      setNotice(
        resolved
          ? t(
              `Your confirmation was recorded. Verification outcome: ${response.outcome}.`,
              `पुष्टि दर्ज हुई। सत्यापन परिणाम: ${response.outcome}।`,
            )
          : t(
              "Your complaint has been reopened for review.",
              "शिकायत दोबारा समीक्षा के लिए खोली गई।",
            ),
      );
      await load(data.public_id);
    } catch (e) {
      setError(e.message);
      setBusy(false);
    }
  };
  return (
    <>
      <PageHeading
        eyebrow={t("CITIZEN SERVICES", "नागरिक सेवाएं")}
        title={t("Every update, in one place.", "हर अपडेट, एक जगह।")}
        description={t(
          "Track the right desk, service time target, and action taken on your complaint.",
          "अपनी शिकायत का विभाग, समय लक्ष्य और की गई कार्रवाई देखें।",
        )}
      />
      <form
        className="panel tracking-search"
        onSubmit={(e) => {
          e.preventDefault();
          setNotice("");
          const id = query.trim().toUpperCase();
          if (params.get("id") === id) load(id);
          else setParams({ id });
        }}
      >
        <label className="field-label" htmlFor="tracking-reference">
          {t("Complaint reference", "शिकायत आईडी")}
        </label>
        <div className="input-row">
          <div className="search-input">
            <Icon name="search" />
            <input
              id="tracking-reference"
              required
              placeholder="JS-1000"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </div>
          <button className="btn btn-primary" disabled={busy}>
            {busy
              ? t("Checking…", "खोज जारी…")
              : t("Find my complaint", "शिकायत खोजें")}
          </button>
        </div>
        <p className="caption">
          {t(
            "Use the reference you received after submitting your complaint.",
            "शिकायत दर्ज करने के बाद मिली आईडी इस्तेमाल करें।",
          )}
        </p>
      </form>
      <Notice tone="error">{error}</Notice>
      <Notice tone="success">{notice}</Notice>
      {busy && !data ? (
        <Loading />
      ) : data ? (
        <div className="tracking-layout">
          <div>
            <section className="panel">
              <div className="panel-heading">
                <div>
                  <div className="eyebrow">
                    {t("COMPLAINT REFERENCE", "शिकायत आईडी")}
                  </div>
                  <h2 className="reference-heading">{data.public_id}</h2>
                </div>
                <Status value={data.status} />
              </div>
              <p>{data.masked_text}</p>
              <IssueLocationMap
                lat={data.lat}
                lng={data.lng}
                resolution={data.location_resolution}
                label={data.location_text}
              />
              <div className="metadata-row">
                <span>
                  <Icon
                    name={data.channel === "phone_call" ? "mic" : "inbox"}
                    size={16}
                  />
                  {data.channel === "whatsapp"
                    ? "WhatsApp"
                    : data.channel === "phone_call"
                      ? t("Phone call", "फोन कॉल")
                      : humanize(data.channel || "web")}
                </span>
                <span>
                  <Icon name="pin" size={16} />
                  {data.location_text ||
                    t("Location under review", "स्थान की समीक्षा जारी")}
                </span>
                <span>
                  <Icon name="clock" size={16} />
                  {dateTime(data.created_at)}
                </span>
              </div>
              {data.needs_review && (
                <Notice tone="warning">
                  {t(
                    "An officer is reviewing the details.",
                    "अधिकारी विवरण की समीक्षा कर रहे हैं।",
                  )}
                </Notice>
              )}
            </section>
            {data.tasks.map((task) => {
              const estimate = estimates[task.id];
              return (
                <section className="panel" key={task.id}>
                  <div className="panel-heading">
                    <div>
                      <span className="eyebrow">
                        {data.public_id}-{task.suffix}
                      </span>
                      <h3>{humanize(task.category)}</h3>
                    </div>
                    <Status value={task.status} />
                  </div>
                  <p>{task.summary}</p>
                  <Badge>
                    {task.related_task_id
                      ? t("Supporting department", "सहयोगी विभाग")
                      : t("Primary responsibility", "मुख्य जिम्मेदारी")}
                  </Badge>
                  {task.routing_reason && (
                    <p className="caption">{task.routing_reason}</p>
                  )}
                  <div className="task-facts">
                    <div>
                      <small>{t("Assigned desk", "विभाग")}</small>
                      <strong>
                        {task.department || t("Human review", "अधिकारी समीक्षा")}
                      </strong>
                    </div>
                    <div>
                      <small>{t("Urgency", "तात्कालिकता")}</small>
                      <Status value={task.urgency} />
                    </div>
                    <div>
                      <small>
                        {t("SLA target · IST", "सेवा समय लक्ष्य · IST")}
                      </small>
                      <strong>{dateTime(task.sla_due_at)}</strong>
                    </div>
                  </div>
                  {estimate && (
                    <div className="estimate-box">
                      <Icon name="clock" />
                      <div>
                        <strong>
                          {estimate.historical
                            ? t(
                                `Typical resolution: ${estimate.historical.lower_hours}–${estimate.historical.upper_hours} hours`,
                                `आम समाधान समय: ${estimate.historical.lower_hours}–${estimate.historical.upper_hours} घंटे`,
                              )
                            : t(
                                `Service target: ${estimate.sla_hours} hours from registration`,
                                `सेवा लक्ष्य: दर्ज होने के ${estimate.sla_hours} घंटे के भीतर`,
                              )}
                        </strong>
                        <p>
                          {estimate.historical
                            ? t(
                                `Based on ${estimate.sample_count} comparable verified closures. This is an estimate, not a guarantee.`,
                                `सत्यापित ${estimate.sample_count} समान मामलों पर आधारित अनुमान।`,
                              )
                            : t(
                                `There are ${estimate.sample_count} comparable verified closures; at least 5 are needed for a historical estimate.`,
                                `इतिहास आधारित अनुमान के लिए कम से कम 5 समान सत्यापित मामले चाहिए। अभी ${estimate.sample_count} हैं।`,
                              )}
                        </p>
                      </div>
                    </div>
                  )}
                  <div className="verification-actions">
                    <strong>
                      {t(
                        "Has the problem been resolved?",
                        "क्या समस्या हल हो गई?",
                      )}
                    </strong>
                    <div className="button-row">
                      {task.status !== "closed" && (
                        <button
                          className="btn btn-primary"
                          disabled={busy}
                          onClick={() => confirm(task.id, true)}
                        >
                          <Icon name="check" size={16} />
                          {t("Yes, resolved", "हाँ, हल हो गई")}
                        </button>
                      )}
                      <button
                        className="btn btn-outline"
                        disabled={busy}
                        onClick={() => confirm(task.id, false)}
                      >
                        {task.status === "closed"
                          ? t("Reopen this issue", "शिकायत दोबारा खोलें")
                          : t("No, still unresolved", "नहीं, हल नहीं हुई")}
                      </button>
                    </div>
                    <small>
                      {t(
                        "Closure also depends on the available verification evidence.",
                        "शिकायत बंद करने के लिए उपलब्ध सत्यापन साक्ष्य भी देखे जाते हैं।",
                      )}
                    </small>
                  </div>
                </section>
              );
            })}
          </div>
          <aside className="panel timeline-panel">
            <div className="panel-heading">
              <h2>{t("Activity timeline", "कार्रवाई का क्रम")}</h2>
              <Icon name="clock" />
            </div>
            {events.length ? (
              <ol className="timeline">
                {events.map((event) => (
                  <li key={event.id}>
                    <span className="timeline-node" />
                    <div>
                      <strong>{humanize(event.action)}</strong>
                      <p>
                        {event.detail?.note ||
                          event.detail?.reason ||
                          event.detail?.status ||
                          event.detail?.outcome ||
                          t(
                            "Action recorded in the audit trail",
                            "ऑडिट में कार्रवाई दर्ज हुई",
                          )}
                      </p>
                      <small>
                        {dateTime(event.created_at)} · {event.actor}
                      </small>
                    </div>
                  </li>
                ))}
              </ol>
            ) : (
              <Empty
                title={t("No recorded actions yet", "अभी कोई कार्रवाई दर्ज नहीं")}
                description={t(
                  "Future actions will appear here.",
                  "आगे की कार्रवाई यहां दिखेगी।",
                )}
              />
            )}
          </aside>
        </div>
      ) : (
        <section className="panel">
          <Empty
            icon="search"
            title={t(
              "Follow your complaint’s journey",
              "अपनी शिकायत की प्रगति देखें",
            )}
            description={t(
              "Enter a complaint reference to see its status and timeline.",
              "शिकायत आईडी डालकर स्थिति और कार्रवाई देखें।",
            )}
          />
        </section>
      )}
    </>
  );
}
