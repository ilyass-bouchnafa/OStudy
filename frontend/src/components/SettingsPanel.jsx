import React, { useCallback, useEffect, useState } from "react";
import { ChevronRight, CircleAlert, Cpu, Laptop, Loader2, Settings2, X } from "lucide-react";
import { api } from "../api";
import SourcesSection from "./SourcesSection";
import { PARTS } from "./SettingsPage";
import { added, backupsOf, mainModel } from "./SettingsParts";

// Quick settings, beside the chat: who answers, the sources (and what is being
// imported), and what is set in each part of the full page, one click away.

const modelName = (ref) => (ref ? ref.split(":").slice(1).join(":") : "");

function summaryOf(part, settings, local) {
  const providers = settings.providers.filter(added);
  const backups = backupsOf(settings);
  switch (part) {
    case "providers":
      return providers.length ? providers.map(p => p.label).join(", ") : { warn: "None yet: add one" };
    case "models":
      return `Answers: ${modelName(mainModel(settings))}`;
    case "backup":
      return backups.length ? backups.map(p => p.label).join(" → ") : { warn: "No backup yet" };
    case "local":
      if (!local) return "";
      if (local.enabled) return `On · ${local.model}`;
      return local.ollama.running ? `Off · Ollama ${local.ollama.version || ""} ready`.trim() : "Off";
    case "sources":
      return "Folders read for your courses";
    case "usage":
      return "Calls and limits, last 7 days";
    case "advanced":
      return "Measured values, read-only";
    default:
      return "";
  }
}

function WhoAnswers({ settings, local, llm }) {
  const byName = Object.fromEntries(settings.providers.map(p => [p.name, p]));
  const first = mainModel(settings).split(":")[0];
  const backups = backupsOf(settings);
  const localOn = Boolean(local?.enabled);

  return (
    <div className="st-card st-now">
      {localOn ? (
        <div className="st-now-line"><Laptop size={15} /><b>{local.model}</b><span>on this computer</span></div>
      ) : (
        <div className="st-now-line"><Cpu size={15} /><b>{modelName(mainModel(settings))}</b><span>{byName[first]?.label || first}</span></div>
      )}
      {llm?.exhausted && !localOn && (
        <p className="st-result st-result--warn">
          <CircleAlert size={12} /> Today's limit is reached{llm.backup ? `: ${llm.backup} answers meanwhile.` : ", and no backup can answer."}
        </p>
      )}
      {!localOn && (
        <div className="st-chain" aria-label="Backup chain">
          {backups.length ? (
            <>Then {backups.map(p => (
              <span key={p.name} className="st-chain-step">{p.label}</span>
            ))}</>
          ) : "No backup if it runs out."}
        </div>
      )}
    </div>
  );
}

export default function SettingsPanel({ onClose, onSourcesChanged, onOpenPart, llm = null, focus = null }) {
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
          <h2 id="st-title">Settings</h2>
          <button className="st-icon" onClick={onClose} title="Close"><X size={16} /></button>
        </div>

        <div className="st-body">
          {error && <p className="st-result st-result--error"><CircleAlert size={12} /> {error}</p>}
          {!settings && !error && <p className="st-note"><Loader2 size={13} className="st-spin" /> Loading…</p>}
          {settings && (
            <>
              <section>
                <h3>Who answers</h3>
                <WhoAnswers settings={settings} local={local} llm={llm} />
              </section>

              <section>
                <h3>Configuration</h3>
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
                          <ChevronRight size={15} />
                        </button>
                      </li>
                    );
                  })}
                </ul>
              </section>

              <section ref={sourcesRef}>
                <h3>Sources</h3>
                <SourcesSection onChanged={onSourcesChanged} />
              </section>
            </>
          )}
        </div>

        <div className="st-footer">
          <button className="st-btn st-btn--primary" onClick={() => onOpenPart("providers")}>
            <Settings2 size={14} /> All settings
          </button>
        </div>
      </div>
    </div>
  );
}
