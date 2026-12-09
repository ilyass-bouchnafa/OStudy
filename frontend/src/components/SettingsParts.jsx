import React, { useEffect, useRef, useState } from "react";
import { ArrowDown, ArrowUp, Check, CircleAlert, KeyRound, Loader2, Plus } from "lucide-react";
import { api } from "../api";

// The parts of the settings, shared by the quick panel and the full page.
// Keys are typed here and sent to the backend, which stores them encrypted;
// they are never read back or kept in the browser, only a masked hint is shown.

const SOURCE_TEXT = {
  settings: "Key saved",
  env: "Key from .env",
  none: "No key needed (local)",
};

// Can answer now: a key (settings or .env), or none needed (Ollama)
export const usable = (provider) => Boolean(provider?.key_source);
// Added by the user: a provider that needs a key and has one
export const added = (provider) => provider.needs_key && ["settings", "env"].includes(provider.key_source);
// The providers that can answer, in the backup order
export const chainOf = (settings) => {
  const byName = Object.fromEntries(settings.providers.map(p => [p.name, p]));
  return settings.fallback_order.filter(name => usable(byName[name])).map(name => byName[name]);
};
// The model that answers questions on the documents: tried first, before the backups
export const mainModel = (settings) => (settings.roles.find(r => r.role === "rag") || settings.roles[0])?.model || "";
// The providers that take over when it cannot answer, in order
export const backupsOf = (settings) => chainOf(settings).filter(p => p.name !== mainModel(settings).split(":")[0]);

function Result({ result }) {
  if (!result) return null;
  return (
    <p className={`st-result ${result.ok ? "st-result--ok" : "st-result--error"}`} role="status">
      {result.ok ? <Check size={12} /> : <CircleAlert size={12} />} {result.message}
    </p>
  );
}

export function ProviderCard({ provider, onChanged, isNew = false, onDismiss }) {
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(null);          // "test" | "save" | "delete"
  const [result, setResult] = useState(null);      // { ok, message }
  const input = useRef(null);

  useEffect(() => { if (isNew) input.current?.focus(); }, [isNew]);

  const run = async (action, fn) => {
    setBusy(action);
    setResult(null);
    try {
      await fn();
    } catch (err) {
      setResult({ ok: false, message: err.message });
    } finally {
      setBusy(null);
    }
  };

  const test = () => run("test", async () => {
    const r = await api.testKey(provider.name, key.trim() || undefined);
    setResult({ ok: r.ok, message: r.ok ? `${r.message} (${r.model}, ${r.latency_ms} ms)` : r.message });
  });
  const save = () => run("save", async () => {
    await api.saveKey(provider.name, key.trim());
    setKey("");
    setResult({ ok: true, message: "Saved (encrypted). Used from the next question on." });
    onChanged();
  });
  const remove = () => run("delete", async () => {
    await api.deleteKey(provider.name);
    setResult({ ok: true, message: provider.key_setting ? `Removed. Falls back to ${provider.key_setting} if set.` : "Removed." });
    onChanged();
  });

  const status = provider.key_source ? SOURCE_TEXT[provider.key_source] : "No key";
  return (
    <div className={`st-card${isNew && !provider.key_source ? " st-card--new" : ""}`}>
      <div className="st-card-head">
        <span className="st-card-title">{provider.label}</span>
        <span className={`st-badge ${provider.key_source ? "st-badge--ok" : ""}`}>
          {provider.key_source ? <Check size={11} /> : <KeyRound size={11} />}
          {status}{provider.key_hint ? ` · ${provider.key_hint}` : ""}
        </span>
      </div>
      {provider.offer && (
        <p className="st-offer">
          {provider.offer}
          {provider.needs_key && provider.signup_url && (
            <> <a href={provider.signup_url} target="_blank" rel="noreferrer">
              {provider.key_source ? "Manage keys" : "Get a key"}
            </a></>
          )}
        </p>
      )}
      <div className="st-row">
        {provider.needs_key && (
          <input
            ref={input}
            className="st-input"
            type="password"
            autoComplete="off"
            spellCheck={false}
            value={key}
            aria-label={`API key for ${provider.label}`}
            onChange={(e) => setKey(e.target.value)}
            placeholder={provider.key_source ? "Paste a new key to replace it" : "Paste your API key"}
          />
        )}
        <button className="st-btn" onClick={test} disabled={Boolean(busy) || (provider.needs_key && !key.trim() && !provider.key_source)}
                title={key.trim() ? "Test the key typed here" : "Test the key in use"}>
          {busy === "test" ? <Loader2 size={13} className="st-spin" /> : "Test"}
        </button>
        {provider.needs_key && (
          <button className="st-btn st-btn--primary" onClick={save} disabled={Boolean(busy) || key.trim().length < 8}>
            {busy === "save" ? <Loader2 size={13} className="st-spin" /> : "Save"}
          </button>
        )}
        {provider.key_source === "settings" && (
          <button className="st-btn st-btn--danger" onClick={remove} disabled={Boolean(busy)}>Remove</button>
        )}
        {!provider.key_source && onDismiss && (
          <button className="st-btn" onClick={onDismiss} disabled={Boolean(busy)}>Cancel</button>
        )}
      </div>
      <Result result={result} />
    </div>
  );
}

// The providers not added yet: one click adds its card, ready for a key
export function ProviderCatalog({ providers, onAdd }) {
  if (providers.length === 0) {
    return <p className="st-note">Every provider is added.</p>;
  }
  return (
    <div className="sp-catalog" role="list" aria-label="Providers you can add">
      {providers.map(p => (
        <button key={p.name} role="listitem" className="sp-catalog-item" onClick={() => onAdd(p.name)}>
          <span className="sp-catalog-name"><Plus size={14} /> {p.label}</span>
          {p.offer && <span className="sp-catalog-offer">{p.offer}</span>}
        </button>
      ))}
    </div>
  );
}

export function RoleModels({ settings, onChanged }) {
  const initial = Object.fromEntries(settings.roles.map(r => [r.role, r.source === "settings" ? r.model : ""]));
  const [choice, setChoice] = useState(initial);
  const [thinking, setThinking] = useState(Object.fromEntries(settings.roles.map(r => [r.role, r.reasoning || ""])));
  const [custom, setCustom] = useState({});
  const [saving, setSaving] = useState(false);
  const [result, setResult] = useState(null);

  const known = new Set(settings.providers.flatMap(p => p.models.map(m => m.id)));
  const reasons = Object.fromEntries(settings.providers.flatMap(p => p.models.map(m => [m.id, m.reasoning_effort])));
  const configured = new Set(settings.providers.filter(usable).map(p => p.name));
  // Only the providers that can answer, plus the one of a model already chosen
  const offered = (role) => settings.providers.filter(p => usable(p) || choice[role]?.split(":")[0] === p.name);

  const valueOf = (role) => (choice[role] === "__other" ? (custom[role] || "").trim() : choice[role]);
  const save = async () => {
    setSaving(true);
    setResult(null);
    try {
      await api.saveModels(Object.fromEntries(settings.roles.map(r => [r.role, valueOf(r.role) || null])),
                           Object.fromEntries(settings.roles.map(r => [r.role, thinking[r.role] || null])));
      setResult({ ok: true, message: "Saved. Used from the next question on." });
      onChanged();
    } catch (err) {
      setResult({ ok: false, message: err.message });
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="st-card">
      {settings.roles.map((r) => {
        const selected = choice[r.role] && !known.has(choice[r.role]) && choice[r.role] !== "__other" ? "__other" : choice[r.role];
        const effective = valueOf(r.role);
        const provider = effective ? effective.split(":")[0] : null;
        const canThink = effective ? Boolean(reasons[effective]) : r.reasoning_supported;
        return (
          <div key={r.role} className="st-role">
            <label className="st-role-label" htmlFor={`role-${r.role}`}>{r.label}</label>
            <div className="st-row">
              <select
                id={`role-${r.role}`}
                className="st-input"
                value={selected}
                onChange={(e) => setChoice(c => ({ ...c, [r.role]: e.target.value }))}
              >
                <option value="">Default ({r.source === "default" ? r.model : "from .env"})</option>
                {offered(r.role).map(p => (
                  <optgroup key={p.name} label={usable(p) ? p.label : `${p.label} (no key)`}>
                    {p.models.map(m => (
                      <option key={m.id} value={m.id}>
                        {m.model}{m.reasoning_effort ? " · reasoning" : ""}{m.json_mode ? "" : " · no JSON mode"}
                      </option>
                    ))}
                  </optgroup>
                ))}
                <option value="__other">Other model…</option>
              </select>
              <select
                className="st-input st-input--thinking"
                aria-label={`Thinking level: ${r.label}`}
                value={canThink ? thinking[r.role] : ""}
                disabled={!canThink}
                title={canThink ? "How long the model thinks before answering: deeper, but slower" : "This model has no thinking level"}
                onChange={(e) => setThinking(t => ({ ...t, [r.role]: e.target.value }))}
              >
                <option value="">{canThink ? `Thinking: default (${r.reasoning_default})` : "No thinking level"}</option>
                <option value="low">Thinking: low</option>
                <option value="medium">Thinking: medium</option>
                <option value="high">Thinking: high</option>
              </select>
            </div>
            {selected === "__other" && (
              <input
                className="st-input st-input--block"
                value={custom[r.role] ?? (known.has(choice[r.role]) ? "" : choice[r.role])}
                onChange={(e) => setCustom(c => ({ ...c, [r.role]: e.target.value }))}
                placeholder="provider:model, e.g. ollama:mistral:7b"
              />
            )}
            {provider && !configured.has(provider) && settings.providers.some(p => p.name === provider) && (
              <p className="st-result st-result--warn"><CircleAlert size={12} /> This provider has no key yet.</p>
            )}
          </div>
        );
      })}
      <div className="st-row st-row--end">
        <button className="st-btn st-btn--primary" onClick={save} disabled={saving}>
          {saving ? <Loader2 size={13} className="st-spin" /> : "Save models"}
        </button>
      </div>
      <Result result={result} />
    </div>
  );
}

export function FallbackOrder({ settings, onChanged, onAddProvider }) {
  const [order, setOrder] = useState(settings.fallback_order);
  const [models, setModels] = useState(settings.fallback_models || {});
  const [result, setResult] = useState(null);
  const byName = Object.fromEntries(settings.providers.map(p => [p.name, p]));
  // Only the providers that can answer are ordered here; the others keep their place
  const shown = order.filter(name => usable(byName[name]));
  const skipped = order.length - shown.length;

  const move = (i, delta) => setOrder(o => {
    const a = o.indexOf(shown[i]);
    const b = o.indexOf(shown[i + delta]);
    const next = [...o];
    [next[a], next[b]] = [next[b], next[a]];
    return next;
  });
  const save = async () => {
    try {
      const saved = await api.saveFallback(order, Object.fromEntries(order.map(name => [name, models[name] || null])));
      setOrder(saved.order);
      setModels(saved.models);
      setResult({ ok: true, message: "Saved." });
      onChanged();
    } catch (err) {
      setResult({ ok: false, message: err.message });
    }
  };

  return (
    <div className="st-card">
      <ol className="st-order">
        {shown.map((name, i) => {
          const provider = byName[name];
          return (
            <li key={name}>
              <span className="st-order-name">{i + 1}. {provider.label}</span>
              {provider.models.length > 0 && (
                <select
                  className="st-input st-order-model"
                  aria-label={`Model of ${provider.label} as a backup`}
                  title={`Without the same model: ${models[name] || provider.models[0].model}`}
                  value={models[name] || ""}
                  onChange={(e) => setModels(m => ({ ...m, [name]: e.target.value }))}
                >
                  <option value="">Same model if offered</option>
                  {provider.models.map(m => <option key={m.id} value={m.model}>{m.model}</option>)}
                </select>
              )}
              <span className="st-order-actions">
                <button className="st-icon" onClick={() => move(i, -1)} disabled={i === 0} title="Move up"><ArrowUp size={12} /></button>
                <button className="st-icon" onClick={() => move(i, 1)} disabled={i === shown.length - 1} title="Move down"><ArrowDown size={12} /></button>
              </span>
            </li>
          );
        })}
      </ol>
      {skipped > 0 && (
        <p className="sp-skipped">
          {skipped} provider{skipped > 1 ? "s" : ""} without a key {skipped > 1 ? "are" : "is"} skipped.
          {onAddProvider && <> <button className="sp-inline-link" onClick={onAddProvider}>Add a provider</button></>}
        </p>
      )}
      <div className="st-row st-row--end">
        <button className="st-btn" onClick={save}>Save order</button>
      </div>
      {result && (
        <p className={`st-result ${result.ok ? "st-result--ok" : "st-result--error"}`}>{result.message}</p>
      )}
    </div>
  );
}

const fmt = (n) => (n === null || n === undefined ? "?" : n.toLocaleString());

export function UsageSection({ providers }) {
  const [usage, setUsage] = useState(null);
  const [error, setError] = useState(null);
  const labels = Object.fromEntries(providers.map(p => [p.name, p.label]));

  useEffect(() => {
    api.getUsage(7).then(setUsage).catch(err => setError(err.message));
  }, []);

  if (error) return <p className="st-result st-result--error"><CircleAlert size={12} /> {error}</p>;
  if (!usage) return <p className="st-note"><Loader2 size={13} className="st-spin" /> Loading…</p>;
  return (
    <div className="st-card">
      {usage.rate_limits.map(r => (
        <div key={`${r.provider}:${r.model}`} className="st-quota">
          <div className="st-quota-title">{labels[r.provider] || r.provider} · {r.model}</div>
          {r.limit_requests !== null && (
            <div className="st-quota-line">
              <span>Requests left today</span>
              <span><b>{fmt(r.remaining_requests)}</b> / {fmt(r.limit_requests)}</span>
            </div>
          )}
          {r.limit_tokens !== null && (
            <div className="st-quota-line">
              <span>Tokens left this minute</span>
              <span><b>{fmt(r.remaining_tokens)}</b> / {fmt(r.limit_tokens)}</span>
            </div>
          )}
          <div className="st-note">As announced by the provider at {new Date(r.observed_at).toLocaleTimeString()}.</div>
        </div>
      ))}
      {usage.days.length === 0 ? (
        <p className="st-note">No calls recorded in the last 7 days.</p>
      ) : (
        <table className="st-table st-table--usage">
          <thead>
            <tr><th>Day</th><th>Model</th><th>Requests</th><th>Tokens</th></tr>
          </thead>
          <tbody>
            {usage.days.map(d => (
              <tr key={`${d.day}:${d.provider}:${d.model}`}
                  title={d.fallbacks ? `${d.fallbacks} answer(s) served here because another provider's quota was used up` : undefined}>
                <td>{d.day.slice(5)}</td>
                <td>{labels[d.provider] || d.provider} · {d.model}{d.fallbacks ? " ↺" : ""}</td>
                <td>{fmt(d.requests)}</td>
                <td>{fmt(d.input_tokens + d.output_tokens)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}

export function AdvancedTable({ advanced }) {
  return (
    <table className="st-table">
      <tbody>
        {advanced.map(a => (
          <tr key={a.name} title={a.note}>
            <td>{a.name}</td>
            <td><code>{a.value === null ? "off" : String(a.value)}</code></td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
