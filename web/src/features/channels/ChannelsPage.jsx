import { useEffect, useState } from "react";
import { api } from "../../api";
import { useLang } from "../../context/LangContext";
import {
  Badge,
  Icon,
  Loading,
  Notice,
  PageHeading,
  Stat,
} from "../../components/UI";

export default function ChannelsPage() {
  const { t } = useLang();
  const [data, setData] = useState(null),
    [error, setError] = useState("");
  const load = async () => {
    setError("");
    try {
      setData(await api.channelStatus());
    } catch (e) {
      setError(e.message);
    }
  };
  useEffect(() => {
    load();
  }, []);
  return (
    <>
      <PageHeading
        eyebrow={t("INTAKE CHANNELS", "शिकायत के माध्यम")}
        title={t("WhatsApp & phone intake", "WhatsApp और फोन से शिकायत")}
        description={t(
          "Bring messages and calls into the same location-confirmed, multi-department complaint workflow.",
          "संदेश और कॉल को स्थान-पुष्टि वाली संयुक्त विभागीय शिकायत प्रक्रिया से जोड़ें।",
        )}
        actions={
          <button className="btn btn-outline" onClick={load}>
            <Icon name="refresh" />
            {t("Refresh status", "स्थिति अपडेट करें")}
          </button>
        }
      />
      <Notice tone="error">{error}</Notice>
      {!data ? (
        !error && <Loading />
      ) : (
        <>
          <div className="stats-grid">
            <Stat
              icon="inbox"
              label={t("WhatsApp", "WhatsApp")}
              value={
                data.whatsapp_ready
                  ? t("Configured", "कॉन्फ़िगर है")
                  : t("Not set up", "सेटअप बाकी")
              }
              note={
                data.whatsapp_number ||
                t(
                  "Sandbox or approved sender required",
                  "सैंडबॉक्स या अनुमोदित नंबर जरूरी",
                )
              }
            />
            <Stat
              icon="mic"
              label={t("Phone calls", "फोन कॉल")}
              value={
                data.voice_ready
                  ? t("Configured", "कॉन्फ़िगर है")
                  : t("Not set up", "सेटअप बाकी")
              }
              note={
                data.phone_number ||
                t(
                  "Voice-capable Twilio number required",
                  "कॉल समर्थित Twilio नंबर जरूरी",
                )
              }
            />
            <Stat
              icon="clock"
              label={t("Waiting inputs", "प्रतीक्षारत जानकारी")}
              value={data.queue?.queued || 0}
              note={t("Durable processing queue", "सुरक्षित प्रोसेसिंग सूची")}
            />
            <Stat
              icon="shield"
              label={t("Channel worker", "माध्यम प्रोसेसिंग")}
              value={
                data.worker_healthy
                  ? t("Running", "चालू")
                  : t("Inactive", "निष्क्रिय")
              }
              note={t(
                "Processes transcripts, routing and replies",
                "पाठ, रूटिंग और उत्तर संभालता है",
              )}
            />
          </div>
          <div className="channel-grid">
            <section className="panel">
              <div className="panel-heading">
                <h2>{t("Connection checklist", "कनेक्शन जांच")}</h2>
                <Badge tone={data.enabled ? "green" : "amber"}>
                  {data.enabled ? t("Enabled", "सक्षम") : t("Disabled", "बंद")}
                </Badge>
              </div>
              <ul className="channel-checklist">
                {[
                  [
                    data.credentials_configured,
                    t("Backend credentials", "बैकएंड क्रेडेंशियल"),
                  ],
                  [
                    data.public_url_configured,
                    t("Public HTTPS backend URL", "सार्वजनिक HTTPS बैकएंड URL"),
                  ],
                  [
                    data.whatsapp_ready,
                    t(
                      "WhatsApp sender configured and enabled",
                      "WhatsApp नंबर कॉन्फ़िगर और सक्षम",
                    ),
                  ],
                  [
                    data.voice_ready,
                    t(
                      "Phone number configured and enabled",
                      "फोन नंबर कॉन्फ़िगर और सक्षम",
                    ),
                  ],
                  [
                    data.worker_healthy,
                    t("Processing worker heartbeat", "प्रोसेसिंग वर्कर चालू"),
                  ],
                ].map(([ok, label]) => (
                  <li key={label}>
                    <Icon name={ok ? "check" : "clock"} size={18} />
                    <span>{label}</span>
                    <Badge tone={ok ? "green" : "amber"}>
                      {ok ? t("Ready", "तैयार") : t("Pending", "बाकी")}
                    </Badge>
                  </li>
                ))}
              </ul>
              <p className="caption">
                {t(
                  "Configuration status is not a live carrier test. Confirm the webhook settings in Twilio and run a real inbound test after activation.",
                  "कॉन्फ़िगरेशन स्थिति वास्तविक कॉल परीक्षण नहीं है। सक्रिय करने के बाद Twilio वेबहुक जांचें और असली आने वाला संदेश/कॉल टेस्ट करें।",
                )}
              </p>
            </section>
            <section className="panel">
              <h2>{t("Activation steps", "सक्रिय करने के चरण")}</h2>
              <ol className="channel-steps">
                <li>
                  {t(
                    "Activate the Twilio WhatsApp Sandbox and join it from your phone; select a voice-capable Twilio number for calls.",
                    "Twilio WhatsApp सैंडबॉक्स सक्रिय करें और अपने फोन से जुड़ें; कॉल के लिए कॉल समर्थित Twilio नंबर चुनें।",
                  )}
                </li>
                <li>
                  {t(
                    "Expose the backend through a public HTTPS address and fill the Twilio values in the backend .env. Keep credentials on the server.",
                    "बैकएंड को सार्वजनिक HTTPS पते पर उपलब्ध करें और बैकएंड .env में Twilio सेटिंग भरें। क्रेडेंशियल सर्वर पर रखें।",
                  )}
                </li>
                <li>
                  {t(
                    "Set these inbound webhooks to HTTP POST in Twilio:",
                    "Twilio में इन आने वाले वेबहुक को HTTP POST पर सेट करें:",
                  )}
                  <code>/webhooks/twilio/whatsapp</code>
                  <code>/webhooks/twilio/voice</code>
                </li>
                <li>
                  {t(
                    "Set TWILIO_ENABLED=true and restart the backend. The durable worker starts with the API.",
                    "TWILIO_ENABLED=true सेट करें और बैकएंड फिर चालू करें। प्रोसेसिंग वर्कर एपीआई के साथ शुरू होगा।",
                  )}
                </li>
              </ol>
              <a
                className="btn btn-outline"
                href="https://www.twilio.com/docs/whatsapp/quickstart"
                target="_blank"
                rel="noreferrer"
              >
                {t("Twilio setup guide", "Twilio सेटअप गाइड")} ↗
              </a>
            </section>
          </div>
          <section className="panel channel-delivery">
            <h2>{t("Processing & delivery", "प्रोसेसिंग और डिलीवरी")}</h2>
            <div className="channel-grid">
              <div>
                <h3>{t("Inbound inputs", "आने वाली जानकारी")}</h3>
                {Object.entries(data.queue || {}).length ? (
                  Object.entries(data.queue).map(([status, count]) => (
                    <div className="list-row" key={status}>
                      <span>{status}</span>
                      <strong>{count}</strong>
                    </div>
                  ))
                ) : (
                  <p>
                    {t("No channel inputs yet.", "अभी कोई जानकारी नहीं आई।")}
                  </p>
                )}
              </div>
              <div>
                <h3>{t("WhatsApp replies", "WhatsApp उत्तर")}</h3>
                {Object.entries(data.outbox || {}).length ? (
                  Object.entries(data.outbox).map(([status, count]) => (
                    <div className="list-row" key={status}>
                      <span>{status}</span>
                      <strong>{count}</strong>
                    </div>
                  ))
                ) : (
                  <p>
                    {t("No replies queued yet.", "अभी कोई उत्तर सूची में नहीं है।")}
                  </p>
                )}
              </div>
            </div>
            <p className="caption">
              {t(
                "Unknown delivery means the provider response was interrupted. Check Twilio logs before resending; automatic resends are held to avoid duplicate messages. Phone replies stay on the call; this integration does not send SMS.",
                "अज्ञात डिलीवरी का मतलब प्रदाता का जवाब बाधित हुआ। दोबारा भेजने से पहले Twilio रिकॉर्ड जांचें; दोहरे संदेश से बचने के लिए अपने आप दोबारा नहीं भेजते। फोन के उत्तर कॉल में ही मिलते हैं; SMS नहीं भेजे जाते।",
              )}
            </p>
          </section>
        </>
      )}
    </>
  );
}
