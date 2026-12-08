import { useEffect, useState } from "react";
import { api } from "../api";
import { useLang } from "../context/LangContext";
import { Icon } from "./UI";
export default function ContactChannels() {
  const { t } = useLang();
  const [channels, setChannels] = useState(null);
  useEffect(() => {
    api
      .channelStatus()
      .then(setChannels)
      .catch(() => {});
  }, []);
  if (
    !channels?.worker_healthy ||
    (!channels?.whatsapp_ready && !channels?.voice_ready)
  )
    return null;
  return (
    <section className="contact-channels">
      <div>
        <strong>
          {t("Prefer WhatsApp or a call?", "WhatsApp या कॉल पर शिकायत करें?")}
        </strong>
        <p>
          {t(
            "Use the same complaint service. You will confirm your transcript and issue location before registration.",
            "उसी शिकायत सेवा का उपयोग करें। दर्ज करने से पहले पाठ और समस्या के स्थान की पुष्टि होगी।",
          )}
        </p>
      </div>
      <div className="button-row">
        {channels.whatsapp_ready && (
          <a
            className="btn btn-outline"
            href={`https://wa.me/${channels.whatsapp_number.replace("+", "")}`}
            target="_blank"
            rel="noreferrer"
          >
            <Icon name="text" size={18} />
            WhatsApp
          </a>
        )}
        {channels.voice_ready && (
          <a className="btn btn-outline" href={`tel:${channels.phone_number}`}>
            <Icon name="mic" size={18} />
            {t("Call", "कॉल करें")} · {channels.phone_number}
          </a>
        )}
      </div>
    </section>
  );
}
