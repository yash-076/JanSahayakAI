import { Link } from "react-router-dom";
import { Icon } from "../components/UI";
import { useLang } from "../context/LangContext";

export function Brand({ to = "/", subtitle }) {
  return (
    <Link className="brand-lockup" to={to} aria-label="JanSahayak AI home">
      <span className="brand-mark">
        <Icon name="layers" size={26} />
      </span>
      <span>
        <strong>
          JanSahayak<span className="brand-ai">AI</span>
        </strong>
        <small>{subtitle || "जनसहायक · Uttar Pradesh"}</small>
      </span>
    </Link>
  );
}
export function LanguageSwitch() {
  const { lang, toggleLang, t } = useLang();
  return (
    <button
      className="language-switch"
      onClick={toggleLang}
      aria-label={t("Switch to Hindi", "Switch to English")}
    >
      {lang === "hi" ? "English" : "हिन्दी"}
      <span>अ / A</span>
    </button>
  );
}
export function PortalFooter({ label }) {
  const { t } = useLang();
  return (
    <footer className="workspace-footer">
      <span>JanSahayak AI · {label}</span>
      <span>
        {t(
          "Universal Intake, Triage & Routing",
          "एकीकृत शिकायत, वर्गीकरण और रूटिंग",
        )}
      </span>
    </footer>
  );
}
export function SkipLink() {
  const { t } = useLang();
  return (
    <a href="#main-content" className="skip-link">
      {t("Skip to content", "मुख्य सामग्री पर जाएं")}
    </a>
  );
}
