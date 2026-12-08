import { createContext, useContext, useState, useEffect } from "react";

const LangContext = createContext({
  lang: "hi",
  setLang: () => {},
  toggleLang: () => {},
  t: (en, hi) => hi,
});

export function LangProvider({ children }) {
  const [lang, setLang] = useState(() => {
    try {
      return localStorage.getItem("js-language") === "hi" ? "hi" : "en";
    } catch {
      return "en";
    }
  });
  useEffect(() => {
    document.documentElement.lang = lang;
    try {
      localStorage.setItem("js-language", lang);
    } catch {}
  }, [lang]);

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
