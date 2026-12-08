import { Link } from "react-router-dom";
import { useLang } from "../context/LangContext";
import { Icon } from "../components/UI";
import { Brand, LanguageSwitch, PortalFooter, SkipLink } from "./PortalChrome";
export default function PortalHome() {
  const { t } = useLang();
  const portals = [
    {
      role: "citizen",
      to: "/citizen",
      icon: "people",
      number: "01",
      title: t("Citizen", "नागरिक"),
      description: t(
        "Make your voice heard. Report a civic issue and follow its progress in one place.",
        "अपनी आवाज़ पहुंचाएं। नागरिक समस्या दर्ज करें और उसकी प्रगति एक जगह देखें।",
      ),
      features: [
        t("Text, voice & photo complaints", "टेक्स्ट, आवाज़ और फोटो से शिकायत"),
        t("Confirmed issue location", "समस्या का पुष्ट स्थान"),
        t("Tracking & resolution confirmation", "स्थिति और समाधान की पुष्टि"),
      ],
      cta: t("Open citizen portal", "नागरिक पोर्टल खोलें"),
    },
    {
      role: "officer",
      to: "/officer",
      icon: "inbox",
      number: "02",
      title: t("Officer", "अधिकारी"),
      description: t(
        "Turn reports into action. Manage your queue and coordinate across departments.",
        "शिकायतों पर कार्रवाई करें। कार्य सूची संभालें और विभागों के साथ समन्वय करें।",
      ),
      features: [
        t("Prioritized departmental tasks", "प्राथमिकता वाली विभागीय सूची"),
        t("Referrals & authority escalation", "सहयोग और उच्च अधिकारी तक एस्केलेशन"),
        t("Evidence & progress updates", "साक्ष्य और प्रगति अपडेट"),
      ],
      cta: t("Open officer portal", "अधिकारी पोर्टल खोलें"),
    },
    {
      role: "admin",
      to: "/admin",
      icon: "chart",
      number: "03",
      title: t("Admin", "प्रशासन"),
      description: t(
        "Understand demand. Monitor service performance and address recurring problems.",
        "सेवा मांग समझें। कार्य प्रदर्शन देखें और बार-बार की समस्याएं पहचानें।",
      ),
      features: [
        t("District & department insights", "जिला और विभागीय विश्लेषण"),
        t("Backlogs & recurrence alerts", "लंबित कार्य और आवर्ती समस्याएं"),
        t("Audit history & AI quality", "ऑडिट इतिहास और एआई गुणवत्ता"),
      ],
      cta: t("Open admin portal", "प्रशासन पोर्टल खोलें"),
    },
  ];
  return (
    <div className="portal-home">
      <SkipLink />
      <header className="portal-home-header">
        <Brand />
        <LanguageSwitch />
      </header>
      <main id="main-content" className="portal-home-content">
        <div className="portal-intro">
          <span className="eyebrow">
            {t("CONNECTED PUBLIC SERVICE", "जुड़ी हुई जनसेवा")}
          </span>
          <h1>
            {t(
              "A dedicated space for every responsibility.",
              "हर जिम्मेदारी के लिए अलग कार्यक्षेत्र।",
            )}
          </h1>
          <p>
            {t(
              "Choose your portal to report an issue, manage its resolution or oversee public services.",
              "समस्या दर्ज करने, समाधान संभालने या जनसेवाओं का निरीक्षण करने के लिए अपना पोर्टल चुनें।",
            )}
          </p>
        </div>
        <div className="portal-cards">
          {portals.map((portal) => (
            <article
              className={`portal-card portal-card-${portal.role}`}
              key={portal.role}
            >
              <div className="portal-card-top">
                <span className="portal-card-icon">
                  <Icon name={portal.icon} size={26} />
                </span>
                <span>{portal.number}</span>
              </div>
              <h2>{portal.title}</h2>
              <p>{portal.description}</p>
              <ul>
                {portal.features.map((feature) => (
                  <li key={feature}>
                    <Icon name="check" size={16} />
                    {feature}
                  </li>
                ))}
              </ul>
              <Link to={portal.to} className="portal-entry">
                {portal.cta}
                <span aria-hidden="true">↗</span>
              </Link>
            </article>
          ))}
        </div>
        <p className="portal-demo-note">
          <Icon name="shield" size={17} />
          {t(
            "Demo environment · Portal selection changes the interface; staff authentication is not enabled in this prototype.",
            "डेमो वातावरण · पोर्टल चयन से इंटरफेस बदलता है; इस प्रोटोटाइप में स्टाफ लॉगिन चालू नहीं है।",
          )}
        </p>
      </main>
      <PortalFooter label={t("Public service, connected", "जुड़ी हुई जनसेवा")} />
    </div>
  );
}
