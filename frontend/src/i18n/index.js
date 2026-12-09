import React, { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import en from "./en";
import fr from "./fr";
import ar from "./ar";
import es from "./es";

// The languages of the interface. The key of a text is its English version:
// a translation that is missing shows the English text, never a key.
// t("{n} files", { n: 3 }) fills the variables; a translation may give plural
// forms ({ one, two, few, many, other }), chosen by Intl.PluralRules on `n`.

export const LANGUAGES = [
  { code: "en", name: "English", dir: "ltr" },
  { code: "fr", name: "Français", dir: "ltr" },
  { code: "ar", name: "العربية", dir: "rtl" },
  { code: "es", name: "Español", dir: "ltr" },
];
export const STORAGE_KEY = "ostudy-lang";
const DICTIONARIES = { en, fr, ar, es };   // en: only the plural forms of English
const CODES = LANGUAGES.map(l => l.code);

export function detectLanguage() {
  try {
    const stored = window.localStorage.getItem(STORAGE_KEY);
    if (CODES.includes(stored)) return stored;
  } catch { /* storage refused: fall through */ }
  const wanted = (navigator.languages || [navigator.language || ""]).map(l => String(l).slice(0, 2).toLowerCase());
  return wanted.find(code => CODES.includes(code)) || "en";
}

export const directionOf = (code) => LANGUAGES.find(l => l.code === code)?.dir || "ltr";

let current = "en";
export const currentLanguage = () => current;

export function applyLanguage(code) {
  current = CODES.includes(code) ? code : "en";
  const root = document.documentElement;
  root.lang = current;
  root.dir = directionOf(current);
  return current;
}

function fill(text, vars) {
  if (!vars) return text;
  return text.replace(/\{(\w+)\}/g, (match, name) => (name in vars ? String(vars[name]) : match));
}

export function translate(lang, key, vars) {
  let value = DICTIONARIES[lang]?.[key];
  if (value && typeof value === "object") {
    const n = Number(vars?.n ?? vars?.count ?? 0);
    value = value[new Intl.PluralRules(lang).select(n)] ?? value.other;
  }
  return fill(typeof value === "string" ? value : key, vars);
}

// For code outside components (helpers, formatters): the language in use
export const t = (key, vars) => translate(current, key, vars);

export const formatNumber = (n) => (n === null || n === undefined ? "?" : Number(n).toLocaleString(current));
export const formatTime = (date) => new Date(date).toLocaleTimeString(current, { hour: "2-digit", minute: "2-digit" });
export const formatDate = (date, options = { day: "numeric", month: "short" }) =>
  new Date(date).toLocaleDateString(current, options);

const I18nContext = createContext({ lang: "en", setLang: () => {}, t });

export function I18nProvider({ children, initial }) {
  const [lang, setLangState] = useState(() => applyLanguage(initial || detectLanguage()));
  const setLang = useCallback((code) => {
    const next = applyLanguage(code);
    try { window.localStorage.setItem(STORAGE_KEY, next); } catch { /* not kept: still applied */ }
    setLangState(next);
  }, []);
  useEffect(() => { applyLanguage(lang); }, [lang]);
  const value = useMemo(() => ({ lang, setLang, dir: directionOf(lang), t: (key, vars) => translate(lang, key, vars) }),
                        [lang, setLang]);
  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}

export const useI18n = () => useContext(I18nContext);
export const useT = () => useContext(I18nContext).t;

// A translated text holding elements: rich(t("Run {command} here"), { command: <code>…</code> })
export function rich(text, nodes) {
  return text.split(/\{(\w+)\}/g).map((part, i) =>
    (i % 2 ? <React.Fragment key={i}>{part in nodes ? nodes[part] : `{${part}}`}</React.Fragment> : part));
}
