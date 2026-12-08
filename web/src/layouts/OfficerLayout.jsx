import { useLang } from "../context/LangContext";
import StaffShell from "./StaffShell";
export default function OfficerLayout() {
  const { t } = useLang();
  return (
    <StaffShell
      role="officer"
      title={t("Officer portal", "अधिकारी पोर्टल")}
      subtitle={t("CASE OPERATIONS", "शिकायत संचालन")}
      navigation={[
        { url: "/officer", icon: "inbox", label: t("Work queue", "कार्य सूची") },
        {
          url: "/officer/review",
          icon: "shield",
          label: t("Review inbox", "समीक्षा सूची"),
        },
        {
          url: "/officer/escalations",
          icon: "layers",
          label: t("Escalated work", "एस्केलेट किए कार्य"),
        },
      ]}
      helpTitle={t("Coordinate. Resolve. Verify.", "समन्वय। समाधान। सत्यापन।")}
      helpText={t(
        "Manage departmental work, request assistance and keep every action on the complaint record.",
        "विभागीय कार्य संभालें, सहयोग लें और हर कार्रवाई शिकायत रिकॉर्ड में दर्ज करें।",
      )}
    />
  );
}
