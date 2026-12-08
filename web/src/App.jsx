import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { LangProvider } from "./context/LangContext";
import Citizen from "./features/intake/CitizenPage";
import Officer from "./features/cases/OfficerPage";
import Admin from "./features/intelligence/IntelligencePage";
import TrackSection from "./features/tracking/TrackingPage";
import Quality from "./features/quality/QualityPage";
import ChannelsPage from "./features/channels/ChannelsPage";
import PortalHome from "./layouts/PortalHome";
import CitizenLayout from "./layouts/CitizenLayout";
import OfficerLayout from "./layouts/OfficerLayout";
import AdminLayout from "./layouts/AdminLayout";

function LegacyRedirect({ to }) {
  const { search, hash } = useLocation();
  return <Navigate to={`${to}${search}${hash}`} replace />;
}
export default function App() {
  return (
    <LangProvider>
      <Routes>
        <Route path="/" element={<PortalHome />} />
        <Route path="/citizen" element={<CitizenLayout />}>
          <Route index element={<Citizen />} />
          <Route path="track" element={<TrackSection />} />
        </Route>
        <Route path="/officer" element={<OfficerLayout />}>
          <Route index element={<Officer key="work" />} />
          <Route
            path="review"
            element={<Officer key="review" initialTab="reviews" />}
          />
          <Route
            path="escalations"
            element={<Officer key="escalations" initialAuthority="escalated" />}
          />
        </Route>
        <Route path="/admin" element={<AdminLayout />}>
          <Route index element={<Admin key="overview" />} />
          <Route
            path="clusters"
            element={<Admin key="clusters" initialTab="clusters" />}
          />
          <Route
            path="patterns"
            element={<Admin key="patterns" initialTab="rootcause" />}
          />
          <Route
            path="audit"
            element={<Admin key="audit" initialTab="audit" />}
          />
          <Route path="quality" element={<Quality />} />
          <Route path="channels" element={<ChannelsPage />} />
        </Route>
        <Route path="/track" element={<LegacyRedirect to="/citizen/track" />} />
        <Route
          path="/quality"
          element={<LegacyRedirect to="/admin/quality" />}
        />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </LangProvider>
  );
}
