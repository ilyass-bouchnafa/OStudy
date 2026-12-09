import React, { useEffect, useMemo, useState } from "react";
import { ChevronDown, ChevronRight, FileText, Folder, Library, Loader2, Search, SlidersHorizontal, X } from "lucide-react";
import { buildTree, countFiles, coveredBy, keyOf, search, toggle } from "../scopeTree";
import { useT } from "../i18n";

// What the conversation searches: all documents, or only the chosen ones.
// The choice is saved with the conversation (PUT /threads/{id}/scope).
export default function ScopeBar({ view, files, mode, onChange }) {
  const t = useT();
  const [picking, setPicking] = useState(false);
  const items = view?.items || [];
  const direct = mode === "direct";

  return (
    <div className={`sb${direct ? " sb--off" : ""}`} title={direct ? t("Direct mode answers without searching your documents") : undefined}>
      <Library size={13} className="sb-icon" />
      <span className="sb-label">{t("Searching in")}</span>
      {items.length === 0 ? (
        <button className="sb-all" onClick={() => setPicking(true)} disabled={direct}>{t("All documents")}</button>
      ) : (
        <div className="sb-chips">
          {items.map(item => (
            <span key={keyOf(item)} className={`sb-chip sb-chip--${item.status}`}
                  title={item.status === "pending" ? t("{name}: still being indexed", { name: item.name })
                    : item.status === "unavailable" ? t("{name}: removed from your documents or without text", { name: item.name })
                    : `${item.name}${item.type === "folder" ? ` · ${t("{n} documents", { n: item.file_count })}` : ""}`}>
              {item.type === "folder" ? <Folder size={11} /> : <FileText size={11} />}
              <span className="sb-chip-name">{item.name}</span>
              {item.status === "pending" && <Loader2 size={10} className="sb-spin" />}
              <button className="sb-chip-x" disabled={direct} title={t("Remove from this conversation")}
                      onClick={() => onChange(items.filter(i => keyOf(i) !== keyOf(item)).map(({ type, id }) => ({ type, id })))}>
                <X size={10} />
              </button>
            </span>
          ))}
        </div>
      )}
      {items.length > 0 && view && !view.searched_all && (
        <span className="sb-count">{t("{n} documents", { n: view.file_count })}</span>
      )}
      <button className="sb-edit" onClick={() => setPicking(true)} disabled={direct} title={t("Choose the documents of this conversation")}>
        <SlidersHorizontal size={13} />
      </button>
      {items.length > 0 && (
        <button className="sb-reset" onClick={() => onChange([])} disabled={direct}>{t("All documents")}</button>
      )}
      {view?.notice && items.length > 0 && <span className="sb-notice" title={view.notice}>⚠</span>}

      {picking && (
        <ScopePicker files={files} initial={items} onClose={() => setPicking(false)}
                     onSave={(chosen) => { onChange(chosen); setPicking(false); }} />
      )}

      <style>{`
        .sb { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; padding: 0 4px 6px; font-size: 12px; color: var(--text-2); }
        .sb--off { opacity: 0.5; }
        .sb-icon { color: var(--text-3); flex-shrink: 0; }
        .sb-label { color: var(--text-3); }
        .sb-all, .sb-reset {
          border: 1px solid var(--border-hi); border-radius: 999px; background: var(--surface);
          font: inherit; color: var(--text-2); padding: 1px 9px; cursor: pointer;
        }
        .sb-all:hover:not(:disabled), .sb-reset:hover:not(:disabled) { color: var(--accent-2); border-color: var(--accent-2); }
        .sb-reset { border-style: dashed; }
        .sb-chips { display: flex; flex-wrap: wrap; gap: 4px; min-width: 0; }
        .sb-chip {
          display: inline-flex; align-items: center; gap: 4px; max-width: 220px;
          background: var(--accent-glow); color: var(--accent); border-radius: 999px; padding: 1px 4px 1px 8px; font-weight: 500;
        }
        .sb-chip-name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
        .sb-chip--pending { background: var(--surface-2); color: var(--text-2); }
        .sb-chip--unavailable { background: var(--surface-2); color: var(--text-3); text-decoration: line-through; }
        .sb-chip-x { display: inline-flex; border: none; background: none; color: inherit; cursor: pointer; padding: 1px; border-radius: 50%; opacity: 0.7; }
        .sb-chip-x:hover:not(:disabled) { opacity: 1; background: var(--teal-glow); }
        .sb-count { color: var(--text-3); }
        .sb-edit { display: inline-flex; border: none; background: none; color: var(--text-3); cursor: pointer; padding: 3px; border-radius: 6px; }
        .sb-edit:hover:not(:disabled) { color: var(--accent-2); background: var(--surface-2); }
        .sb button:disabled { cursor: default; }
        .sb-notice { color: var(--amber); cursor: help; }
        .sb-spin { animation: sbSpin 0.9s linear infinite; }
        @keyframes sbSpin { to { transform: rotate(360deg); } }
      `}</style>
    </div>
  );
}

function ScopePicker({ files, initial, onClose, onSave }) {
  const t = useT();
  const [selection, setSelection] = useState(() => new Map(initial.map(i => [keyOf(i), { type: i.type, id: i.id }])));
  const [query, setQuery] = useState("");
  const [closed, setClosed] = useState(() => new Set());
  const tree = useMemo(() => buildTree(files), [files]);
  const found = useMemo(() => search(files, query), [files, query]);
  const pathOf = useMemo(() => new Map(files.map(f => [f.drive_id, f.path])), [files]);

  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const pick = (item) => setSelection(s => toggle(s, item, files));
  const checkbox = (item, label, extra) => {
    const covered = coveredBy(selection, { ...item, path: item.type === "file" ? pathOf.get(item.id) : item.id });
    const checked = Boolean(covered) || selection.has(keyOf(item));
    return (
      <label className={`sp-row${covered ? " sp-row--covered" : ""}`} title={covered ? t("Included with the folder {name}", { name: covered }) : undefined}>
        <input type="checkbox" checked={checked} disabled={Boolean(covered)} onChange={() => pick(item)} />
        {label}
        {extra}
      </label>
    );
  };

  const fileRow = (f) => (
    <li key={f.drive_id}>
      {checkbox({ type: "file", id: f.drive_id },
        <><FileText size={12} className="sp-icon" /><span className="sp-name">{f.name}</span></>,
        f.status !== "indexed" && <span className="sp-state">{f.status === "empty" ? t("no text") : f.status === "error" ? t("error") : t("indexing")}</span>)}
    </li>
  );

  const folderRow = (node) => {
    const open = !closed.has(node.path);
    return (
      <li key={node.path}>
        <div className="sp-folder">
          <button className="sp-caret" onClick={() => setClosed(c => { const n = new Set(c); open ? n.add(node.path) : n.delete(node.path); return n; })}>
            {open ? <ChevronDown size={12} /> : <ChevronRight size={12} className="flip-rtl" />}
          </button>
          {checkbox({ type: "folder", id: node.path },
            <><Folder size={12} className="sp-icon" /><span className="sp-name">{node.name}</span></>,
            <span className="sp-state">{countFiles(node)}</span>)}
        </div>
        {open && <ul className="sp-list">{[...node.folders.values()].map(folderRow)}{node.files.map(fileRow)}</ul>}
      </li>
    );
  };

  const chosen = [...selection.values()];
  return (
    <div className="sp-backdrop" onClick={onClose}>
      <div className="sp-panel" role="dialog" aria-modal="true" aria-label={t("Documents of this conversation")} onClick={e => e.stopPropagation()}>
        <div className="sp-head">
          <div>
            <div className="sp-title">{t("Documents of this conversation")}</div>
            <div className="sp-sub">{t("Answers will only search the chosen documents and folders. A folder also covers files added to it later.")}</div>
          </div>
          <button className="sp-x" onClick={onClose} title={t("Close")}><X size={16} /></button>
        </div>
        <label className="sp-search">
          <Search size={13} />
          <input autoFocus placeholder={t("Search a document or folder…")} value={query} onChange={e => setQuery(e.target.value)} />
        </label>
        <div className="sp-body">
          {query.trim() ? (
            found.folders.length + found.files.length === 0 ? <p className="sp-empty">{t("No matching document.")}</p> : (
              <ul className="sp-list sp-list--top">
                {found.folders.map(path => (
                  <li key={path}>{checkbox({ type: "folder", id: path },
                    <><Folder size={12} className="sp-icon" /><span className="sp-name">{path}</span></>)}</li>
                ))}
                {found.files.map(f => (
                  <li key={f.drive_id}>{checkbox({ type: "file", id: f.drive_id },
                    <><FileText size={12} className="sp-icon" /><span className="sp-name">{f.path}</span></>)}</li>
                ))}
              </ul>
            )
          ) : tree.folders.size + tree.files.length === 0 ? (
            <p className="sp-empty">{t("No documents yet: import or sync some first.")}</p>
          ) : (
            <ul className="sp-list sp-list--top">{[...tree.folders.values()].map(folderRow)}{tree.files.map(fileRow)}</ul>
          )}
        </div>
        <div className="sp-foot">
          <button className="sp-btn" onClick={() => onSave([])}>{t("Search all documents")}</button>
          <span className="sp-spacer" />
          <button className="sp-btn" onClick={onClose}>{t("Cancel")}</button>
          <button className="sp-btn sp-btn--primary" disabled={!chosen.length} onClick={() => onSave(chosen)}>
            {t("Search only these ({n})", { n: chosen.length })}
          </button>
        </div>
      </div>

      <style>{`
        .sp-backdrop { position: fixed; inset: 0; z-index: 70; background: var(--overlay); display: flex; align-items: center; justify-content: center; padding: 16px; }
        .sp-panel { width: min(560px, 100%); max-height: min(640px, 100%); display: flex; flex-direction: column; background: var(--surface); border-radius: 14px; box-shadow: 0 16px 48px var(--shadow-tint); }
        .sp-head { display: flex; gap: 12px; align-items: flex-start; justify-content: space-between; padding: 16px 18px 10px; }
        .sp-title { font-weight: 600; font-size: 15px; color: var(--text); }
        .sp-sub { font-size: 12px; color: var(--text-2); margin-top: 3px; }
        .sp-x { border: none; background: none; color: var(--text-3); cursor: pointer; padding: 2px; border-radius: 6px; }
        .sp-x:hover { color: var(--text); background: var(--surface-2); }
        .sp-search { display: flex; align-items: center; gap: 8px; margin: 0 18px 8px; padding: 7px 10px; border: 1px solid var(--border-hi); border-radius: 8px; color: var(--text-3); }
        .sp-search input { flex: 1; border: none; outline: none; font: inherit; font-size: 13px; background: none; color: var(--text); }
        .sp-body { flex: 1; overflow-y: auto; padding: 0 12px 8px; min-height: 160px; }
        .sp-list { list-style: none; margin: 0; padding-inline-start: 18px; }
        .sp-list--top { padding-inline-start: 0; }
        .sp-folder { display: flex; align-items: center; }
        .sp-caret { display: inline-flex; border: none; background: none; color: var(--text-3); cursor: pointer; padding: 2px; }
        .sp-row { flex: 1; display: flex; align-items: center; gap: 7px; padding: 4px 6px; border-radius: 6px; font-size: 13px; color: var(--text); cursor: pointer; min-width: 0; }
        .sp-row:hover { background: var(--surface-2); }
        .sp-row--covered { color: var(--text-2); cursor: default; }
        .sp-row input { accent-color: var(--accent); margin: 0; }
        .sp-icon { color: var(--text-3); flex-shrink: 0; }
        .sp-name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
        .sp-state { margin-inline-start: auto; font-size: 11px; color: var(--text-3); padding-inline-start: 8px; flex-shrink: 0; }
        .sp-empty { font-size: 13px; color: var(--text-2); padding: 12px 6px; }
        .sp-foot { display: flex; align-items: center; gap: 8px; padding: 12px 18px; border-top: 1px solid var(--border); }
        .sp-spacer { flex: 1; }
        .sp-btn { border: 1px solid var(--border-hi); background: var(--surface); border-radius: 8px; padding: 6px 12px; font: inherit; font-size: 13px; color: var(--text-2); cursor: pointer; }
        .sp-btn:hover:not(:disabled) { color: var(--accent-2); border-color: var(--accent-2); }
        .sp-btn--primary { background: var(--grad-ink); border-color: transparent; color: var(--on-ink); box-shadow: inset 0 1px 0 var(--sheen), var(--glow-ink); }
        .sp-btn--primary:hover:not(:disabled) { color: var(--on-ink); transform: translateY(-1px); box-shadow: inset 0 1px 0 var(--sheen), var(--shadow-md); }
        .sp-btn:disabled { opacity: 0.45; cursor: default; }
        @media (max-width: 560px) { .sp-foot { flex-wrap: wrap; } .sp-spacer { display: none; } }
      `}</style>
    </div>
  );
}
