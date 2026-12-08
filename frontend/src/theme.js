import { useCallback, useEffect, useState } from "react";

// Light or dark: the user's choice ("light", "dark"), else the system's ("system").
// The page gets data-theme on <html>; index.html sets it before the first paint.
const KEY = "ostudy-theme";
const CHOICES = ["system", "light", "dark"];

const systemDark = () => typeof window !== "undefined" && window.matchMedia?.("(prefers-color-scheme: dark)").matches;
const resolve = (choice) => (choice === "dark" || (choice === "system" && systemDark()) ? "dark" : "light");

function stored() {
  try {
    const value = localStorage.getItem(KEY);
    return CHOICES.includes(value) ? value : "system";
  } catch {
    return "system";
  }
}

export function useTheme() {
  const [choice, setChoice] = useState(stored);
  const [theme, setTheme] = useState(() => resolve(stored()));

  useEffect(() => {
    const apply = () => {
      const next = resolve(choice);
      setTheme(next);
      document.documentElement.setAttribute("data-theme", next);
    };
    apply();
    if (choice !== "system" || !window.matchMedia) return undefined;
    const media = window.matchMedia("(prefers-color-scheme: dark)");
    media.addEventListener?.("change", apply);
    return () => media.removeEventListener?.("change", apply);
  }, [choice]);

  const choose = useCallback((next) => {
    setChoice(next);
    try {
      if (next === "system") localStorage.removeItem(KEY); else localStorage.setItem(KEY, next);
    } catch {
      /* private browsing: the choice lasts for this visit */
    }
  }, []);

  return { choice, theme, choose };
}
