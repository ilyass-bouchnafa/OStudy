import React, { useEffect, useState } from "react";
import {
  ArrowDown, ArrowUp, Check, ChevronDown, ChevronRight, CircleAlert, KeyRound, Laptop, Loader2, Pencil, Plus, Search, X,
} from "lucide-react";
import { api } from "../api";
import { EmptyState } from "./States";
import { formatNumber, t, useT } from "../i18n";
import { ProviderCard, ProviderCatalog, added } from "./SettingsParts";

// One screen for the models: the providers (a key each), the models taken from
// each provider's own list, and the order they are tried in. A model offered by
// several providers is one entry; its providers are tried in their own order
// before the next model. Every change is saved at once.

export const STATE_TEXT = () => ({
  no_key: t("No key"),
  retired: t("Retired by the provider"),
  off: t("Ollama is not running"),
  not_allowed: t("Not allowed on this computer"),
});

// The name OStudy gives the Ollama model it prepares (src/llm/local_mode.py, derived_name)
const preparedName = (model) => `ostudy-${model.toLowerCase().replace(/[^a-z0-9._-]+/g, "-").replace(/^-+|-+$/g, "")}`;

// This computer as a provider: the user allows it once, then picks installed models
export function LocalProvider({ inChain, onAdded }) {
  const t = useT();
  const [local, setLocal] = useState(null);
  const [busy, setBusy] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => { api.getLocalMode().then(setLocal).catch(err => setError(err.message)); }, []);

  const run = async (key, fn) => {
    setBusy(key);
    setError(null);
    try { await fn(); } catch (err) { setError(err.message); } finally { setBusy(null); }
  };
  const allow = (value) => run("allow", async () => setLocal(await api.allowLocalModels(value)));
  const add = (model) => run(model, async () => onAdded(await api.addLocalModel(model)));

  const running = local?.ollama?.running;
  return (
    <div className="st-card ms-local">
      <div className="st-card-head">
        <span className="st-card-title"><Laptop size={14} /> {t("This computer")}</span>
        {local && (
          <span className={`st-badge ${running ? "st-badge--ok" : ""}`}>
            {running ? t("Ollama {version} is running", { version: local.ollama.version || "" }).replace(/\s+/g, " ") : t("Ollama is not running")}
          </span>
        )}
      </div>
      <p className="st-offer">
        {t("Models installed with Ollama answer on this computer: free and private, but slower. An 8B model needs about 8 GB of free memory.")}
        {local && !running && <> <a href="https://ollama.com/download" target="_blank" rel="noreferrer">{t("Get Ollama")}</a></>}
      </p>
      {!local && !error && <p className="st-note"><Loader2 size={13} className="st-spin" /> {t("Loading…")}</p>}
      {local && (
        <label className="ms-allow">
          <input type="checkbox" checked={local.allowed} disabled={busy === "allow"} onChange={(e) => allow(e.target.checked)} />
          <span>{t("Let OStudy answer with the models of this computer")}</span>
        </label>
      )}
      {local?.allowed && running && (
        local.ollama.models.length ? (
          <ul className="ms-pick-list ms-local-models">
            {local.ollama.models.map(m => {
              const there = inChain.has(`ollama:${preparedName(m.model)}`);
              const action = there ? <><Check size={13} /> {t("Added")}</> : <><Plus size={13} /> {t("Add")}</>;
              return (
                <li key={m.model} className="ms-pick-row">
                  <span className="ms-pick-name">
                    <span className="ms-pick-id">{m.model}</span>
                    <span className="ms-pick-meta">{t("{size} GB", { size: m.size_gb })}</span>
                  </span>
                  <button className="st-btn" onClick={() => add(m.model)} disabled={there || Boolean(busy)}>
                    {busy === m.model ? <Loader2 size={13} className="st-spin" /> : action}
                  </button>
                </li>
              );
            })}
          </ul>
        ) : <p className="st-note">{t("No model downloaded yet: download one in Local mode.")}</p>
      )}
      {error && <p className="st-result st-result--error"><CircleAlert size={12} /> {error}</p>}
    </div>
  );
}

const MAX_SHOWN = 60;
const toRequest = (groups) => groups.map(g => ({ name: g.name, refs: g.refs.map(r => r.ref) }));
const swap = (list, i, j) => {
  const next = [...list];
  [next[i], next[j]] = [next[j], next[i]];
  return next;
};
const contextText = (n) => (n >= 1000 ? t("{n}k tokens", { n: formatNumber(Math.round(n / 1000)) }) : t("{n} tokens", { n }));

// The models a provider offers now, read from it: search, add, or type a name it does not list
export function ModelPicker({ provider, inChain, onAdded, onClose }) {
  const t = useT();
  const [listing, setListing] = useState(null);       // { models, error }
  const [loadError, setLoadError] = useState(null);
  const [query, setQuery] = useState("");
  const [busy, setBusy] = useState(null);
  const [typed, setTyped] = useState("");
  const [name, setName] = useState("");
  const [error, setError] = useState(null);

  useEffect(() => {
    api.getProviderModels(provider.name).then(setListing).catch(err => setLoadError(err.message));
  }, [provider.name]);

  const add = async (model, label) => {
    setBusy(model);
    setError(null);
    try {
      onAdded(await api.addChainModel(provider.name, model, label));
      if (model === typed.trim()) { setTyped(""); setName(""); }
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(null);
    }
  };

  const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const matching = (listing?.models || []).filter(m => words.every(w => m.id.toLowerCase().includes(w)));
  const shown = matching.slice(0, MAX_SHOWN);

  return (
    <div className="ms-picker" role="region" aria-label={t("Models of {provider}", { provider: provider.label })}>
      <div className="ms-picker-head">
        <span className="ms-picker-title">{t("Models of {provider}", { provider: provider.label })}</span>
        <button className="st-icon" onClick={onClose} title={t("Close")}><X size={14} /></button>
      </div>
      {!listing && !loadError && <p className="st-note"><Loader2 size={13} className="st-spin" /> {t("Reading the list of {provider}…", { provider: provider.label })}</p>}
      {loadError && <p className="st-result st-result--error"><CircleAlert size={12} /> {loadError}</p>}
      {listing?.error && <p className="st-result st-result--warn"><CircleAlert size={12} /> {listing.error}</p>}
      {listing && listing.models.length > 6 && (
        <label className="ms-search">
          <Search size={13} aria-hidden="true" />
          <input className="st-input" value={query} onChange={(e) => setQuery(e.target.value)}
                 placeholder={t("Search {n} models", { n: listing.models.length })} aria-label={t("Search the models")} />
        </label>
      )}
      {listing && (
        <ul className="ms-pick-list">
          {shown.map(m => {
            const there = inChain.has(`${provider.name}:${m.id}`);
            const action = there ? <><Check size={13} /> {t("Added")}</> : <><Plus size={13} /> {t("Add")}</>;
            return (
              <li key={m.id} className="ms-pick-row">
                <span className="ms-pick-name">
                  <span className="ms-pick-id">{m.id}</span>
                  <span className="ms-pick-meta">
                    {m.context_window ? contextText(m.context_window) : null}
                    {m.free && <span className="st-badge st-badge--ok">{t("Free")}</span>}
                  </span>
                </span>
                <button className="st-btn" onClick={() => add(m.id)} disabled={there || Boolean(busy)}>
                  {busy === m.id ? <Loader2 size={13} className="st-spin" /> : action}
                </button>
              </li>
            );
          })}
          {matching.length > MAX_SHOWN && (
            <li className="ms-pick-more">{t("{n} more: refine the search.", { n: matching.length - MAX_SHOWN })}</li>
          )}
          {listing.models.length > 0 && matching.length === 0 && <li className="ms-pick-more">{t("No model matches.")}</li>}
        </ul>
      )}
      <form className="ms-typed" onSubmit={(e) => { e.preventDefault(); if (typed.trim()) add(typed.trim(), name.trim()); }}>
        <span className="ms-typed-label">{t("Not in the list? Type its name, as the provider writes it:")}</span>
        <div className="st-row">
          <input className="st-input" value={typed} onChange={(e) => setTyped(e.target.value)}
                 placeholder={t("e.g. openai/gpt-oss-120b")} aria-label={t("Name of the model at {provider}", { provider: provider.label })} />
          <input className="st-input" value={name} onChange={(e) => setName(e.target.value)} maxLength={60}
                 placeholder={t("Your name for it (optional)")} aria-label={t("Your name for the model")} />
          <button className="st-btn st-btn--primary" type="submit" disabled={!typed.trim() || Boolean(busy)}>{t("Add")}</button>
        </div>
      </form>
      {error && <p className="st-result st-result--error"><CircleAlert size={12} /> {error}</p>}
    </div>
  );
}

// The models in the order they are tried; a model's providers in theirs
export function ChainOrder({ chain, providers, onSaved }) {
  const t = useT();
  const [groups, setGroups] = useState(chain.groups);
  const [open, setOpen] = useState(() => new Set());
  const [renaming, setRenaming] = useState(null);     // { index, value }
  const [error, setError] = useState(null);
  const labels = Object.fromEntries(providers.map(p => [p.name, p.label]));

  useEffect(() => { setGroups(chain.groups); }, [chain]);

  const save = async (next) => {
    const before = groups;
    setGroups(next);
    setError(null);
    try {
      onSaved(await api.saveChain(toRequest(next)));
    } catch (err) {
      setGroups(before);
      setError(err.message);
    }
  };
  const setRefs = (gi, refs) => save(refs.length
    ? groups.map((g, i) => (i === gi ? { ...g, refs } : g))
    : groups.filter((_, i) => i !== gi));
  const rename = () => {
    const { index, value } = renaming;
    setRenaming(null);
    if (value.trim() && value.trim() !== groups[index].name) {
      save(groups.map((g, i) => (i === index ? { ...g, name: value.trim() } : g)));
    }
  };
  const toggle = (i) => setOpen(o => {
    const next = new Set(o);
    if (next.has(i)) next.delete(i); else next.add(i);
    return next;
  });

  if (groups.length === 0) {
    return (
      <EmptyState icon={KeyRound} title={t("No model yet")} variant="dashed">
        {t("Add a provider, then pick its models: they show up here, in the order they answer.")}
      </EmptyState>
    );
  }
  return (
    <>
      {!chain.saved && (
        <p className="st-note">{t("Made from your earlier settings. Any change here saves it as your own order.")}</p>
      )}
      <ol className="ms-order" aria-label={t("Order of use")}>
        {groups.map((g, gi) => {
          const ready = g.refs.some(r => r.state === "ready");
          const expanded = open.has(gi);
          return (
            <li key={`${g.name}:${g.refs[0]?.ref}`} className={`ms-group${ready ? "" : " ms-group--off"}`}>
              <div className="ms-group-head">
                <span className="ms-rank" aria-hidden="true">{gi + 1}</span>
                <span className="ms-group-main">
                  {renaming?.index === gi ? (
                    <input className="st-input ms-rename" autoFocus value={renaming.value} maxLength={60}
                           aria-label={t("Name of the model")}
                           onChange={(e) => setRenaming({ index: gi, value: e.target.value })}
                           onBlur={rename}
                           onKeyDown={(e) => { if (e.key === "Enter") rename(); if (e.key === "Escape") setRenaming(null); }} />
                  ) : (
                    <button className="ms-group-name" onClick={() => toggle(gi)} aria-expanded={expanded}>
                      {expanded ? <ChevronDown size={13} /> : <ChevronRight size={13} className="flip-rtl" />} {g.name}
                    </button>
                  )}
                  <span className="ms-chips">
                    {g.refs.map(r => (
                      <span key={r.ref} className={`ms-chip ms-chip--${r.state}`}
                            title={r.state === "ready" ? r.model : `${r.model} · ${STATE_TEXT()[r.state]}`}>
                        {labels[r.provider] || r.provider}
                        {r.state !== "ready" && <span className="ms-chip-state"> · {STATE_TEXT()[r.state]}</span>}
                      </span>
                    ))}
                  </span>
                </span>
                <span className="ms-actions">
                  <button className="st-icon" onClick={() => setRenaming({ index: gi, value: g.name })} title={t("Rename")}><Pencil size={12} /></button>
                  <button className="st-icon" onClick={() => save(swap(groups, gi, gi - 1))} disabled={gi === 0} title={t("Move up")}><ArrowUp size={12} /></button>
                  <button className="st-icon" onClick={() => save(swap(groups, gi, gi + 1))} disabled={gi === groups.length - 1} title={t("Move down")}><ArrowDown size={12} /></button>
                  <button className="st-icon" onClick={() => setRefs(gi, [])} title={t("Remove {name}", { name: g.name })}><X size={13} /></button>
                </span>
              </div>
              {expanded && (
                <ol className="ms-refs" aria-label={t("Providers of {name}, in order", { name: g.name })}>
                  {g.refs.map((r, ri) => (
                    <li key={r.ref} className={`ms-ref ms-ref--${r.state}`}>
                      <span className="ms-ref-name"><b>{labels[r.provider] || r.provider}</b> · {r.model}</span>
                      {r.state !== "ready" && <span className="st-badge">{STATE_TEXT()[r.state]}</span>}
                      <span className="ms-actions">
                        <button className="st-icon" onClick={() => setRefs(gi, swap(g.refs, ri, ri - 1))} disabled={ri === 0} title={t("Move up")}><ArrowUp size={12} /></button>
                        <button className="st-icon" onClick={() => setRefs(gi, swap(g.refs, ri, ri + 1))} disabled={ri === g.refs.length - 1} title={t("Move down")}><ArrowDown size={12} /></button>
                        <button className="st-icon" onClick={() => setRefs(gi, g.refs.filter((_, k) => k !== ri))} title={t("Remove {name}", { name: `${labels[r.provider] || r.provider} · ${r.model}` })}><X size={13} /></button>
                      </span>
                    </li>
                  ))}
                </ol>
              )}
            </li>
          );
        })}
      </ol>
      {error && <p className="st-result st-result--error"><CircleAlert size={12} /> {error}</p>}
    </>
  );
}

// How long the answers think first (models that have such a level)
export function ThinkingLevel({ settings, onChanged }) {
  const t = useT();
  const rag = settings.roles.find(r => r.role === "rag");
  const [level, setLevel] = useState(rag?.reasoning || "");
  const [result, setResult] = useState(null);
  if (!rag) return null;

  const change = async (value) => {
    setLevel(value);
    setResult(null);
    try {
      await api.saveModels({}, { rag: value || null, tutor: value || null, direct: value || null });
      setResult({ ok: true });
      onChanged();
    } catch (err) {
      setResult({ ok: false, message: err.message });
    }
  };
  return (
    <div className="st-row ms-thinking">
      <label htmlFor="ms-thinking">{t("Thinking before answering")}</label>
      <select id="ms-thinking" className="st-input st-input--thinking" value={level} onChange={(e) => change(e.target.value)}
              title={t("How long the model thinks before answering: deeper, but slower")}>
        <option value="">{t("Thinking: default ({level})", { level: rag.reasoning_default })}</option>
        <option value="low">{t("Thinking: low")}</option>
        <option value="medium">{t("Thinking: medium")}</option>
        <option value="high">{t("Thinking: high")}</option>
      </select>
      {result?.ok && <span className="st-result st-result--ok ms-inline"><Check size={12} /> {t("Saved.")}</span>}
      {result && !result.ok && <span className="st-result st-result--error ms-inline"><CircleAlert size={12} /> {result.message}</span>}
    </div>
  );
}

export default function ModelsSection({ settings, onChanged, catalogOpen, setCatalogOpen }) {
  const t = useT();
  const [adding, setAdding] = useState([]);          // added from the catalogue, no key saved yet
  const [picking, setPicking] = useState(null);      // provider whose list is open
  const [chain, setChain] = useState(settings.chain);

  useEffect(() => { setChain(settings.chain); }, [settings.chain]);

  const shown = settings.providers.filter(p => added(p) || adding.includes(p.name));
  const others = settings.providers.filter(p => p.needs_key && !shown.includes(p));
  const ordered = [...adding.map(name => shown.find(p => p.name === name)).filter(Boolean).reverse(),
                   ...shown.filter(p => !adding.includes(p.name))];
  const inChain = new Set(chain.groups.flatMap(g => g.refs.map(r => r.ref)));
  const modelsOf = (name) => chain.groups.flatMap(g => g.refs.filter(r => r.provider === name).map(r => ({ ...r, group: g.name })));

  const chainChanged = (view) => { setChain(view); onChanged(); };
  const keySaved = (name) => {
    const wasNew = adding.includes(name);
    setAdding(a => a.filter(n => n !== name));
    if (wasNew) setPicking(name);        // a key just given: its models next
    onChanged();
  };

  return (
    <>
      <p className="sp-lead">
        {t("Add a provider with its key, then pick its models. They answer in the order below: when one cannot (limit reached, outage, model retired), the next one answers the same conversation and the answer says so.")}
      </p>

      <h3 className="ms-title">{t("Providers")}</h3>
      <div className="sp-add">
        <button className="st-btn st-btn--primary" onClick={() => setCatalogOpen(v => !v)} aria-expanded={catalogOpen}>
          <Plus size={14} /> {t("Add a provider")}
        </button>
      </div>
      {catalogOpen && <ProviderCatalog providers={others} onAdd={(name) => { setAdding(a => [...a, name]); setCatalogOpen(false); }} />}
      {ordered.length === 0 && !catalogOpen && (
        <EmptyState icon={KeyRound} title={t("No provider yet")} variant="dashed">
          {t("Add one to answer with a model in the cloud, or use Local mode to answer on this computer.")}
        </EmptyState>
      )}
      {ordered.map(p => (
        <ProviderCard key={p.name} provider={p} isNew={adding.includes(p.name)}
                      onDismiss={() => setAdding(a => a.filter(n => n !== p.name))}
                      onChanged={() => keySaved(p.name)}>
          {p.key_source && (
            <div className="ms-provider-models">
              <span className="ms-provider-models-label">{t("Models")}</span>
              {modelsOf(p.name).map(r => (
                <span key={r.ref} className={`ms-chip ms-chip--${r.state}`} title={r.model}>{r.group}</span>
              ))}
              <button className="sp-inline-link" onClick={() => setPicking(n => (n === p.name ? null : p.name))}
                      aria-expanded={picking === p.name}>
                {modelsOf(p.name).length ? t("Add models") : t("Pick its models")}
              </button>
            </div>
          )}
          {picking === p.name && (
            <ModelPicker provider={p} inChain={inChain} onAdded={chainChanged} onClose={() => setPicking(null)} />
          )}
        </ProviderCard>
      ))}

      <LocalProvider inChain={inChain} onAdded={chainChanged} />

      <h3 className="ms-title">{t("Order of use")}</h3>
      <p className="sp-lead">
        {t("The first model that can answer does. Open a model to order its providers; rename it as you like.")}
      </p>
      <ChainOrder chain={chain} providers={settings.providers} onSaved={chainChanged} />

      <h3 className="ms-title">{t("Thinking")}</h3>
      <ThinkingLevel key={settings.roles.map(r => r.reasoning).join("|")} settings={settings} onChanged={onChanged} />
    </>
  );
}
