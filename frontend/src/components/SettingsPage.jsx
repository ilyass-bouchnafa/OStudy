import React, { useCallback, useEffect, useState } from "react";
import { ArrowLeft, BarChart3, CircleAlert, Cpu, FolderOpen, Laptop, Loader2, Lock } from "lucide-react";
import { api } from "../api";
import { rich, t, useT } from "../i18n";
import SourcesSection from "./SourcesSection";
import LocalModeSection from "./LocalModeSection";
import ModelsSection from "./ModelsSection";
import { AdvancedTable, UsageSection } from "./SettingsParts";

// The full settings, one part at a time, at #settings/<part> (the browser's
// Back returns to the chat). The quick panel links to each part.

export const PARTS = [
  // Labels read when shown: in the language of the moment
  { id: "models", get label() { return t("Models"); }, icon: Cpu },
  { id: "local", get label() { return t("Local mode"); }, icon: Laptop },
  { id: "sources", get label() { return t("Sources"); }, icon: FolderOpen },
  { id: "usage", get label() { return t("Usage"); }, icon: BarChart3 },
  { id: "advanced", get label() { return t("Advanced"); }, icon: Lock },
];
export const partOf = (hash) => {
  const match = /^#settings(?:\/([a-z]+))?$/.exec(hash || "");
  if (!match) return null;
  return PARTS.some(p => p.id === match[1]) ? match[1] : PARTS[0].id;
};

export default function SettingsPage({ part, onNavigate, onClose, onSourcesChanged, onModelChanged }) {
  const t = useT();
  const [settings, setSettings] = useState(null);
  const [error, setError] = useState(null);
  const [catalogOpen, setCatalogOpen] = useState(false);

  const load = useCallback(async () => {
    try {
      setSettings(await api.getSettings());
      setError(null);
    } catch (err) {
      setError(err.message);
    }
  }, []);
  const changed = useCallback(() => { load(); onModelChanged?.(); }, [load, onModelChanged]);

  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const current = PARTS.find(p => p.id === part) || PARTS[0];

  return (
    <div className="sp-page" role="dialog" aria-modal="true" aria-labelledby="sp-title">
      <div className="sp-top">
        <button className="sp-back" onClick={onClose}><ArrowLeft size={14} className="flip-rtl" /> {t("Back to the chat")}</button>
        <h1 id="sp-title">{t("Settings")}</h1>
      </div>
      <div className="sp-layout">
        <nav className="sp-nav" aria-label={t("Settings")}>
          {PARTS.map(({ id, label, icon: Icon }) => (
            <button key={id} className={`sp-nav-item${id === current.id ? " sp-nav-item--on" : ""}`}
                    aria-current={id === current.id ? "page" : undefined} onClick={() => onNavigate(id)}>
              <Icon size={15} /> {label}
            </button>
          ))}
        </nav>
        <main className="sp-main">
          <div className="sp-content">
            <h2>{current.label}</h2>
            {error && <p className="st-result st-result--error"><CircleAlert size={12} /> {error}</p>}
            {!settings && !error && <p className="st-note"><Loader2 size={13} className="st-spin" /> {t("Loading…")}</p>}
            {settings && current.id === "models" && (
              <ModelsSection settings={settings} onChanged={changed} catalogOpen={catalogOpen} setCatalogOpen={setCatalogOpen} />
            )}
            {current.id === "local" && (
              <>
                <p className="sp-lead">{t("Answers written on this computer by Ollama: nothing leaves it, no quota.")}</p>
                <LocalModeSection onChanged={changed} />
              </>
            )}
            {current.id === "sources" && (
              <>
                <p className="sp-lead">{t("The folders OStudy reads your courses from.")}</p>
                <SourcesSection onChanged={onSourcesChanged} />
              </>
            )}
            {settings && current.id === "usage" && (
              <>
                <p className="sp-lead">{t("Calls and tokens of the last 7 days, and the limits each provider announced.")}</p>
                <UsageSection providers={settings.providers} />
              </>
            )}
            {settings && current.id === "advanced" && (
              <>
                <p className="sp-lead">
                  {rich(t("These values were measured on the evaluation set. Changing them (in {file}) is an experiment, not a preference."),
                        { file: <code>.env</code> })}
                </p>
                <AdvancedTable advanced={settings.advanced} />
              </>
            )}
          </div>
        </main>
      </div>
    </div>
  );
}
