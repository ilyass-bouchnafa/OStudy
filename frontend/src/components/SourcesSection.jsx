import React, { useCallback, useEffect, useState } from "react";
import {
  ArrowUp, Check, ChevronDown, ChevronRight, CircleAlert, Clock, Cloud, FileWarning, Folder, HardDrive, Loader2, Plus, X,
} from "lucide-react";
import { canAddComputerFolders, useAccount } from "../account";
import { api } from "../api";
import { AddDriveFolder, GoogleAccounts } from "./DriveSources";
import { rich, t, useT } from "../i18n";

// Where the documents come from: the main Google Drive folder (set in the
// server's .env), Drive folders added here (a link pasted), and folders of
// this computer (chosen in the system's folder window, read where they are;
// the app's own folder browser when no window can open, e.g. in Docker). Adding a
// source starts a sync; removing one takes its passages out of the index.

export const SOURCE_ICON = { drive: Cloud, local: HardDrive };

// While a sync runs: GET /sources every second, else every few seconds while the settings are open
const POLL_SYNCING_MS = 1000;
const POLL_IDLE_MS = 4000;

const FILE_STATE = {
  reading: { icon: Loader2, get label() { return t("Reading"); }, spin: true },
  waiting: { icon: Clock, get label() { return t("Waiting"); } },
  indexed: { icon: Check, get label() { return t("Indexed"); } },
  unchanged: { icon: Check, get label() { return t("Unchanged"); } },
  empty: { icon: FileWarning, get label() { return t("No text found"); } },
  error: { icon: X, get label() { return t("Failed"); } },
};

function progressLine(p) {
  if (p.state === "queued") return t("Read as soon as the current sync ends");
  if (p.state === "listing") return t("Looking for documents…");
  if (p.state === "error") return p.error;
  if (p.state === "waiting") return p.total ? t("{n} to read · waiting for the other sources", { n: p.total }) : t("Up to date");
  if (p.state === "done") {
    if (!p.total) return t("Up to date");
    return p.errors ? t("Done · {done} read, {errors} failed", p) : t("Done · {done} read", p);
  }
  return p.errors ? t("Indexing · {done} / {total} · {errors} failed", p) : t("Indexing · {done} / {total}", p);
}

// The sync of one source: a bar, and on demand the files (being read, waiting, done)
export function SourceProgress({ progress }) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const p = progress;
  const pct = p.state === "done" || (p.state === "waiting" && !p.total) ? 100
    : p.total ? Math.round((100 * p.done) / p.total) : 0;
  const busy = p.state === "listing" || p.state === "reading";
  return (
    <div className={`src-progress src-progress--${p.state}`}>
      <div className="src-progress-head">
        {busy && <Loader2 size={12} className="st-spin" aria-hidden="true" />}
        {p.state === "done" && <Check size={12} aria-hidden="true" />}
        {p.state === "error" && <CircleAlert size={12} aria-hidden="true" />}
        {p.state === "queued" && <Clock size={12} aria-hidden="true" />}
        <span className="src-progress-text">{progressLine(p)}</span>
        {p.files.length > 0 && (
          <button className="src-more" onClick={() => setOpen(o => !o)} aria-expanded={open}>
            {open ? <ChevronDown size={12} /> : <ChevronRight size={12} className="flip-rtl" />} {t("Details")}
          </button>
        )}
      </div>
      {p.state !== "error" && p.state !== "queued" && (
        <span className="os-meter" role="progressbar" aria-label={t("Documents read")} aria-valuemin={0}
              aria-valuemax={p.total} aria-valuenow={p.done}>
          <span className="os-meter-fill" style={{ width: `${pct}%` }} />
        </span>
      )}
      {open && (
        <ul className="src-files" aria-label={t("Files of this sync")}>
          {p.files.map(f => {
            const st = FILE_STATE[f.state] || FILE_STATE.waiting;
            const Icon = st.icon;
            return (
              <li key={f.id} className={`src-file src-file--${f.state}`} title={f.error || `${st.label} · ${f.path}`}>
                <Icon size={12} className={st.spin ? "st-spin" : undefined} aria-label={st.label} />
                <span className="src-file-name">{f.name}</span>
                {f.ocr?.pages ? <span className="src-file-note">OCR · {t("page {n}", { n: f.ocr.page })} / {f.ocr.pages}</span> : null}
                {f.state === "error" && <span className="src-file-note">{f.error}</span>}
              </li>
            );
          })}
          {p.more_waiting > 0 && <li className="src-file src-file--waiting src-file-more">{t("+ {n} more waiting", { n: p.more_waiting })}</li>}
        </ul>
      )}
    </div>
  );
}

function SourceRow({ source, onRemoved }) {
  const t = useT();
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const Icon = SOURCE_ICON[source.kind] || Folder;

  const remove = async () => {
    setBusy(true);
    setError(null);
    try {
      const removed = await api.removeSource(source.id);
      onRemoved(removed.later
        ? t("{name} removed. Its passages leave the index when the current sync ends.", { name: source.name })
        : t("{name} removed from the index.", { name: source.name }));
    } catch (err) {
      setError(err.message);
      setBusy(false);
    }
  };

  return (
    <li className="src-row">
      <Icon size={15} className="src-icon" aria-hidden="true" />
      <div className="src-text">
        <span className="src-name">{source.name}</span>
        <span className="src-where" title={source.location}>
          {source.main ? t("Main folder, set in the server's .env")
            : source.kind === "drive" ? `${t("Google Drive folder")}${source.account_email ? ` · ${source.account_email}` : ""}`
              : source.location}
          {" · "}{t("{n} files", { n: source.files })}
        </span>
        {source.progress && <SourceProgress progress={source.progress} />}
        {confirm && !busy && (
          <span className="src-confirm">{t("Its passages leave the index. The folder itself is not touched.")}</span>
        )}
        {error && <span className="st-result st-result--error"><CircleAlert size={12} /> {error}</span>}
      </div>
      {!source.main && (confirm ? (
        <span className="src-actions">
          <button className="st-btn st-btn--danger" onClick={remove} disabled={busy}>
            {busy ? <Loader2 size={13} className="st-spin" /> : t("Remove")}
          </button>
          <button className="st-icon" onClick={() => setConfirm(false)} disabled={busy} title={t("Keep it")}><X size={14} /></button>
        </span>
      ) : (
        <button className="st-btn" onClick={() => setConfirm(true)} title={t("Remove {name}", { name: source.name })}>{t("Remove")}</button>
      ))}
    </li>
  );
}

function AddPcFolder({ onAdded }) {
  const t = useT();
  const [view, setView] = useState(null);         // { path, parent, folders, documents }
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  const open = useCallback(async (path) => {
    setError(null);
    try {
      setView(await api.browseFolders(path));
    } catch (err) {
      setError(err.message);
    }
  }, []);

  useEffect(() => { open(); }, [open]);

  const add = async () => {
    setBusy(true);
    setError(null);
    try {
      onAdded(await api.addLocalSource(view.path));
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="st-card">
      <div className="st-card-head"><span className="st-card-title"><HardDrive size={14} /> {t("A folder of this computer")}</span></div>
      <p className="st-note">{t("Its documents are read where they are, never copied. Changes are seen at each sync.")}</p>
      {view && (
        <>
          <div className="src-path">
            <button className="st-icon" onClick={() => open(view.parent)} disabled={!view.parent} title={t("Parent folder")}>
              <ArrowUp size={14} />
            </button>
            <code title={view.path}>{view.path}</code>
          </div>
          <ul className="src-folders" aria-label={t("Folders")}>
            {view.folders.length === 0 && <li className="src-empty">{t("No folder inside.")}</li>}
            {view.folders.map(f => (
              <li key={f.path}>
                <button onClick={() => open(f.path)}><Folder size={13} aria-hidden="true" /> {f.name}</button>
              </li>
            ))}
          </ul>
          <div className="st-row st-row--end">
            <span className="src-count">
              {t("{n} documents directly in this folder", { n: view.documents })}
            </span>
            <button className="st-btn st-btn--primary" onClick={add} disabled={busy}>
              {busy ? <Loader2 size={13} className="st-spin" /> : t("Add this folder")}
            </button>
          </div>
        </>
      )}
      {error && <p className="st-result st-result--error"><CircleAlert size={12} /> {error}</p>}
    </div>
  );
}

export default function SourcesSection({ onChanged }) {
  const t = useT();
  const [sources, setSources] = useState(null);
  const [accounts, setAccounts] = useState(null);   // { accounts, connecting, connected, error }
  const account = useAccount();
  const [adding, setAdding] = useState(null);       // "drive" | "local"
  const [done, setDone] = useState(null);          // what was just added or removed
  const [picking, setPicking] = useState(false);    // the system's folder window is open
  const [error, setError] = useState(null);

  const load = useCallback(async () => {
    try {
      const [list, google] = await Promise.all([api.getSources(), api.getAccounts().catch(() => null)]);
      setSources(list);
      setAccounts(google);
      setError(null);
    } catch (err) {
      setError(err.message);
    }
  }, []);

  useEffect(() => { load(); }, [load]);
  // Live while a sync runs (its progress) or Google's page waits, slower otherwise (a sync started elsewhere shows up)
  const syncing = Boolean(sources?.some(s => s.progress)) || Boolean(accounts?.connecting);
  useEffect(() => {
    const t = setInterval(load, syncing ? POLL_SYNCING_MS : POLL_IDLE_MS);
    return () => clearInterval(t);
  }, [load, syncing]);

  const changed = (message) => {
    setAdding(null);
    setDone(message);
    load();
    onChanged?.();
  };
  const added = (source) => changed(t("{name} added. Its documents are being indexed; they appear in Documents when ready.", { name: source.name }));

  // The system's "choose a folder" window, opened by the server on this computer
  const chooseLocal = async () => {
    setAdding(null);
    setDone(null);
    setError(null);
    setPicking(true);
    try {
      const picked = await api.pickFolder();
      if (!picked.available) setAdding("local");          // no window possible: the app's folder browser
      else if (picked.path) added(await api.addLocalSource(picked.path));
    } catch (err) {
      setError(err.message);
    } finally {
      setPicking(false);
    }
  };

  return (
    <>
      <p className="st-note">{t("The folders your documents are read from. Each sync reads them all.")}</p>
      {error && <p className="st-result st-result--error"><CircleAlert size={12} /> {error}</p>}
      {sources && (
        <ul className="src-list src-sources" aria-label={t("Sources")}>
          {sources.length === 0 && <li className="src-empty">{t("No source yet: add a folder below.")}</li>}
          {sources.map(s => <SourceRow key={s.id} source={s} onRemoved={changed} />)}
        </ul>
      )}
      {done && <p className="st-result st-result--ok" role="status"><Check size={12} /> {done}</p>}
      {picking && (
        <p className="st-note" role="status">
          <Loader2 size={13} className="st-spin" /> {t("Choose a folder in the window that opened (it may be behind the browser).")}
        </p>
      )}
      {adding === "drive" && accounts && <AddDriveFolder accounts={accounts.accounts} onAdded={added} />}
      {adding === "local" && <AddPcFolder onAdded={added} />}
      <div className="st-row">
        <button className={`st-btn${adding === "drive" ? " src-on" : ""}`} onClick={() => setAdding(a => (a === "drive" ? null : "drive"))}>
          <Plus size={13} /> {t("Drive folder")}
        </button>
        {canAddComputerFolders(account) && (
          <button className={`st-btn${adding === "local" ? " src-on" : ""}`} onClick={chooseLocal} disabled={picking}>
            {picking ? <Loader2 size={13} className="st-spin" /> : <Plus size={13} />} {t("Folder of this computer")}
          </button>
        )}
      </div>
      {accounts && <GoogleAccounts status={accounts} onChanged={(message) => { if (message) setDone(message); load(); }} />}
      <style>{`
        .src-list { list-style: none; margin-bottom: 8px; }
        .src-row {
          display: flex; align-items: flex-start; gap: 10px;
          border: 1px solid var(--border); border-radius: 10px; padding: 10px 12px; margin-bottom: 6px;
        }
        .src-icon { color: var(--teal-strong); margin-top: 2px; flex-shrink: 0; }
        .src-text { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; }
        .src-name { font-weight: 600; font-size: 13.5px; }
        .src-where { font-size: 12px; color: var(--text-2); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
        .src-confirm { font-size: 12px; color: var(--text-2); }
        .src-actions { display: flex; align-items: center; gap: 2px; }
        .src-empty { font-size: 12px; color: var(--text-3); padding: 6px 2px; }
        .st-card-title { display: inline-flex; align-items: center; gap: 6px; }
        .src-on { border-color: var(--accent); color: var(--accent-2); }
        .src-path { display: flex; align-items: center; gap: 6px; margin-bottom: 6px; min-width: 0; }
        .src-path code {
          flex: 1; min-width: 0; font-size: 12px; color: var(--text-2);
          overflow: hidden; text-overflow: ellipsis; white-space: nowrap; direction: rtl; text-align: left;
        }
        .src-folders {
          list-style: none; max-height: 200px; overflow-y: auto;
          border: 1px solid var(--border); border-radius: 8px; padding: 4px;
        }
        .src-folders button {
          display: flex; align-items: center; gap: 6px; width: 100%;
          border: none; background: none; color: var(--text); font: inherit; font-size: 13px;
          padding: 5px 8px; border-radius: 6px; cursor: pointer; text-align: start;
        }
        .src-folders button:hover { background: var(--surface-2); color: var(--accent-2); }
        .src-folders svg { color: var(--text-3); flex-shrink: 0; }
        .src-count { font-size: 12px; color: var(--text-2); margin-inline-end: auto; }
        .src-progress { display: grid; gap: 5px; margin-top: 6px; }
        .src-progress-head { display: flex; align-items: center; gap: 6px; font-size: 12px; color: var(--text-2); min-width: 0; }
        .src-progress-head > svg { flex-shrink: 0; color: var(--teal-strong); }
        .src-progress--done .src-progress-head > svg { color: var(--success); }
        .src-progress--error .src-progress-head { color: var(--danger); }
        .src-progress--error .src-progress-head > svg { color: var(--danger); }
        .src-progress-text { flex: 1; min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-variant-numeric: tabular-nums; }
        .src-more {
          display: inline-flex; align-items: center; gap: 2px; flex-shrink: 0;
          border: none; background: none; padding: 0; font: inherit; font-size: 12px; font-weight: 600;
          color: var(--teal-strong); cursor: pointer;
        }
        .src-files {
          list-style: none; max-height: 220px; overflow-y: auto; margin-top: 2px;
          border: 1px solid var(--border); border-radius: 8px; padding: 4px;
        }
        .src-file { display: flex; align-items: center; gap: 6px; font-size: 12px; padding: 3px 6px; border-radius: 6px; min-width: 0; }
        .src-file > svg { flex-shrink: 0; }
        .src-file-name { min-width: 0; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
        .src-file-note { margin-inline-start: auto; flex-shrink: 0; color: var(--text-3); font-size: 11px; max-width: 45%;
                         overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
        .src-file--reading { background: var(--surface-2); font-weight: 600; }
        .src-file--reading > svg { color: var(--teal-strong); }
        .src-file--waiting { color: var(--text-3); }
        .src-file--indexed, .src-file--unchanged, .src-file--empty, .src-file--error { animation: srcDone var(--dur-3) var(--ease-out); }
        .src-file--indexed > svg, .src-file--unchanged > svg { color: var(--success); }
        .src-file--empty > svg { color: var(--warning); }
        .src-file--error > svg, .src-file--error .src-file-note { color: var(--danger); }
        .src-file-more { font-style: italic; }
        @keyframes srcDone { from { opacity: 0; transform: translateY(-4px); } to { opacity: 1; transform: none; } }
      `}</style>
    </>
  );
}
