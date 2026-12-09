import React, { useCallback, useEffect, useState } from "react";
import { ArrowUp, Check, CircleAlert, Cloud, Folder, HardDrive, Loader2, Plus, X } from "lucide-react";
import { api } from "../api";

// Where the documents come from: the main Google Drive folder (set in the
// server's .env), Drive folders added here (a link pasted), and folders of
// this computer (chosen in the system's folder window, read where they are;
// the app's own folder browser when no window can open, e.g. in Docker). Adding a
// source starts a sync; removing one takes its passages out of the index.

export const SOURCE_ICON = { drive: Cloud, local: HardDrive };

function SourceRow({ source, onRemoved }) {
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
        ? `${source.name} removed. Its passages leave the index when the current sync ends.`
        : `${source.name} removed from the index.`);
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
          {source.main ? "Main folder, set in the server's .env"
            : source.kind === "drive" ? "Google Drive folder" : source.location}
          {" · "}{source.files} {source.files === 1 ? "file" : "files"}
        </span>
        {confirm && !busy && (
          <span className="src-confirm">Its passages leave the index. The folder itself is not touched.</span>
        )}
        {error && <span className="st-result st-result--error"><CircleAlert size={12} /> {error}</span>}
      </div>
      {!source.main && (confirm ? (
        <span className="src-actions">
          <button className="st-btn st-btn--danger" onClick={remove} disabled={busy}>
            {busy ? <Loader2 size={13} className="st-spin" /> : "Remove"}
          </button>
          <button className="st-icon" onClick={() => setConfirm(false)} disabled={busy} title="Keep it"><X size={14} /></button>
        </span>
      ) : (
        <button className="st-btn" onClick={() => setConfirm(true)} title={`Remove ${source.name}`}>Remove</button>
      ))}
    </li>
  );
}

function AddDriveFolder({ onAdded }) {
  const [link, setLink] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  const add = async (e) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const source = await api.addDriveSource(link.trim());
      setLink("");
      onAdded(source);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <form className="st-card" onSubmit={add}>
      <div className="st-card-head"><span className="st-card-title"><Cloud size={14} /> A Google Drive folder</span></div>
      <p className="st-note">Open the folder in Drive and copy its address. It is read with the connected Google account.</p>
      <div className="st-row">
        <input className="st-input" value={link} onChange={(e) => setLink(e.target.value)} spellCheck={false}
               placeholder="https://drive.google.com/drive/folders/…" aria-label="Drive folder address" />
        <button className="st-btn st-btn--primary" type="submit" disabled={busy || !link.trim()}>
          {busy ? <Loader2 size={13} className="st-spin" /> : "Add"}
        </button>
      </div>
      {error && <p className="st-result st-result--error"><CircleAlert size={12} /> {error}</p>}
    </form>
  );
}

function AddPcFolder({ onAdded }) {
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
      <div className="st-card-head"><span className="st-card-title"><HardDrive size={14} /> A folder of this computer</span></div>
      <p className="st-note">Its documents are read where they are, never copied. Changes are seen at each sync.</p>
      {view && (
        <>
          <div className="src-path">
            <button className="st-icon" onClick={() => open(view.parent)} disabled={!view.parent} title="Parent folder">
              <ArrowUp size={14} />
            </button>
            <code title={view.path}>{view.path}</code>
          </div>
          <ul className="src-folders" aria-label="Folders">
            {view.folders.length === 0 && <li className="src-empty">No folder inside.</li>}
            {view.folders.map(f => (
              <li key={f.path}>
                <button onClick={() => open(f.path)}><Folder size={13} aria-hidden="true" /> {f.name}</button>
              </li>
            ))}
          </ul>
          <div className="st-row st-row--end">
            <span className="src-count">
              {view.documents} {view.documents === 1 ? "document" : "documents"} directly in this folder
            </span>
            <button className="st-btn st-btn--primary" onClick={add} disabled={busy}>
              {busy ? <Loader2 size={13} className="st-spin" /> : "Add this folder"}
            </button>
          </div>
        </>
      )}
      {error && <p className="st-result st-result--error"><CircleAlert size={12} /> {error}</p>}
    </div>
  );
}

export default function SourcesSection({ onChanged }) {
  const [sources, setSources] = useState(null);
  const [adding, setAdding] = useState(null);       // "drive" | "local"
  const [done, setDone] = useState(null);          // what was just added or removed
  const [picking, setPicking] = useState(false);    // the system's folder window is open
  const [error, setError] = useState(null);

  const load = useCallback(async () => {
    try {
      setSources(await api.getSources());
      setError(null);
    } catch (err) {
      setError(err.message);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  const changed = (message) => {
    setAdding(null);
    setDone(message);
    load();
    onChanged?.();
  };
  const added = (source) => changed(`${source.name} added. Its documents are being indexed; they appear in Documents when ready.`);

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
      <p className="st-note">The folders your documents are read from. Each sync reads them all.</p>
      {error && <p className="st-result st-result--error"><CircleAlert size={12} /> {error}</p>}
      {sources && (
        <ul className="src-list">
          {sources.length === 0 && <li className="src-empty">No source yet: add a folder below.</li>}
          {sources.map(s => <SourceRow key={s.id} source={s} onRemoved={changed} />)}
        </ul>
      )}
      {done && <p className="st-result st-result--ok" role="status"><Check size={12} /> {done}</p>}
      {picking && (
        <p className="st-note" role="status">
          <Loader2 size={13} className="st-spin" /> Choose a folder in the window that opened (it may be behind the browser).
        </p>
      )}
      {adding === "drive" && <AddDriveFolder onAdded={added} />}
      {adding === "local" && <AddPcFolder onAdded={added} />}
      <div className="st-row">
        <button className={`st-btn${adding === "drive" ? " src-on" : ""}`} onClick={() => setAdding(a => (a === "drive" ? null : "drive"))}>
          <Plus size={13} /> Drive folder
        </button>
        <button className={`st-btn${adding === "local" ? " src-on" : ""}`} onClick={chooseLocal} disabled={picking}>
          {picking ? <Loader2 size={13} className="st-spin" /> : <Plus size={13} />} Folder of this computer
        </button>
      </div>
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
        .st-btn > svg:first-child:not(:only-child) { margin-right: 4px; }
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
          padding: 5px 8px; border-radius: 6px; cursor: pointer; text-align: left;
        }
        .src-folders button:hover { background: var(--surface-2); color: var(--accent-2); }
        .src-folders svg { color: var(--text-3); flex-shrink: 0; }
        .src-count { font-size: 12px; color: var(--text-2); margin-right: auto; }
      `}</style>
    </>
  );
}
