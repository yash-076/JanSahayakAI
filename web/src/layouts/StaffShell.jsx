import { useEffect, useState } from "react";
import { Link, NavLink, Outlet, useLocation } from "react-router-dom";
import { useAuth } from "../context/AuthContext";
import { useLang } from "../context/LangContext";
import { Icon } from "../components/UI";
import { Brand, LanguageSwitch, PortalFooter, SkipLink } from "./PortalChrome";

export default function StaffShell({
  role,
  title,
  subtitle,
  navigation,
  helpTitle,
  helpText,
}) {
  const { t } = useLang();
  const { logout } = useAuth();
  const [menu, setMenu] = useState(false);
  const location = useLocation();
  useEffect(() => {
    setMenu(false);
  }, [location.pathname]);
  useEffect(() => {
    if (!menu) return;
    const key = (event) => {
      if (event.key === "Escape") setMenu(false);
    };
    document.addEventListener("keydown", key);
    return () => document.removeEventListener("keydown", key);
  }, [menu]);
  const current =
    navigation.find((item) => item.url === location.pathname)?.label || title;
  return (
    <div className={`app-shell staff-portal ${role}-portal`} data-portal={role}>
      <SkipLink />
      <aside id="portal-sidebar" className={`sidebar ${menu ? "is-open" : ""}`}>
        <Brand to={navigation[0].url} subtitle={title} />
        <div className="portal-role-label">
          <span className="portal-role-dot" />
          {title}
        </div>
        <div className="sidebar-label">{subtitle}</div>
        <nav
          aria-label={t(
            `${role === "admin" ? "Admin" : "Officer"} navigation`,
            role === "admin" ? "प्रशासन नेविगेशन" : "अधिकारी नेविगेशन",
          )}
        >
          {navigation.map((item) => (
            <NavLink
              key={item.url}
              to={item.url}
              end
              className={({ isActive }) =>
                `sidebar-link ${isActive ? "active" : ""}`
              }
            >
              <Icon name={item.icon} />
              <span>{item.label}</span>
            </NavLink>
          ))}
        </nav>
        <div className="sidebar-bottom">
          <button className="btn btn-outline" onClick={() => logout().catch(() => {})}>{t("Sign out", "बाहर निकलें")}</button>
          <div className="sidebar-help">
            <Icon name={role === "admin" ? "chart" : "people"} />
            <strong>{helpTitle}</strong>
            <p>{helpText}</p>
          </div>
          <Link to="/" className="portal-exit">
            <Icon name="grid" size={18} />
            {t("Change portal", "पोर्टल बदलें")}
          </Link>
          <small className="portal-environment">
            {t("Demonstration workspace", "प्रदर्शन कार्यक्षेत्र")}
          </small>
        </div>
      </aside>
      {menu && (
        <button
          className="mobile-scrim"
          aria-label={t("Close navigation", "नेविगेशन बंद करें")}
          onClick={() => setMenu(false)}
        />
      )}
      <div className="main-shell">
        <header className="workspace-header">
          <div className="breadcrumb">
            <button
              className="icon-btn mobile-menu"
              aria-label={t("Open navigation", "नेविगेशन खोलें")}
              aria-expanded={menu}
              aria-controls="portal-sidebar"
              onClick={() => setMenu(!menu)}
            >
              <Icon name="menu" />
            </button>
            <span>{title}</span>
            <span className="breadcrumb-divider">/</span>
            <strong>{current}</strong>
          </div>
          <div className="header-actions">
            <span className="staff-role-badge">
              <Icon name={role === "admin" ? "chart" : "inbox"} size={15} />
              {title}
            </span>
            <LanguageSwitch />
          </div>
        </header>
        <main id="main-content" className="workspace-content">
          <Outlet />
        </main>
        <PortalFooter label={title} />
      </div>
    </div>
  );
}
