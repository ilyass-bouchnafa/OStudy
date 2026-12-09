import React, { useCallback, useEffect, useState } from "react";
import { Check, CircleAlert, Download, HardDrive, Loader2 } from "lucide-react";
import { api } from "../api";
import { currentLanguage, rich, t, useT } from "../i18n";

// Local mode: every answer written by an Ollama model on this computer, nothing
// sent to another provider. One click: the server checks Ollama and the model,
// prepares it with a context big enough for a question and its passages.

const POLL_DOWNLOAD_MS = 1500;

function sizeOf(gb) {
  return gb ? t("{size} GB", { size: gb.toLocaleString(currentLanguage(), { maximumFractionDigits: 1 }) }) : "";
}

export default function LocalModeSection({ onChanged }) {
  const t = useT();
  const [view, setView] = useState(null);
  const [chosen, setChosen] = useState(null);
  const [busy, setBusy] = useState(null);         // "on" | "off" | "pull"
  const [error, setError] = useState(null);

  const load = useCallback(async () => {
    try {
      setView(await api.getLocalMode());
    } catch (err) {
      setError(err.message);
    }
  }, []);

  useEffect(() => { load(); }, [load]);
  const downloading = Boolean(view?.pull && !view.pull.done);
  useEffect(() => {
    if (!downloading) return undefined;
    const t = setInterval(load, POLL_DOWNLOAD_MS);
    return () => clearInterval(t);
  }, [downloading, load]);

  if (!view) return error ? <p className="st-result st-result--error"><CircleAlert size={12} /> {error}</p> : null;

  const installed = new Set(view.ollama.models.map(m => m.model));
  const choices = [
    ...view.ollama.models.filter(m => !m.model.startsWith("nomic-embed")),
    ...view.recommended.filter(r => !installed.has(r.model)),
  ];
  const note = Object.fromEntries(view.recommended.map(r => [r.model, r.note]));
  const model = chosen || view.model || choices.find(c => installed.has(c.model))?.model || choices[0]?.model;

  const run = async (what, fn) => {
    setBusy(what);
    setError(null);
    try {
      setView(await fn());
      onChanged?.();
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(null);
    }
  };
  const turnOn = () => run("on", () => api.setLocalMode(true, model));
  const turnOff = () => run("off", () => api.setLocalMode(false));
  const download = (name) => run("pull", () => api.pullLocalModel(name));

  const pull = view.pull;
  const pct = pull?.total ? Math.round((100 * pull.completed) / pull.total) : 0;

  return (
    <div className="lm">
      {view.enabled ? (
        <p className="lm-state lm-state--on" role="status">
          <Check size={13} /> {rich(t("On: every answer is written by {model} on this computer."), { model: <strong>{view.model}</strong> })}
        </p>
      ) : (
        <p className="st-note">
          {t("Questions, passages of your documents and answers stay on this computer: no quota, no key, slower answers.")}
        </p>
      )}

      {!view.ollama.running ? (
        <p className="lm-state lm-state--off">
          <CircleAlert size={13} />
          <span>
            {rich(t("Ollama is not running. Install it from {site}, open it, then {check}."), {
              site: <a href="https://ollama.com/download" target="_blank" rel="noreferrer">ollama.com</a>,
              check: <button className="lm-link" onClick={load}>{t("check again")}</button>,
            })}
          </span>
        </p>
      ) : (
        <>
          <p className="lm-version">{t("Ollama {version} is running.", { version: view.ollama.version })}</p>
          <ul className="lm-models" role="radiogroup" aria-label={t("Local model")}>
            {choices.map(c => {
              const has = installed.has(c.model);
              return (
                <li key={c.model} className={`lm-model${model === c.model ? " lm-model--on" : ""}`}>
                  <label>
                    <input type="radio" name="lm-model" checked={model === c.model} disabled={!has || view.enabled}
                           onChange={() => setChosen(c.model)} />
                    <span className="lm-model-text">
                      <span className="lm-model-name">{c.model} <small>{sizeOf(c.size_gb)}</small></span>
                      {note[c.model] && <small>{note[c.model]}</small>}
                    </span>
                  </label>
                  {!has && (
                    pull?.model === c.model && !pull.done ? (
                      <span className="lm-pull">
                        <span className="os-meter" role="progressbar" aria-label={t("Downloading {model}", { model: c.model })}
                              aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct}>
                          <span className="os-meter-fill" style={{ width: `${pct}%` }} />
                        </span>
                        <small>{pct}%</small>
                      </span>
                    ) : (
                      <button className="st-btn" onClick={() => download(c.model)} disabled={downloading || busy === "pull"}>
                        <Download size={13} /> {t("Download")}
                      </button>
                    )
                  )}
                </li>
              );
            })}
          </ul>
          {pull?.done && pull.error && (
            <p className="st-result st-result--error"><CircleAlert size={12} /> {pull.model}: {pull.error}</p>
          )}
          <div className="st-row st-row--end">
            {view.enabled ? (
              <button className="st-btn" onClick={turnOff} disabled={Boolean(busy)}>
                {busy === "off" ? <Loader2 size={13} className="st-spin" /> : t("Turn off")}
              </button>
            ) : (
              <button className="st-btn st-btn--primary" onClick={turnOn} disabled={Boolean(busy) || !installed.has(model)}>
                {busy === "on" ? <Loader2 size={13} className="st-spin" /> : <><HardDrive size={13} /> {t("Use {model} for every answer", { model: model || t("a model") })}</>}
              </button>
            )}
          </div>
        </>
      )}
      {error && <p className="st-result st-result--error"><CircleAlert size={12} /> {error}</p>}
      <p className="lm-hint">
        {t("Already on this computer in any mode: search, OCR and voice. Not changed by this mode: Google Drive folders are still read from Google, and imported files are still added to your Drive.")}
      </p>
      <style>{`
        .lm-state { display: flex; align-items: flex-start; gap: 6px; font-size: 13px; line-height: 1.45; margin-bottom: 8px; }
        .lm-state svg { flex-shrink: 0; margin-top: 3px; }
        .lm-state--on { color: var(--success); }
        .lm-state--off { color: var(--warning); }
        .lm-state a, .lm-link { color: var(--teal-strong); font-weight: 600; }
        .lm-link { border: none; background: none; padding: 0; font: inherit; cursor: pointer; }
        .lm-version { font-size: 12px; color: var(--text-2); margin-bottom: 6px; }
        .lm-models { list-style: none; display: grid; gap: 6px; }
        .lm-model {
          display: flex; align-items: center; gap: 8px; justify-content: space-between;
          border: 1px solid var(--border); border-radius: 10px; padding: 8px 10px;
        }
        .lm-model--on { border-color: var(--accent); }
        .lm-model label { display: flex; align-items: flex-start; gap: 8px; min-width: 0; flex: 1; cursor: pointer; }
        .lm-model input { margin-top: 3px; accent-color: var(--teal-strong); }
        .lm-model-text { display: flex; flex-direction: column; gap: 2px; min-width: 0; }
        .lm-model-name { font-size: 13px; font-weight: 600; }
        .lm-model-name small, .lm-model-text > small { font-weight: 400; font-size: 11.5px; color: var(--text-2); }
        .lm-pull { display: flex; align-items: center; gap: 6px; width: 120px; flex-shrink: 0; }
        .lm-pull .os-meter { flex: 1; }
        .lm-pull small { font-size: 11px; color: var(--text-2); font-variant-numeric: tabular-nums; }
        .lm-hint { font-size: 11.5px; color: var(--text-3); margin-top: 8px; line-height: 1.45; }
      `}</style>
    </div>
  );
}
