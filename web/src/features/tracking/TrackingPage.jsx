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
  const [mine, setMine] = useState([]);
  const [page, setPage] = useState(1);
  useEffect(() => {
    setMine([]);
    api.myComplaints(page).then(setMine).catch(e => setError(e.message));
  }, [page]);
  const [query, setQuery] = useState(params.get("id") || ""),
    [data, setData] = useState(null),
    [events, setEvents] = useState([]),
    [estimates, setEstimates] = useState({}),
    [resolutions, setResolutions] = useState({}),
    [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [notice, setNotice] = useState("");
  const load = async (id) => {
    if (!id.trim()) return;
    setBusy(true);
    setError("");
    try {
      setData(null);
      const bundle = await api.privateTracking(id.trim().toUpperCase());
      setData(bundle.complaint);
      setEvents(bundle.timeline);
      setEstimates(bundle.estimates);
      setResolutions(bundle.resolutions);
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
              response.reasons?.join(" ") || "Your confirmation was recorded.",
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
      <section className="panel" aria-label={t("My complaints", "मेरी शिकायतें")}>
        <h2>{t("My complaints", "मेरी शिकायतें")}</h2>
        <p>{t("Only complaints submitted by your signed-in Telegram account appear here.", "यहां केवल आपके प्रवेश किए Telegram खाते की शिकायतें दिखती हैं।")}</p>
        {mine.map(item => <div key={item.public_id} className="metadata-row">
          <button className="btn btn-outline" onClick={() => { setQuery(item.public_id); if (params.get('id') === item.public_id) load(item.public_id); else setParams({id:item.public_id}); }}>{item.public_id}</button>
          <Status value={item.status} /><span>{item.summary}</span>
        </div>)}
        {!mine.length && <p>{t("No complaints on this page.", "इस पृष्ठ पर कोई शिकायत नहीं है।")}</p>}
        <div className="button-row">
          <button className="btn btn-outline" disabled={page === 1} onClick={() => setPage(page - 1)}>{t("Previous", "पिछला")}</button>
          <span>{page}</span>
          <button className="btn btn-outline" disabled={mine.length < 10} onClick={() => setPage(page + 1)}>{t("Next", "अगला")}</button>
        </div>
      </section>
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
              const resolution = resolutions[task.id];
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
                  {resolution?.report_count > 1 && (
                    <Notice>
                      <strong>
                        {resolution.report_count}{" "}
                        {t(
                          "reports linked to this issue",
                          "शिकायतें इस समस्या से जुड़ी हैं",
                        )}
                      </strong>
                      {resolution.is_duplicate && (
                        <p>
                          {t("Parent complaint", "मूल शिकायत")}:{" "}
                          <a
                            href={`/citizen/track?id=${encodeURIComponent(resolution.parent_public_id)}`}
                          >
                            {resolution.parent_public_id}
                          </a>
                          .{" "}
                          {t(
                            "Your reference remains valid. The parent reporter’s agreement closes the group; you can dispute if the issue remains.",
                            "आपकी आईडी मान्य रहेगी। मूल शिकायतकर्ता की सहमति से समूह बंद होगा; समस्या बाकी हो तो असहमति दर्ज करें।",
                          )}
                        </p>
                      )}
                    </Notice>
                  )}
                  {resolution?.request && (
                    <div className="estimate-box">
                      <Icon name="clock" />
                      <div>
                        <strong>
                          {t("Resolution request", "समाधान की पुष्टि")} ·{" "}
                          {humanize(resolution.request.status)}
                        </strong>
                        <p>{resolution.request.note}</p>
                        <small>
                          {t(
                            "Officer marked resolved",
                            "अधिकारी ने हल हुआ बताया",
                          )}
                          : {dateTime(resolution.request.opened_at)}
                        </small>
                        {resolution.can_confirm && (
                          <p>
                            {t("Please verify before", "इससे पहले पुष्टि करें")}:{" "}
                            {dateTime(resolution.request.due_at)}.{" "}
                            {t(
                              "If there is no reply, this issue and its duplicates will close automatically after 48 hours.",
                              "जवाब न मिलने पर 48 घंटे बाद यह समस्या और दोहराई शिकायतें स्वतः बंद होंगी।",
                            )}
                          </p>
                        )}
                        {resolution.request.closure_reason && (
                          <p>{humanize(resolution.request.closure_reason)}</p>
                        )}
                        {resolution.citizen_response && (
                          <p>
                            {t("Your response", "आपका जवाब")}:{" "}
                            {resolution.citizen_response.resolved
                              ? t("Resolved", "हल हो गई")
                              : t("Unresolved", "हल नहीं हुई")}
                          </p>
                        )}
                      </div>
                    </div>
                  )}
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
                          disabled={busy || !resolution?.can_confirm}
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
                        "An officer must first mark the work resolved. Confirm if fixed, or dispute to reopen every linked duplicate. Other departmental issues must be resolved separately.",
                        "पहले अधिकारी कार्य हल हुआ चिह्नित करेंगे। हल होने पर पुष्टि करें; असहमति पर सभी जुड़े दोहराव दोबारा खुलेंगे। अन्य विभागों की समस्याएं अलग हल होंगी।",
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
