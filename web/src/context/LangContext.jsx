import { createContext, useContext, useState } from "react";

const LangContext = createContext({
  lang: "hi",
  setLang: () => {},
  toggleLang: () => {},
  t: (en, hi) => hi,
});

export function LangProvider({ children }) {
  const [lang, setLang] = useState("hi");

  const toggleLang = () => setLang((prev) => (prev === "hi" ? "en" : "hi"));
  const t = (en, hi) => (lang === "hi" ? hi : en);

  return (
    <LangContext.Provider value={{ lang, setLang, toggleLang, t }}>
      {children}
    </LangContext.Provider>
  );
}

export function useLang() {
  return useContext(LangContext);
}
