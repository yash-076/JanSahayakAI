import { useLang } from "../context/LangContext";
import StaffShell from "./StaffShell";
export default function AdminLayout() {
  const { t } = useLang();
  return (
    <StaffShell
      role="admin"
      title={t("Admin portal", "प्रशासन पोर्टल")}
      subtitle={t("OVERSIGHT & INTELLIGENCE", "निरीक्षण और विश्लेषण")}
      navigation={[
        {
          url: "/admin",
          icon: "chart",
          label: t("Operations overview", "प्रशासनिक सारांश"),
        },
        {
          url: "/admin/clusters",
          icon: "layers",
          label: t("Related complaints", "संबंधित शिकायतें"),
        },
        {
          url: "/admin/patterns",
          icon: "refresh",
          label: t("Root-cause analysis", "मूल कारण विश्लेषण"),
        },
        {
          url: "/admin/audit",
          icon: "file",
          label: t("Audit trail", "ऑडिट रिकॉर्ड"),
        },
        {
          url: "/admin/quality",
          icon: "shield",
          label: t("Quality & trust", "गुणवत्ता और भरोसा"),
        },
        {
          url: "/admin/channels",
          icon: "inbox",
          label: t("Intake channels", "शिकायत के माध्यम"),
        },
      ]}
      helpTitle={t("See the whole service.", "सभी सेवाओं का निरीक्षण।")}
      helpText={t(
        "Monitor backlogs, investigate recurring issues and review the evidence behind AI decisions.",
        "लंबित कार्य देखें, बार-बार की समस्याओं की जांच करें और एआई निर्णयों के साक्ष्य परखें।",
      )}
    />
  );
}
