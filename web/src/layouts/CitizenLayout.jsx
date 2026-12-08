import { Link, NavLink, Outlet } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { useLang } from "../context/LangContext";
import { Icon } from "../components/UI";
import { Brand, LanguageSwitch, PortalFooter, SkipLink } from "./PortalChrome";

export default function CitizenLayout() {
  const { t } = useLang();
  const { logout } = useAuth();
  return (
    <div className="citizen-portal" data-portal="citizen">
      <SkipLink />
      <div className="public-service-strip">
        <span>
          {t("UTTAR PRADESH · CITIZEN SERVICES", "उत्तर प्रदेश · नागरिक सेवाएं")}
        </span>
        <Link to="/">{t("Choose portal", "पोर्टल चुनें")} ↗</Link>
      </div>
      <header className="citizen-header">
        <Brand
          to="/citizen"
          subtitle={t("Citizen portal · जनसहायक", "नागरिक पोर्टल · JanSahayak")}
        />
        <nav aria-label={t("Citizen navigation", "नागरिक नेविगेशन")}>
          <NavLink to="/citizen" end>
            <Icon name="plus" size={18} />
            {t("Report an issue", "शिकायत दर्ज करें")}
          </NavLink>
          <NavLink to="/citizen/track">
            <Icon name="search" size={18} />
            {t("Track complaint", "शिकायत की स्थिति")}
          </NavLink>
        </nav>
        <button className="btn btn-outline" onClick={() => logout().catch(() => {})}>{t("Sign out", "बाहर निकलें")}</button>
        <LanguageSwitch />
      </header>
      <main id="main-content" className="workspace-content citizen-content">
        <Outlet />
      </main>
      <PortalFooter label={t("Citizen services", "नागरिक सेवाएं")} />
    </div>
  );
}
