import React, { useEffect, useRef, useState } from "react";
import { Check, CircleAlert, KeyRound, Loader2, Plus } from "lucide-react";
import { api } from "../api";
import { formatNumber, formatTime, t, useT } from "../i18n";

// The parts of the settings, shared by the quick panel and the full page.
// Keys are typed here and sent to the backend, which stores them encrypted;
// they are never read back or kept in the browser, only a masked hint is shown.

const SOURCE_TEXT = () => ({
  settings: t("Key saved"),
  env: t("Key from .env"),
  none: t("No key needed (local)"),
});

// Can answer now: a key (settings or .env), or none needed (Ollama)
export const usable = (provider) => Boolean(provider?.key_source);
// Added by the user: a provider that needs a key and has one
export const added = (provider) => provider.needs_key && ["settings", "env"].includes(provider.key_source);
// What a provider costs, in a word (the catalogue)
export const PRICE = () => ({ free: t("Free plan"), card: t("Payment method asked"), paid: t("Paid"), local: t("This computer") });
const PRICE_ORDER = { free: 0, local: 1, card: 2, paid: 3 };

// The order of use, flattened: [{ name, ref, provider, model, state }], the ones that can answer now
export const readyModels = (settings) => (settings.chain?.groups || [])
  .flatMap(g => g.refs.filter(r => r.state === "ready").map(r => ({ ...r, name: g.name })));
// The model that answers first, and the ones that take over after it, in order
export const firstModel = (settings) => readyModels(settings)[0] || null;
export const backupsOf = (settings) => readyModels(settings).slice(1);

function Result({ result }) {
  if (!result) return null;
  return (
    <p className={`st-result ${result.ok ? "st-result--ok" : "st-result--error"}`} role="status">
      {result.ok ? <Check size={12} /> : <CircleAlert size={12} />} {result.message}
    </p>
  );
}

export function ProviderCard({ provider, onChanged, isNew = false, onDismiss, children }) {
  const t = useT();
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
    setResult({ ok: true, message: t("Saved (encrypted). Used from the next question on.") });
    onChanged();
  });
  const remove = () => run("delete", async () => {
    await api.deleteKey(provider.name);
    setResult({ ok: true, message: provider.key_setting ? t("Removed. Falls back to {setting} if set.", { setting: provider.key_setting }) : t("Removed.") });
    onChanged();
  });

  const status = provider.key_source ? SOURCE_TEXT()[provider.key_source] : t("No key");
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
              {provider.key_source ? t("Manage keys") : t("Get a key")}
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
            aria-label={t("API key for {provider}", { provider: provider.label })}
            onChange={(e) => setKey(e.target.value)}
            placeholder={provider.key_source ? t("Paste a new key to replace it") : t("Paste your API key")}
          />
        )}
        <button className="st-btn" onClick={test} disabled={Boolean(busy) || (provider.needs_key && !key.trim() && !provider.key_source)}
                title={key.trim() ? t("Test the key typed here") : t("Test the key in use")}>
          {busy === "test" ? <Loader2 size={13} className="st-spin" /> : t("Test")}
        </button>
        {provider.needs_key && (
          <button className="st-btn st-btn--primary" onClick={save} disabled={Boolean(busy) || key.trim().length < 8}>
            {busy === "save" ? <Loader2 size={13} className="st-spin" /> : t("Save")}
          </button>
        )}
        {provider.key_source === "settings" && (
          <button className="st-btn st-btn--danger" onClick={remove} disabled={Boolean(busy)}>{t("Remove")}</button>
        )}
        {!provider.key_source && onDismiss && (
          <button className="st-btn" onClick={onDismiss} disabled={Boolean(busy)}>{t("Cancel")}</button>
        )}
      </div>
      <Result result={result} />
      {children}
    </div>
  );
}

// The providers not added yet: one click adds its card, ready for a key
export function ProviderCatalog({ providers, onAdd }) {
  const t = useT();
  if (providers.length === 0) {
    return <p className="st-note">{t("Every provider is added.")}</p>;
  }
  return (
    <div className="sp-catalog" role="list" aria-label={t("Providers you can add")}>
      {[...providers].sort((a, b) => (PRICE_ORDER[a.price] ?? 0) - (PRICE_ORDER[b.price] ?? 0)).map(p => (
        <button key={p.name} role="listitem" className="sp-catalog-item" onClick={() => onAdd(p.name)}>
          <span className="sp-catalog-name"><Plus size={14} /> {p.label}
            {p.price && <span className={`st-badge st-badge--price-${p.price}`}>{PRICE()[p.price]}</span>}
          </span>
          {p.offer && <span className="sp-catalog-offer">{p.offer}</span>}
        </button>
      ))}
    </div>
  );
}

const fmt = formatNumber;

export function UsageSection({ providers }) {
  const t = useT();
  const [usage, setUsage] = useState(null);
  const [error, setError] = useState(null);
  const labels = Object.fromEntries(providers.map(p => [p.name, p.label]));

  useEffect(() => {
    api.getUsage(7).then(setUsage).catch(err => setError(err.message));
  }, []);

  if (error) return <p className="st-result st-result--error"><CircleAlert size={12} /> {error}</p>;
  if (!usage) return <p className="st-note"><Loader2 size={13} className="st-spin" /> {t("Loading…")}</p>;
  return (
    <div className="st-card">
      {usage.rate_limits.map(r => (
        <div key={`${r.provider}:${r.model}`} className="st-quota">
          <div className="st-quota-title">{labels[r.provider] || r.provider} · {r.model}</div>
          {r.limit_requests !== null && (
            <div className="st-quota-line">
              <span>{t("Requests left today")}</span>
              <span><b>{fmt(r.remaining_requests)}</b> / {fmt(r.limit_requests)}</span>
            </div>
          )}
          {r.limit_tokens !== null && (
            <div className="st-quota-line">
              <span>{t("Tokens left this minute")}</span>
              <span><b>{fmt(r.remaining_tokens)}</b> / {fmt(r.limit_tokens)}</span>
            </div>
          )}
          <div className="st-note">{t("As announced by the provider at {time}.", { time: formatTime(r.observed_at) })}</div>
        </div>
      ))}
      {usage.days.length === 0 ? (
        <p className="st-note">{t("No calls recorded in the last 7 days.")}</p>
      ) : (
        <table className="st-table st-table--usage">
          <thead>
            <tr><th>{t("Day")}</th><th>{t("Model")}</th><th>{t("Requests")}</th><th>{t("Tokens")}</th></tr>
          </thead>
          <tbody>
            {usage.days.map(d => (
              <tr key={`${d.day}:${d.provider}:${d.model}`}
                  title={d.fallbacks ? t("{n} answers served here because another provider's quota was used up", { n: d.fallbacks }) : undefined}>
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
            <td><code>{a.value === null ? t("off") : String(a.value)}</code></td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}
