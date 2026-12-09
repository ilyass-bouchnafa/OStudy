import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  ChevronDown, ChevronRight, FileText, FileWarning, Folder, FolderPlus, FolderSync, GraduationCap, Loader2, MessageSquarePlus,
  OctagonAlert, Plus, RotateCcw, Search, SearchX, Trash2, Upload,
} from "lucide-react";
import { buildTree, countFiles, sourceKind } from "../scopeTree";
import { SOURCE_ICON } from "./SourcesSection";
import { ACCEPTED_EXTENSIONS } from "../imports";
import ExamSettings from "./ExamSettings";
import { DriveDisconnected, EmptyState, OcrProgress } from "./States";
import { rich, useT } from "../i18n";

const PENDING = new Set(["queued", "indexing"]);
const FORMATS = ACCEPTED_EXTENSIONS.map(e => e.slice(1).toUpperCase()).join(" · ");

// The library: every document, whatever conversation it is used in.
// "+" adds documents (import, Google Drive sync); each file or folder can
// start a conversation limited to it.
export default function DocumentsPanel({
  files, uploading = [], syncing = false, onImport, onSync, onOpen, onChatAbout, onExclude, onRestore, onMarkExam,
  onExamCourse, suggestExamCourse, onAsk, drive = null, onConnectDrive, syncOcr = null, onAddSource,
}) {
  const t = useT();
  const [filter, setFilter] = useState("");
  const [menuOpen, setMenuOpen] = useState(false);
  const [closed, setClosed] = useState(() => new Set());
  const [examOpen, setExamOpen] = useState(null);       // drive_id whose exam settings are open
  const menuRef = useRef(null);
  const inputRef = useRef(null);

  useEffect(() => {
    if (!menuOpen) return undefined;
    const outside = (e) => { if (menuRef.current && !menuRef.current.contains(e.target)) setMenuOpen(false); };
    const escape = (e) => { if (e.key === "Escape") setMenuOpen(false); };
    document.addEventListener("mousedown", outside);
    document.addEventListener("keydown", escape);
    return () => { document.removeEventListener("mousedown", outside); document.removeEventListener("keydown", escape); };
  }, [menuOpen]);

  const indexedCount = files.filter(f => f.status === "indexed").length;
  const excludedCount = files.filter(f => f.status === "excluded").length;
  const tree = useMemo(() => buildTree(files, () => true), [files]);
  const query = filter.trim().toLowerCase();
  const matching = query ? files.filter(f => (f.path || f.name || "").toLowerCase().includes(query)) : null;

  const pickFiles = (e) => {
    const chosen = Array.from(e.target.files || []);
    e.target.value = "";
    setMenuOpen(false);
    if (chosen.length) onImport(chosen);
  };

  // What an exam can be linked to: the folders and the root files of the courses
  const { courseFolders, rootCourses } = useMemo(() => {
    const courses = files.filter(f => f.status === "indexed" && !f.exam);
    const folders = new Set();
    courses.forEach(f => {
      const parts = f.path.split("/").slice(0, -1);
      parts.forEach((_, n) => folders.add(parts.slice(0, n + 1).join("/")));
    });
    return { courseFolders: [...folders].sort(), rootCourses: courses.filter(f => !f.path.includes("/")) };
  }, [files]);

  const fileRow = (f) => examOpen === f.drive_id && f.status === "indexed" ? (
    <React.Fragment key={f.drive_id}>
      {plainRow(f)}
      <ExamSettings file={f} folders={courseFolders} courseFiles={rootCourses} onMarkExam={onMarkExam}
                    onChange={onExamCourse} suggest={suggestExamCourse} onClose={() => setExamOpen(null)} />
    </React.Fragment>
  ) : plainRow(f);
  const examTitle = (f) => !f.exam_for ? t("Past exam, for no course yet: open its exam settings to choose one")
    : f.exam_for_auto ? t("Past exam for {name} (its folder)", { name: f.exam_for.name })
    : t("Past exam for {name}", { name: f.exam_for.name });

  const plainRow = (f) => PENDING.has(f.status) ? (
    <div key={f.drive_id} className="list-row list-row--pending"
         title={f.status === "queued" ? t("{name}: waiting to be indexed…", { name: f.name }) : t("{name}: indexing…", { name: f.name })}>
      <div className="file-item file-item--pending" role="status">
        <FileText size={12} className="file-icon" />
        <span className="file-name">{f.name}</span>
        <Loader2 size={12} className="file-spinner" aria-label={t("Indexing…")} />
      </div>
      <OcrProgress ocr={f.ocr} className="file-ocr" />
    </div>
  ) : (
    <div key={f.drive_id} className={`list-row list-row--${f.status}`}>
      <button
        className={`file-item file-item--${f.status}`}
        onClick={() => onOpen(f)}
        title={f.status === "empty" ? t("{path}: no text could be read (a scan where OCR found nothing, or only pictures), so it is not searchable", { path: f.path })
          : f.status === "error" ? t("{path}: indexing failed{reason}; it is tried again at the next sync", { path: f.path, reason: f.last_error ? ` (${f.last_error})` : "" })
          : f.status === "excluded" ? t("{path}: removed from the index", { path: f.path })
          : `${f.path} · ${f.n_chunks} chunks`}
      >
        <FileText size={12} className="file-icon" />
        <span className="file-name">{f.name}</span>
        {f.exam && f.status === "indexed" && (
          <span className={`file-exam${f.exam_for ? "" : " file-exam--unlinked"}`} title={examTitle(f)}>{t("Exam")}</span>
        )}
        {f.status === "empty" && <span className="file-tag file-tag--warning"><FileWarning size={11} aria-hidden="true" />{t("No text")}</span>}
        {f.status === "error" && <span className="file-tag file-tag--danger"><OctagonAlert size={11} aria-hidden="true" />{t("Error")}</span>}
      </button>
      {f.status === "indexed" && onMarkExam && (
        <button className={`row-action${examOpen === f.drive_id ? " row-action--on" : ""}`}
                onClick={() => setExamOpen(o => (o === f.drive_id ? null : f.drive_id))}
                aria-expanded={examOpen === f.drive_id} title={t("Past exam settings")}>
          <GraduationCap size={12} />
        </button>
      )}
      {f.status === "indexed" && (
        <button className="row-action" onClick={() => onChatAbout({ type: "file", id: f.drive_id, name: f.name })}
                title={t("Chat about this document: new conversation limited to it")}>
          <MessageSquarePlus size={12} />
        </button>
      )}
      {f.status === "excluded" ? (
        <button className="row-action row-action--visible" onClick={() => onRestore(f)} title={t("Restore: index this file again")}>
          <RotateCcw size={12} />
        </button>
      ) : (
        <button className="row-action row-action--danger" onClick={() => onExclude(f)} title={t("Remove from the index")}>
          <Trash2 size={12} />
        </button>
      )}
    </div>
  );

  const folderRow = (node) => {
    const open = !closed.has(node.path);
    const FolderIcon = (node.source && SOURCE_ICON[sourceKind(node.source)]) || Folder;
    const count = countFiles(node);
    const flip = () => setClosed(c => { const n = new Set(c); if (open) n.add(node.path); else n.delete(node.path); return n; });
    return (
      <div key={node.path} className="doc-folder">
        <div className="list-row">
          <button className="file-item doc-folder-name" onClick={flip} aria-expanded={open} title={node.path}>
            {open ? <ChevronDown size={12} className="file-icon" /> : <ChevronRight size={12} className="file-icon flip-rtl" />}
            <FolderIcon size={12} className="file-icon" />
            <span className="file-name">{node.name}</span>
            <span className="doc-folder-count">{count}</span>
          </button>
          {count > 0 && (
            <button className="row-action" onClick={() => onChatAbout({ type: "folder", id: node.path, name: node.name })}
                    title={t("Chat about this folder: new conversation limited to its documents")}>
              <MessageSquarePlus size={12} />
            </button>
          )}
        </div>
        {open && (
          <div className="doc-children">
            {[...node.folders.values()].map(folderRow)}
            {node.files.map(fileRow)}
          </div>
        )}
      </div>
    );
  };

  return (
    <div className="sidebar-section sidebar-section--grow">
      <div className="sidebar-section-header">
        {t("Documents")}
        {files.length > 0 && (
          <span className="nav-count" title={excludedCount ? t("{n} removed from the index", { n: excludedCount }) : undefined}>
            {indexedCount}
          </span>
        )}
        <div className="doc-menu-wrap" ref={menuRef}>
          <button className={`doc-add${menuOpen ? " doc-add--open" : ""}`} onClick={() => setMenuOpen(v => !v)}
                  title={t("Add documents")} aria-haspopup="menu" aria-expanded={menuOpen}>
            <Plus size={13} />
          </button>
          {menuOpen && (
            <div className="doc-menu" role="menu">
              <button className="doc-menu-item" role="menuitem" onClick={() => inputRef.current?.click()}>
                <Upload size={14} />
                <span>{t("Import files")}<small>{FORMATS} · {t("several at once")}</small></span>
              </button>
              <button className="doc-menu-item" role="menuitem" disabled={syncing} onClick={() => { onSync(); setMenuOpen(false); }}>
                <FolderSync size={14} />
                <span>{syncing ? t("Syncing…") : t("Sync")}<small>{t("Index new and changed files of every source")}</small></span>
              </button>
              {onAddSource && (
                <button className="doc-menu-item" role="menuitem" onClick={() => { onAddSource(); setMenuOpen(false); }}>
                  <FolderPlus size={14} />
                  <span>{t("Add a folder")}<small>{t("Google Drive or this computer")}</small></span>
                </button>
              )}
              <p className="doc-menu-note">{t("Imported files are added to your indexed Google Drive folder.")}</p>
            </div>
          )}
        </div>
        <input ref={inputRef} type="file" multiple accept={ACCEPTED_EXTENSIONS.join(",")} hidden onChange={pickFiles}
               data-testid="library-file-input" />
      </div>

      <DriveDisconnected drive={drive} onConnect={onConnectDrive} compact />
      {syncOcr && (
        // A sync reading a scanned file: it joins the list once read
        <div className="doc-ocr" role="status">
          <span className="doc-ocr-file" title={syncOcr.file}>{syncOcr.file}</span>
          <OcrProgress ocr={syncOcr} />
        </div>
      )}

      {files.length > 6 && (
        <label className="file-search">
          <Search size={12} />
          <input value={filter} onChange={(e) => setFilter(e.target.value)} placeholder={t("Filter…")} />
        </label>
      )}

      <div className="file-list">
        {uploading.map((p) => (
          <div key={p.key} className="list-row list-row--pending" title={t("{name}: uploading to Drive…", { name: p.name })}>
            <div className="file-item file-item--pending" role="status">
              <FileText size={12} className="file-icon" />
              <span className="file-name">{p.name}</span>
              <Loader2 size={12} className="file-spinner" aria-label={t("Indexing…")} />
            </div>
          </div>
        ))}
        {files.length === 0 && uploading.length === 0 ? (
          <EmptyState icon={FolderPlus} title={t("No documents yet")} variant="dashed" compact
                      actions={<>
                        <button className="os-btn os-btn--primary" onClick={() => inputRef.current?.click()}>
                          <Upload /> {t("Upload files")}
                        </button>
                        <button className="os-btn os-btn--secondary" onClick={onSync} disabled={syncing}>
                          <FolderSync /> {t("Sync Drive")}
                        </button>
                      </>}>
            {t("Import your course files, or sync your Google Drive folder.")}
          </EmptyState>
        ) : matching ? (
          matching.length ? matching.map(fileRow) : (
            <EmptyState icon={SearchX} title={t("No document matches “{filter}”", { filter: filter.trim() })} compact
                        actions={onAsk && (
                          <button className="os-btn os-btn--quiet" onClick={() => onAsk(filter.trim())}>
                            {t("Ask the tutor about “{filter}”", { filter: filter.trim() })}
                          </button>
                        )}>
              {t("This filter reads file names. The tutor searches inside the pages.")}
            </EmptyState>
          )
        ) : (
          <>
            {[...tree.folders.values()].map(folderRow)}
            {tree.files.map(fileRow)}
          </>
        )}
      </div>

      <style>{`
        .doc-menu-wrap { position: relative; margin-inline-start: auto; text-transform: none; letter-spacing: 0; font-weight: 400; }
        .sidebar-section-header .nav-count + .doc-menu-wrap { margin-inline-start: 6px; }
        /* What is added above the list keeps its height: the list scrolls instead */
        .sidebar-section--grow { overflow-y: auto; }
        .sidebar-section--grow > :not(.file-list) { flex-shrink: 0; }
        .sidebar-section--grow > .file-list { flex: 1 1 auto; min-height: 112px; }
        .sidebar-section .os-drive { margin: 4px 0 8px; }
        .doc-ocr { display: grid; gap: 4px; margin: 0 0 8px; padding: 8px 10px; border: 1px solid var(--hairline); border-radius: 10px; background: var(--surface); }
        .doc-ocr-file { font-size: 12.5px; font-weight: 600; color: var(--ink); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
        .file-ocr { padding: 0 10px 6px 28px; }
        .doc-add {
          width: 22px; height: 22px; display: flex; align-items: center; justify-content: center;
          border-radius: 6px; border: 1px solid var(--border); background: none; color: var(--text-2); cursor: pointer;
        }
        .doc-add:hover, .doc-add--open { border-color: var(--accent); color: var(--accent-2); background: var(--teal-tint); }
        .doc-menu {
          position: absolute; top: calc(100% + 6px); inset-inline-end: 0; width: 236px; z-index: 50;
          background: var(--surface); border: 1px solid var(--border-hi); border-radius: 12px; padding: 6px;
          box-shadow: 0 8px 32px var(--shadow-tint);
        }
        .doc-menu-item {
          display: flex; align-items: flex-start; gap: 10px; width: 100%; padding: 8px 10px; border: none; border-radius: 8px;
          background: none; font: inherit; font-size: 13px; color: var(--text-2); text-align: start; cursor: pointer;
        }
        .doc-menu-item svg { margin-top: 2px; flex-shrink: 0; }
        .doc-menu-item span { display: flex; flex-direction: column; gap: 1px; }
        .doc-menu-item small { font-size: 10.5px; color: var(--text-3); }
        .doc-menu-item:hover:not(:disabled) { background: var(--surface-2); color: var(--text); }
        .doc-menu-item:disabled { opacity: 0.55; cursor: progress; }
        .doc-menu-note { font-size: 10.5px; color: var(--text-3); padding: 6px 10px 4px; border-top: 1px solid var(--border); margin-top: 4px; line-height: 1.4; }
        .doc-folder-name { font-weight: 500; }
        .doc-folder-count { margin-inline-start: auto; font-size: 11px; color: var(--text-3); padding-inline-start: 6px; }
        .doc-children { padding-inline-start: 12px; display: flex; flex-direction: column; gap: 1px; }
      `}</style>
    </div>
  );
}
