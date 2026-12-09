import React, { useCallback, useEffect, useState } from "react";
import { ArrowLeft, BarChart3, CircleAlert, Cpu, FolderOpen, KeyRound, Laptop, Loader2, Lock, Plus, Route } from "lucide-react";
import { api } from "../api";
import { EmptyState } from "./States";
import SourcesSection from "./SourcesSection";
import LocalModeSection from "./LocalModeSection";
import { AdvancedTable, FallbackOrder, ProviderCard, ProviderCatalog, RoleModels, UsageSection, added, mainModel } from "./SettingsParts";

// The full settings, one part at a time, at #settings/<part> (the browser's
// Back returns to the chat). The quick panel links to each part.

export const PARTS = [
  { id: "providers", label: "Providers", icon: KeyRound },
  { id: "models", label: "Models", icon: Cpu },
  { id: "backup", label: "Backup chain", icon: Route },
  { id: "local", label: "Local mode", icon: Laptop },
  { id: "sources", label: "Sources", icon: FolderOpen },
  { id: "usage", label: "Usage", icon: BarChart3 },
  { id: "advanced", label: "Advanced", icon: Lock },
];
export const partOf = (hash) => {
  const match = /^#settings(?:\/([a-z]+))?$/.exec(hash || "");
  if (!match) return null;
  return PARTS.some(p => p.id === match[1]) ? match[1] : PARTS[0].id;
};

// "Groq · openai/gpt-oss-20b": the model tried before the backups
const firstLabel = (settings) => {
  const [provider, ...rest] = mainModel(settings).split(":");
  const label = settings.providers.find(p => p.name === provider)?.label || provider;
  return `${label} · ${rest.join(":")}`;
};

function Providers({ settings, onChanged, catalogOpen, setCatalogOpen }) {
  const [adding, setAdding] = useState([]);       // added from the list, no key saved yet
  const shown = settings.providers.filter(p => added(p) || adding.includes(p.name));
  const others = settings.providers.filter(p => p.needs_key && !shown.includes(p));
  // Newest first: the card just added is where the eye is
  const ordered = [...adding.map(name => shown.find(p => p.name === name)).filter(Boolean).reverse(),
                   ...shown.filter(p => !adding.includes(p.name))];

  const add = (name) => {
    setAdding(a => [...a, name]);
    setCatalogOpen(false);
  };
  const dismiss = (name) => setAdding(a => a.filter(n => n !== name));

  return (
    <>
      <p className="sp-lead">
        Each provider gives free answers within its own limits. Add several: when one runs out, the next one answers
        the same conversation. Keys are stored encrypted on this computer and are never shown again.
      </p>
      <div className="sp-add">
        <button className="st-btn st-btn--primary" onClick={() => setCatalogOpen(v => !v)} aria-expanded={catalogOpen}>
          <Plus size={14} /> Add a provider
        </button>
      </div>
      {catalogOpen && <ProviderCatalog providers={others} onAdd={add} />}
      {ordered.length === 0 && !catalogOpen && (
        <EmptyState icon={KeyRound} title="No provider yet" variant="dashed">
          Add one to answer with a model in the cloud, or use Local mode to answer on this computer.
        </EmptyState>
      )}
      {ordered.map(p => (
        <ProviderCard key={p.name} provider={p} isNew={adding.includes(p.name)}
                      onDismiss={() => dismiss(p.name)}
                      onChanged={() => { dismiss(p.name); onChanged(); }} />
      ))}
    </>
  );
}

export default function SettingsPage({ part, onNavigate, onClose, onSourcesChanged, onModelChanged }) {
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
  const addProvider = () => { setCatalogOpen(true); onNavigate("providers"); };

  return (
    <div className="sp-page" role="dialog" aria-modal="true" aria-labelledby="sp-title">
      <div className="sp-top">
        <button className="sp-back" onClick={onClose}><ArrowLeft size={14} /> Back to the chat</button>
        <h1 id="sp-title">Settings</h1>
      </div>
      <div className="sp-layout">
        <nav className="sp-nav" aria-label="Settings">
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
            {!settings && !error && <p className="st-note"><Loader2 size={13} className="st-spin" /> Loading…</p>}
            {settings && current.id === "providers" && (
              <Providers settings={settings} onChanged={changed} catalogOpen={catalogOpen} setCatalogOpen={setCatalogOpen} />
            )}
            {settings && current.id === "models" && (
              <>
                <p className="sp-lead">
                  The model of each task, among the providers you added, and how long it thinks before answering.
                </p>
                {settings.roles.some(r => r.model.startsWith("ollama:ostudy-")) && (
                  <p className="st-note">Local mode is on: the models below answer again when it is turned off.</p>
                )}
                <RoleModels key={settings.roles.map(r => r.model).join("|")} settings={settings} onChanged={changed} />
              </>
            )}
            {settings && current.id === "backup" && (
              <>
                <p className="sp-lead">
                  When a provider cannot answer (daily quota used up, per-minute limit, outage, conversation too long for
                  its model), the next one answers the same conversation, with the same model when it offers it, else the
                  model chosen here. Such answers say which provider wrote them, and why.
                </p>
                <p className="sp-lead">
                  First: {firstLabel(settings)}, the model chosen in{" "}
                  <button className="sp-inline-link" onClick={() => onNavigate("models")}>Models</button>. Then, in this order:
                </p>
                <FallbackOrder key={settings.fallback_order.join("|")} settings={settings} onChanged={changed}
                               onAddProvider={addProvider} />
              </>
            )}
            {current.id === "local" && (
              <>
                <p className="sp-lead">Answers written on this computer by Ollama: nothing leaves it, no quota.</p>
                <LocalModeSection onChanged={changed} />
              </>
            )}
            {current.id === "sources" && (
              <>
                <p className="sp-lead">The folders OStudy reads your courses from.</p>
                <SourcesSection onChanged={onSourcesChanged} />
              </>
            )}
            {settings && current.id === "usage" && (
              <>
                <p className="sp-lead">Calls and tokens of the last 7 days, and the limits each provider announced.</p>
                <UsageSection providers={settings.providers} />
              </>
            )}
            {settings && current.id === "advanced" && (
              <>
                <p className="sp-lead">
                  These values were measured on the evaluation set. Changing them (in <code>.env</code>) is an experiment,
                  not a preference.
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
