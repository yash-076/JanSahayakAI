import { Navigate, NavLink, Route, Routes } from "react-router-dom";
import { LangProvider, useLang } from "./context/LangContext";
import Citizen from "./pages/Citizen";
import Officer from "./pages/Officer";
import Admin from "./pages/Admin";

function Shell() {
  const { lang, toggleLang, t } = useLang();

  return (
    <>
      <header className="topbar">
        <div className="brand">
          <span className="brand-title">JanSahayak AI · जनसहायक</span>
          <span className="brand-sub">
            {t("Uttar Pradesh Civic Grievance Portal", "उत्तर प्रदेश नागरिक शिकायत पोर्टल")}
          </span>
        </div>

        <div className="topbar-controls">
          <nav className="nav-pills" aria-label="Role switcher">
            <NavLink to="/citizen" className={({ isActive }) => `nav-pill ${isActive ? "active" : ""}`}>
              {t("Citizen", "नागरिक")}
            </NavLink>
            <NavLink to="/officer" className={({ isActive }) => `nav-pill ${isActive ? "active" : ""}`}>
              {t("Officer", "अधिकारी")}
            </NavLink>
            <NavLink to="/admin" className={({ isActive }) => `nav-pill ${isActive ? "active" : ""}`}>
              {t("Admin", "प्रशासन")}
            </NavLink>
          </nav>

          <button type="button" className="lang-btn" onClick={toggleLang}>
            {lang === "hi" ? "English" : "हिन्दी"}
          </button>
        </div>
      </header>

      <main className="container">
        <Routes>
          <Route path="/" element={<Navigate to="/citizen" replace />} />
          <Route path="/citizen" element={<Citizen />} />
          <Route path="/officer" element={<Officer />} />
          <Route path="/admin" element={<Admin />} />
        </Routes>
      </main>
    </>
  );
}

export default function App() {
  return (
    <LangProvider>
      <Shell />
    </LangProvider>
  );
}
