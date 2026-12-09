import React, { useCallback, useEffect, useState } from "react";
import { ArrowDown, ArrowUp, Check, CircleAlert, KeyRound, Loader2, Lock, X } from "lucide-react";
import { api } from "../api";
import SourcesSection from "./SourcesSection";
import LocalModeSection from "./LocalModeSection";

// Settings: API key per provider, model per role, fallback order, and the
// measured settings shown read-only. Keys are typed here and sent to the
// backend, which stores them encrypted; they are never read back or kept in
// the browser (no localStorage), only a masked hint is shown.

const SOURCE_TEXT = {
  settings: "Key saved",
  env: "Key from .env",
  none: "No key needed (local)",
};

function ProviderCard({ provider, onChanged }) {
  const [key, setKey] = useState("");
  const [busy, setBusy] = useState(null);          // "test" | "save" | "delete"
  const [result, setResult] = useState(null);      // { ok, message }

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
    <div className="st-card">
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
            className="st-input"
            type="password"
            autoComplete="off"
            spellCheck={false}
            value={key}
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
      </div>
      {result && (
        <p className={`st-result ${result.ok ? "st-result--ok" : "st-result--error"}`} role="status">
          {result.ok ? <Check size={12} /> : <CircleAlert size={12} />} {result.message}
        </p>
      )}
    </div>
  );
}

function RoleModels({ settings, onChanged }) {
  const initial = Object.fromEntries(settings.roles.map(r => [r.role, r.source === "settings" ? r.model : ""]));
  const [choice, setChoice] = useState(initial);
  const [thinking, setThinking] = useState(Object.fromEntries(settings.roles.map(r => [r.role, r.reasoning || ""])));
  const [custom, setCustom] = useState({});
  const [saving, setSaving] = useState(false);
  const [result, setResult] = useState(null);

  const known = new Set(settings.providers.flatMap(p => p.models.map(m => m.id)));
  const reasons = Object.fromEntries(settings.providers.flatMap(p => p.models.map(m => [m.id, m.reasoning_effort])));
  const configured = new Set(settings.providers.filter(p => p.key_source).map(p => p.name));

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
                {settings.providers.map(p => (
                  <optgroup key={p.name} label={p.key_source ? p.label : `${p.label} (no key)`}>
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
      {result && (
        <p className={`st-result ${result.ok ? "st-result--ok" : "st-result--error"}`} role="status">
          {result.ok ? <Check size={12} /> : <CircleAlert size={12} />} {result.message}
        </p>
      )}
    </div>
  );
}

function FallbackOrder({ settings, onChanged }) {
  const [order, setOrder] = useState(settings.fallback_order);
  const [models, setModels] = useState(settings.fallback_models || {});
  const [result, setResult] = useState(null);
  const byName = Object.fromEntries(settings.providers.map(p => [p.name, p]));

  const move = (i, delta) => setOrder(o => {
    const next = [...o];
    [next[i], next[i + delta]] = [next[i + delta], next[i]];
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
      <p className="st-note">
        When a provider cannot answer (daily quota used up, per-minute limit, outage, conversation too long for its
        model), the next one with a key answers the same conversation, with the same model when it offers it, else
        the model chosen here (by default its first one). Such answers say which provider wrote them, and why.
      </p>
      <ol className="st-order">
        {order.map((name, i) => {
          const provider = byName[name];
          const usable = provider && (provider.key_source || !provider.needs_key);
          return (
            <li key={name} className={usable ? "" : "st-order--off"}>
              <span className="st-order-name">{i + 1}. {provider?.label || name}{usable ? "" : " (no key)"}</span>
              {provider && provider.models.length > 0 && (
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
                <button className="st-icon" onClick={() => move(i, 1)} disabled={i === order.length - 1} title="Move down"><ArrowDown size={12} /></button>
              </span>
            </li>
          );
        })}
      </ol>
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

function UsageSection({ providers }) {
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

export default function SettingsPanel({ onClose, onSourcesChanged, onModelChanged, focus = null }) {
  const [settings, setSettings] = useState(null);
  const sourcesRef = React.useRef(null);
  const [error, setError] = useState(null);

  const load = useCallback(async () => {
    try {
      setSettings(await api.getSettings());
      setError(null);
    } catch (err) {
      setError(err.message);
    }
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
              <section ref={sourcesRef}>
                <h3>Sources</h3>
                <SourcesSection onChanged={onSourcesChanged} />
              </section>

              <section>
                <h3>Local mode</h3>
                <LocalModeSection onChanged={() => { load(); onModelChanged?.(); }} />
              </section>

              <section>
                <h3>Providers</h3>
                <p className="st-note">Keys are stored encrypted on this computer and are never shown again.</p>
                {settings.providers.map(p => <ProviderCard key={p.name} provider={p} onChanged={load} />)}
              </section>

              <section>
                <h3>Models</h3>
                {settings.roles.some(r => r.model.startsWith("ollama:ostudy-")) && (
                  <p className="st-note">Local mode is on: the models below answer again when it is turned off.</p>
                )}
                <RoleModels key={settings.roles.map(r => r.model).join("|")} settings={settings} onChanged={load} />
              </section>

              <section>
                <h3>Fallback order</h3>
                <FallbackOrder key={settings.fallback_order.join("|")} settings={settings} onChanged={load} />
              </section>

              <section>
                <h3>Usage (last 7 days)</h3>
                <UsageSection providers={settings.providers} />
              </section>

              <section>
                <h3><Lock size={13} /> Advanced (read-only)</h3>
                <p className="st-note">
                  These values were measured on the evaluation set. Changing them is an experiment, not a preference.
                </p>
                <table className="st-table">
                  <tbody>
                    {settings.advanced.map(a => (
                      <tr key={a.name} title={a.note}>
                        <td>{a.name}</td>
                        <td><code>{a.value === null ? "off" : String(a.value)}</code></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </section>
            </>
          )}
        </div>
      </div>

      <style>{`
        .st-backdrop {
          position: fixed; inset: 0; z-index: 50;
          background: var(--overlay);
          display: flex; justify-content: flex-end;
        }
        .st-panel {
          width: min(520px, 100%); height: 100%;
          background: var(--surface); border-left: 1px solid var(--border-hi);
          display: flex; flex-direction: column;
          box-shadow: -12px 0 32px var(--shadow-tint);
        }
        .st-header {
          display: flex; align-items: center; justify-content: space-between; gap: 8px;
          padding: 16px 20px; border-bottom: 1px solid var(--border);
        }
        .st-header h2 { font-family: var(--font-display); font-size: 17px; font-weight: 600; }
        .st-body { overflow-y: auto; padding: 8px 20px 32px; }
        .st-body section { margin-top: 18px; }
        .st-body h3 {
          display: flex; align-items: center; gap: 6px;
          font-size: 11px; font-weight: 600; letter-spacing: 0.06em; text-transform: uppercase;
          color: var(--text-2); margin-bottom: 8px;
        }
        .st-note { font-size: 12px; color: var(--text-2); margin-bottom: 8px; display: flex; align-items: center; gap: 6px; }
        .st-card {
          border: 1px solid var(--border); border-radius: 10px;
          padding: 12px; margin-bottom: 8px; background: var(--surface);
        }
        .st-card-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; margin-bottom: 8px; flex-wrap: wrap; }
        .st-card-title { font-weight: 600; font-size: 14px; }
        .st-input--thinking { flex: 0 0 190px; }
        .st-order-name { flex: 1; min-width: 0; }
        .st-order--off .st-order-name { color: var(--text-3); }
        .st-order-model { flex: 0 0 210px; height: 30px; font-size: 12px; }
        .st-offer { font-size: 12px; color: var(--text-2); line-height: 1.45; margin: -2px 0 8px; }
        .st-offer a { color: var(--teal-strong); font-weight: 600; }
        .st-badge {
          display: inline-flex; align-items: center; gap: 4px;
          font-size: 11px; color: var(--text-2);
          background: var(--surface-2); border-radius: 999px; padding: 2px 8px;
        }
        .st-badge--ok { color: var(--green); background: var(--success-soft); }
        .st-row { display: flex; gap: 6px; align-items: center; }
        .st-row--end { justify-content: flex-end; margin-top: 8px; }
        .st-input {
          flex: 1; min-width: 0;
          border: 1px solid var(--border-hi); border-radius: 8px;
          padding: 7px 10px; font: inherit; font-size: 13px;
          background: var(--surface); color: var(--text);
        }
        .st-input:focus { outline: none; border-color: var(--accent); box-shadow: 0 0 0 3px var(--accent-glow); }
        .st-input--block { width: 100%; margin-top: 6px; }
        .st-btn {
          display: inline-flex; align-items: center; justify-content: center; gap: 5px; min-width: 56px;
          border: 1px solid var(--border-hi); border-radius: 8px; padding: 7px 12px;
          background: var(--surface); color: var(--text); font: inherit; font-size: 13px; cursor: pointer;
        }
        .st-btn:hover:not(:disabled) { border-color: var(--accent); color: var(--accent-2); }
        .st-btn:disabled { opacity: 0.45; cursor: default; }
        .st-btn--primary { background: var(--grad-ink); border-color: transparent; color: var(--on-ink); box-shadow: inset 0 1px 0 var(--sheen), var(--glow-ink); }
        .st-btn--primary:hover:not(:disabled) { color: var(--on-ink); transform: translateY(-1px); box-shadow: inset 0 1px 0 var(--sheen), var(--shadow-md); }
        .st-btn--danger:hover:not(:disabled) { border-color: var(--red); color: var(--red); }
        .st-icon {
          display: inline-flex; align-items: center; justify-content: center;
          width: 26px; height: 26px; border-radius: 6px; border: none; background: none;
          color: var(--text-2); cursor: pointer;
        }
        .st-icon:hover:not(:disabled) { background: var(--surface-2); color: var(--accent-2); }
        .st-icon:disabled { opacity: 0.3; cursor: default; }
        .st-result { display: flex; align-items: flex-start; gap: 6px; font-size: 12px; margin-top: 8px; line-height: 1.45; }
        .st-result svg { flex-shrink: 0; margin-top: 2px; }
        .st-result--ok { color: var(--green); }
        .st-result--error { color: var(--red); }
        .st-result--warn { color: var(--amber); }
        .st-role + .st-role { margin-top: 12px; }
        .st-role-label { display: block; font-size: 13px; margin-bottom: 4px; }
        .st-order { list-style: none; }
        .st-order li {
          display: flex; align-items: center; justify-content: space-between; gap: 8px;
          font-size: 13px; padding: 4px 6px; border-radius: 6px;
        }
        .st-order li:hover { background: var(--surface-2); }
        .st-order-actions { display: flex; gap: 2px; }
        .st-table { width: 100%; border-collapse: collapse; font-size: 13px; }
        .st-table td { padding: 6px 4px; border-bottom: 1px solid var(--border); }
        .st-table td:last-child { text-align: right; }
        .st-table code { font-size: 12px; color: var(--text-2); }
        .st-table th { text-align: left; font-size: 11px; font-weight: 600; color: var(--text-2); padding: 6px 4px;
                       border-bottom: 1px solid var(--border-hi); }
        .st-table--usage td:last-child, .st-table--usage th:last-child,
        .st-table--usage td:nth-child(3), .st-table--usage th:nth-child(3) { text-align: right; white-space: nowrap; }
        .st-table--usage td:nth-child(2) { word-break: break-word; }
        .st-table--usage td:first-child { text-align: left; white-space: nowrap; color: var(--text-2); }
        .st-quota { padding-bottom: 10px; margin-bottom: 10px; border-bottom: 1px solid var(--border); }
        .st-quota-title { font-size: 13px; font-weight: 600; margin-bottom: 4px; }
        .st-quota-line { display: flex; justify-content: space-between; font-size: 13px; }
        .st-spin { animation: stSpin 0.9s linear infinite; }
        @keyframes stSpin { to { transform: rotate(360deg); } }
        @media (max-width: 560px) {
          .st-header, .st-body { padding-left: 16px; padding-right: 16px; }
          .st-row { flex-wrap: wrap; }
        }
      `}</style>
    </div>
  );
}
