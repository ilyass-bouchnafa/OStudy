import React, { useCallback, useEffect, useState } from "react";
import { ChevronRight, CircleAlert, Cpu, Laptop, Loader2, Settings2, X } from "lucide-react";
import { api } from "../api";
import SourcesSection from "./SourcesSection";
import { PARTS } from "./SettingsPage";
import { added, backupsOf, firstModel } from "./SettingsParts";
import { t, useT } from "../i18n";

// Quick settings, beside the chat: who answers, the sources (and what is being
// imported), and what is set in each part of the full page, one click away.

const MAX_BACKUPS_SHOWN = 4;

function summaryOf(part, settings, local) {
  const providers = settings.providers.filter(added);
  const first = firstModel(settings);
  switch (part) {
    case "models":
      if (!providers.length) return { warn: t("No provider yet: add one") };
      if (!first) return { warn: t("No model can answer: pick one") };
      return t("{n} models · first: {model}", { n: settings.chain.groups.length, model: first.name });
    case "local":
      if (!local) return "";
      if (local.enabled) return t("On · {model}", { model: local.model });
      return local.ollama.running ? t("Off · Ollama {version} ready", { version: local.ollama.version || "" }).replace(/\s+/g, " ") : t("Off");
    case "sources":
      return t("Folders read for your courses");
    case "usage":
      return t("Calls and limits, last 7 days");
    case "advanced":
      return t("Measured values, read-only");
    default:
      return "";
  }
}

function WhoAnswers({ settings, local, llm }) {
  const t = useT();
  const byName = Object.fromEntries(settings.providers.map(p => [p.name, p]));
  const first = firstModel(settings);
  const backups = backupsOf(settings);
  const localOn = Boolean(local?.enabled);
  const shown = backups.slice(0, MAX_BACKUPS_SHOWN);

  return (
    <div className="st-card st-now">
      {localOn ? (
        <div className="st-now-line"><Laptop size={15} /><b>{local.model}</b><span>{t("on this computer")}</span></div>
      ) : (
        first ? (
          <div className="st-now-line"><Cpu size={15} /><b>{first.name}</b><span>{byName[first.provider]?.label || first.provider}</span></div>
        ) : (
          <p className="st-result st-result--warn"><CircleAlert size={12} /> {t("No model can answer: add a provider and pick a model.")}</p>
        )
      )}
      {llm?.exhausted && !localOn && (
        <p className="st-result st-result--warn">
          <CircleAlert size={12} /> {llm.backup ? t("Today's limit is reached: {backup} answers meanwhile.", { backup: llm.backup }) : t("Today's limit is reached, and no backup can answer.")}
        </p>
      )}
      {!localOn && (
        <div className="st-chain" aria-label={t("Backup chain")}>
          {backups.length ? (
            <>{t("Then")} {shown.map(m => (
              <span key={m.ref} className="st-chain-step" title={m.model}>{m.name} · {byName[m.provider]?.label || m.provider}</span>
            ))}{backups.length > shown.length && <span className="st-chain-step">+{backups.length - shown.length}</span>}</>
          ) : t("No backup if it runs out.")}
        </div>
      )}
    </div>
  );
}

export default function SettingsPanel({ onClose, onSourcesChanged, onOpenPart, llm = null, focus = null }) {
  const t = useT();
  const [settings, setSettings] = useState(null);
  const [local, setLocal] = useState(null);
  const [error, setError] = useState(null);
  const sourcesRef = React.useRef(null);

  const load = useCallback(async () => {
    try {
      setSettings(await api.getSettings());
      setError(null);
    } catch (err) {
      setError(err.message);
    }
    // Ollama may be missing: the rest of the panel does not depend on it
    api.getLocalMode().then(setLocal).catch(() => setLocal(null));
  }, []);

  useEffect(() => { load(); }, [load]);
  // Opened from the "+" of Documents: straight to the sources
  useEffect(() => {
    if (focus === "sources" && settings) sourcesRef.current?.scrollIntoView({ block: "start" });
  }, [focus, settings]);
  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div className="st-backdrop" onClick={onClose}>
      <div className="st-panel" role="dialog" aria-modal="true" aria-labelledby="st-title" onClick={(e) => e.stopPropagation()}>
        <div className="st-header">
          <h2 id="st-title">{t("Settings")}</h2>
          <button className="st-icon" onClick={onClose} title={t("Close")}><X size={16} /></button>
        </div>

        <div className="st-body">
          {error && <p className="st-result st-result--error"><CircleAlert size={12} /> {error}</p>}
          {!settings && !error && <p className="st-note"><Loader2 size={13} className="st-spin" /> {t("Loading…")}</p>}
          {settings && (
            <>
              <section>
                <h3>{t("Who answers")}</h3>
                <WhoAnswers settings={settings} local={local} llm={llm} />
              </section>

              <section>
                <h3>{t("Configuration")}</h3>
                <ul className="st-links">
                  {PARTS.filter(p => p.id !== "sources").map(({ id, label, icon: Icon }) => {
                    const summary = summaryOf(id, settings, local);
                    const warn = typeof summary === "object";
                    return (
                      <li key={id}>
                        <button className="st-link" onClick={() => onOpenPart(id)}>
                          <Icon size={15} />
                          <span className="st-link-text">
                            <span className="st-link-title">{label}</span>
                            <span className={`st-link-value${warn ? " st-link-value--warn" : ""}`}>{warn ? summary.warn : summary}</span>
                          </span>
                          <ChevronRight size={15} className="flip-rtl" />
                        </button>
                      </li>
                    );
                  })}
                </ul>
              </section>

              <section ref={sourcesRef}>
                <h3>{t("Sources")}</h3>
                <SourcesSection onChanged={onSourcesChanged} />
              </section>
            </>
          )}
        </div>

        <div className="st-footer">
          <button className="st-btn st-btn--primary" onClick={() => onOpenPart("models")}>
            <Settings2 size={14} /> {t("All settings")}
          </button>
        </div>
      </div>
    </div>
  );
}
