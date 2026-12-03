import React, { useState, useEffect, useCallback, useMemo, useRef } from "react";
import { FileText, Loader2, MessageSquare, PanelLeftClose, PanelLeftOpen, Plus, RotateCcw, Search, Settings, Trash2 } from "lucide-react";
import { api, driveUrl } from "./api";
import { PDF_FORMATS, ViewerContext } from "./viewerContext";
import ChatWindow from "./components/ChatWindow";
import InputBar from "./components/InputBar";
import DocViewer from "./components/DocViewer";
import PdfViewer from "./components/PdfViewer";
import SettingsPanel from "./components/SettingsPanel";
import SyncBadge from "./components/SyncBadge";

const NARROW = 820;   // below this width the sidebar overlays the chat

const now = () => new Date().toLocaleTimeString("en-US", { hour: "2-digit", minute: "2-digit" });

// Background glow following the cursor, at most one style write per frame
function useCursorGlow() {
  useEffect(() => {
    let frame = null;
    const move = (e) => {
      if (frame) return;
      frame = requestAnimationFrame(() => {
        document.body.style.setProperty("--cx", e.clientX + "px");
        document.body.style.setProperty("--cy", e.clientY + "px");
        frame = null;
      });
    };
    window.addEventListener("mousemove", move);
    return () => {
      window.removeEventListener("mousemove", move);
      if (frame) cancelAnimationFrame(frame);
    };
  }, []);
}

export default function App() {
  const [messages, setMessages]       = useState([]);
  const [loading, setLoading]         = useState(false);
  const [mode, setMode]               = useState("rag");
  const [syncStatus, setSyncStatus]   = useState("idle"); // idle | syncing | error
  const [files, setFiles]             = useState([]);
  const [online, setOnline]           = useState(true);
  // Sync state reported by the backend (its own auto-sync thread is the only scheduler)
  const [backendSync, setBackendSync] = useState({ syncing: false, last_time: null });
  const [sidebarOpen, setSidebarOpen] = useState(() => window.innerWidth > NARROW);
  const [threadId, setThreadId]       = useState(() => crypto.randomUUID());
  const [pastThreads, setPastThreads] = useState([]);
  const [fileFilter, setFileFilter]   = useState("");
  // Files sent with /upload whose request has not returned yet (Drive upload + indexing)
  const [pendingUploads, setPendingUploads] = useState([]);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [viewerSource, setViewerSource] = useState(null);   // cited source open in the built-in viewer
  const loadingRef = useRef(false);

  useCursorGlow();

  const closeSidebarIfNarrow = () => { if (window.innerWidth <= NARROW) setSidebarOpen(false); };

  // ── Conversations ─────────────────────────────────────────────────────────
  const loadThreads = useCallback(async () => {
    try {
      const data = await api.getThreads();
      setPastThreads(Array.isArray(data) ? data : []);
    } catch {}
  }, []);

  useEffect(() => { loadThreads(); }, [loadThreads, messages.length]);

  const handleNewConversation = useCallback(() => {
    setThreadId(crypto.randomUUID());
    setMessages([]);
    closeSidebarIfNarrow();
  }, []);

  const handleSelectThread = useCallback(async (selectedThreadId) => {
    setThreadId(selectedThreadId);
    closeSidebarIfNarrow();
    try {
      const history = await api.getHistory(selectedThreadId);
      // Each answer keeps its question: "Ask in Direct mode" after a refusal re-asks it
      setMessages(history.map((m, i) => ({
        ...m,
        dbId: m.id,
        id: crypto.randomUUID(),
        question: m.role === "assistant" && history[i - 1]?.role === "user" ? history[i - 1].content : undefined,
      })));
    } catch {
      setMessages([]);
    }
  }, []);

  // ── Online check + backend sync state ─────────────────────────────────────
  useEffect(() => {
    const check = async () => {
      try {
        const health = await api.health();
        setBackendSync(health.sync || {});
        setOnline(true);
      } catch {
        setOnline(false);
      }
    };
    check();
    const t = setInterval(check, 15000);
    return () => clearInterval(t);
  }, []);

  // ── Files ─────────────────────────────────────────────────────────────────
  const loadFiles = useCallback(async () => {
    try {
      const data = await api.getFiles();
      setFiles(Array.isArray(data) ? data : []);
    } catch {}
  }, []);

  useEffect(() => { loadFiles(); }, [loadFiles]);

  // A sync started elsewhere (auto-sync, restored file) just finished: refresh the list
  const wasSyncing = useRef(false);
  useEffect(() => {
    if (wasSyncing.current && !backendSync.syncing) loadFiles();
    wasSyncing.current = Boolean(backendSync.syncing);
  }, [backendSync.syncing, loadFiles]);

  const indexedCount = files.filter(f => f.status === "indexed").length;
  const excludedCount = files.filter(f => f.status === "excluded").length;
  const visibleFiles = useMemo(() => {
    const q = fileFilter.trim().toLowerCase();
    return q ? files.filter(f => (f.path || f.name || "").toLowerCase().includes(q)) : files;
  }, [files, fileFilter]);

  // ── Manual sync (scheduled syncs run in the backend, not here) ────────────
  const handleSync = useCallback(async () => {
    if (syncStatus === "syncing" || backendSync.syncing) return;
    setSyncStatus("syncing");
    try {
      // The backend answers at once and syncs in the background: wait for it
      await api.sync();
      let status = await api.syncStatus();
      while (status.syncing) {
        await new Promise(resolve => setTimeout(resolve, 2000));
        status = await api.syncStatus();
      }
      setBackendSync(status);
      await loadFiles();
      if (status.last_result?.errors?.length) throw new Error("sync finished with errors");
      setSyncStatus("idle");
    } catch {
      setSyncStatus("error");
      setTimeout(() => setSyncStatus("idle"), 4000);
    }
  }, [syncStatus, backendSync.syncing, loadFiles]);

  // ── Send message ──────────────────────────────────────────────────────────
  // modeOverride: "Ask in Direct mode" after a refusal, without switching the input mode
  const handleSend = useCallback(async (text, modeOverride) => {
    if (!text.trim() || loadingRef.current) return;
    const sendMode = modeOverride || mode;

    const userId = crypto.randomUUID();
    setMessages(prev => [...prev, { id: userId, role: "user", content: text, timestamp: now() }]);
    loadingRef.current = true;
    setLoading(sendMode);

    try {
      const result = await api.chat({ message: text, mode: sendMode, thread_id: threadId });
      const [questionId, answerId] = result.message_ids || [];
      setMessages(prev => [...prev.map(m => (m.id === userId ? { ...m, dbId: questionId } : m)), {
        id: crypto.randomUUID(),
        dbId: answerId,
        role: "assistant",
        content: result.answer || "No response.",
        sources: result.sources || [],
        refused: Boolean(result.refused),
        unsourced: Boolean(result.unsourced),
        notice: result.notice || null,   // another provider answered (daily quota used up)
        mode: result.mode || sendMode,
        question: text,
        timestamp: now(),
      }]);
    } catch (err) {
      setMessages(prev => [...prev, {
        id: crypto.randomUUID(),
        role: "assistant",
        error: true,
        content: `Error: ${err.message}`,
        timestamp: now(),
      }]);
    } finally {
      loadingRef.current = false;
      setLoading(false);
    }
  }, [mode, threadId]);

  const handleAskDirect = useCallback((question) => handleSend(question, "direct"), [handleSend]);

  // ── Upload / clear ────────────────────────────────────────────────────────
  const handleUpload = useCallback(async (file) => {
    const pending = { id: crypto.randomUUID(), name: file.name };
    setPendingUploads(prev => [pending, ...prev]);
    try {
      const result = await api.upload(file);
      await loadFiles();   // refresh first, so the file never vanishes from the list
      return result;
    } finally {
      setPendingUploads(prev => prev.filter(p => p.id !== pending.id));
    }
  }, [loadFiles]);

  // ── Edit a question ───────────────────────────────────────────────────────
  // The edited question replaces its answer and everything after it: later
  // turns depended on the old answer and would give the model an
  // inconsistent history. They are deleted on the server before re-asking.
  const handleEditQuestion = useCallback(async (message, text) => {
    const i = messages.findIndex(m => m.id === message.id);
    if (i < 0 || loadingRef.current) return;
    const tail = messages.slice(i);
    const answerMode = messages[i + 1]?.role === "assistant" ? messages[i + 1].mode : undefined;
    setMessages(messages.slice(0, i));
    const ids = tail.map(m => m.dbId).filter(id => id != null);
    if (ids.length) {
      try { await api.deleteMessages(threadId, ids); } catch {}
    }
    handleSend(text, answerMode);
  }, [messages, threadId, handleSend]);

  // ── Delete ────────────────────────────────────────────────────────────────
  const handleDeleteThread = useCallback(async (thread) => {
    if (!window.confirm(`Delete the conversation "${thread.preview || "New conversation"}"?`)) return;
    try { await api.clearMemory(thread.thread_id); } catch {}
    if (thread.thread_id === threadId) {
      setThreadId(crypto.randomUUID());
      setMessages([]);
    }
    loadThreads();
  }, [threadId, loadThreads]);

  const handleExcludeFile = useCallback(async (file) => {
    if (!window.confirm(`Remove "${file.name}" from the index?\n\nIt stays in your Google Drive, but its pages will no longer be searched or synced until you restore it.`)) return;
    try {
      await api.excludeFile(file.drive_id);
    } catch (err) {
      window.alert(err.message);
    }
    loadFiles();
  }, [loadFiles]);

  const handleRestoreFile = useCallback(async (file) => {
    try {
      await api.restoreFile(file.drive_id);
      setBackendSync(prev => ({ ...prev, syncing: true }));   // re-indexed by a background sync
    } catch (err) {
      window.alert(err.message);
    }
    loadFiles();
  }, [loadFiles]);

  const handleClear = useCallback(async () => {
    setMessages([]);
    try { await api.clearMemory(threadId); } catch {}
  }, [threadId]);

  const currentTitle = pastThreads.find(t => t.thread_id === threadId)?.preview
    || messages.find(m => m.role === "user")?.content
    || "New conversation";

  return (
    <ViewerContext.Provider value={setViewerSource}>
    <div className="app">
      {/* ── Sidebar ───────────────────────────────────────────── */}
      {sidebarOpen && <div className="sidebar-backdrop" onClick={() => setSidebarOpen(false)} />}
      <aside className={`sidebar ${sidebarOpen ? "sidebar--open" : "sidebar--closed"}`}>
        <div className="sidebar-header">
          {sidebarOpen && (
            <div className="sidebar-logo">
              <span className="logo-mark">D</span>
              <span className="logo-text">DriveRAG</span>
            </div>
          )}
          <button
            className="sidebar-toggle"
            onClick={() => setSidebarOpen(v => !v)}
            title={sidebarOpen ? "Hide sidebar" : "Show sidebar"}
          >
            {sidebarOpen ? <PanelLeftClose size={15} /> : <PanelLeftOpen size={15} />}
          </button>
        </div>

        {!sidebarOpen && (
          <>
            <button className="sidebar-icon-btn" onClick={handleNewConversation} title="New conversation">
              <Plus size={16} />
            </button>
            <button className="sidebar-icon-btn sidebar-icon-btn--bottom" onClick={() => setSettingsOpen(true)} title="Settings">
              <Settings size={16} />
            </button>
          </>
        )}

        {sidebarOpen && (
          <div className="sidebar-body">
            <div className="sidebar-section">
              <button className="new-conv-btn" onClick={handleNewConversation}>
                <Plus size={14} /> New conversation
              </button>
              <div className="sidebar-section-header">Conversations</div>
              <div className="thread-list">
                {pastThreads.length === 0 && <p className="sidebar-empty">No conversations yet.</p>}
                {pastThreads.map((t) => (
                  <div key={t.thread_id} className={`list-row ${t.thread_id === threadId ? "list-row--active" : ""}`}>
                    <button className="thread-item" onClick={() => handleSelectThread(t.thread_id)} title={t.preview}>
                      <MessageSquare size={12} className="thread-icon" />
                      <span className="thread-text">{t.preview || "New conversation"}</span>
                    </button>
                    <button className="row-action row-action--danger" onClick={() => handleDeleteThread(t)} title="Delete conversation">
                      <Trash2 size={12} />
                    </button>
                  </div>
                ))}
              </div>
            </div>

            <div className="sidebar-section sidebar-section--grow">
              <div className="sidebar-section-header">
                Documents
                {files.length > 0 && (
                  <span className="nav-count" title={excludedCount ? `${excludedCount} removed from the index` : undefined}>
                    {indexedCount}
                  </span>
                )}
              </div>
              {files.length > 6 && (
                <label className="file-search">
                  <Search size={12} />
                  <input
                    value={fileFilter}
                    onChange={(e) => setFileFilter(e.target.value)}
                    placeholder="Filter…"
                  />
                </label>
              )}
              <div className="file-list">
                {pendingUploads.map((p) => (
                  <div key={p.id} className="list-row list-row--pending" title={`${p.name}: uploading to Drive and indexing…`}>
                    <div className="file-item file-item--pending" role="status">
                      <FileText size={12} className="file-icon" />
                      <span className="file-name">{p.name}</span>
                      <Loader2 size={12} className="file-spinner" aria-label="Indexing" />
                    </div>
                  </div>
                ))}
                {files.length === 0 && pendingUploads.length === 0 ? (
                  <p className="sidebar-empty">No documents indexed yet. Sync your Drive to get started.</p>
                ) : files.length > 0 && visibleFiles.length === 0 ? (
                  <p className="sidebar-empty">No matching documents.</p>
                ) : (
                  visibleFiles.map((f) => (
                    <div key={f.drive_id} className={`list-row list-row--${f.status}`}>
                      <button
                        className={`file-item file-item--${f.status}`}
                        onClick={() => window.open(driveUrl(f.drive_id), "_blank", "noopener")}
                        title={f.status === "empty" ? `${f.path}: no text extracted (scanned PDF?)`
                          : f.status === "error" ? `${f.path}: indexing error`
                          : f.status === "excluded" ? `${f.path}: removed from the index`
                          : `${f.path} · ${f.n_chunks} chunks`}
                      >
                        <FileText size={12} className="file-icon" />
                        <span className="file-name">{f.name}</span>
                        {f.status !== "indexed" && f.status !== "excluded" && <span className="file-status" />}
                      </button>
                      {f.status === "excluded" ? (
                        <button className="row-action row-action--visible" onClick={() => handleRestoreFile(f)} title="Restore: index this file again">
                          <RotateCcw size={12} />
                        </button>
                      ) : (
                        <button className="row-action row-action--danger" onClick={() => handleExcludeFile(f)} title="Remove from the index">
                          <Trash2 size={12} />
                        </button>
                      )}
                    </div>
                  ))
                )}
              </div>
            </div>

            <div className="sidebar-footer">
              <button className="settings-btn" onClick={() => setSettingsOpen(true)}>
                <Settings size={14} /> Settings
              </button>
            </div>
          </div>
        )}
      </aside>

      {settingsOpen && <SettingsPanel onClose={() => setSettingsOpen(false)} />}
      {viewerSource && (
        PDF_FORMATS.has(viewerSource.format)
          ? <PdfViewer key={`${viewerSource.drive_id}:${viewerSource.page}`} source={viewerSource} onClose={() => setViewerSource(null)} />
          : <DocViewer key={`${viewerSource.drive_id}:${viewerSource.page}`} source={viewerSource} onClose={() => setViewerSource(null)} />
      )}

      {/* ── Main ──────────────────────────────────────────────── */}
      <main className="main">
        <header className="topbar">
          <div className="topbar-left">
            <div
              className={`status-dot ${online ? "status-dot--online" : "status-dot--offline"}`}
              title={online ? "Server connected" : "Server unreachable"}
            />
            <span className="topbar-title">{messages.length ? currentTitle : "New conversation"}</span>
          </div>
          <div className="topbar-right">
            {!online && <span className="offline-label">Offline</span>}
            <SyncBadge
              status={syncStatus === "idle" && backendSync.syncing ? "syncing" : syncStatus}
              lastSync={backendSync.last_time}
              fileCount={indexedCount}
              onSync={handleSync}
            />
          </div>
        </header>

        <div className="scroll-area">
          <div className="chat-container">
            <ChatWindow
              messages={messages}
              loading={loading}
              files={files}
              onSuggestion={handleSend}
              onAskDirect={handleAskDirect}
              onEditQuestion={handleEditQuestion}
            />
          </div>
        </div>

        <div className="input-area">
          <div className="input-container">
            <InputBar
              onSend={handleSend}
              mode={mode}
              onModeChange={setMode}
              onSync={handleSync}
              onClear={handleClear}
              onUpload={handleUpload}
              disabled={Boolean(loading) || !online}
              fileCount={indexedCount}
            />
          </div>
        </div>
      </main>

      <style>{`
        /* ── Layout ─────────────────────────────────────────── */
        .app {
          display: flex;
          height: 100vh;
          overflow: hidden;
          background: var(--bg);
          position: relative;
        }

        /* ── Sidebar ────────────────────────────────────────── */
        .sidebar {
          display: flex;
          flex-direction: column;
          background: var(--surface);
          border-right: 1px solid var(--border);
          transition: width 0.25s cubic-bezier(0.16,1,0.3,1);
          overflow: hidden;
          flex-shrink: 0;
          z-index: 20;
        }
        .sidebar--open  { width: 260px; }
        .sidebar--closed { width: 52px; align-items: center; }
        .sidebar-backdrop { display: none; }

        .sidebar-header {
          display: flex;
          align-items: center;
          justify-content: space-between;
          gap: 8px;
          padding: 14px 12px;
          border-bottom: 1px solid var(--border);
          min-height: 56px;
          width: 100%;
          flex-shrink: 0;
        }
        .sidebar--closed .sidebar-header { justify-content: center; }
        .sidebar-logo { display: flex; align-items: center; gap: 10px; overflow: hidden; }
        .logo-mark {
          width: 28px;
          height: 28px;
          background: linear-gradient(135deg, var(--accent), var(--accent-2));
          border-radius: 8px;
          display: flex;
          align-items: center;
          justify-content: center;
          font-family: var(--font-display);
          font-size: 14px;
          font-weight: 700;
          color: white;
          flex-shrink: 0;
          box-shadow: 0 4px 12px var(--accent-glow);
        }
        .logo-text {
          font-family: var(--font-display);
          font-size: 17px;
          font-weight: 700;
          color: var(--text);
          white-space: nowrap;
        }
        .sidebar-toggle, .sidebar-icon-btn {
          width: 28px; height: 28px;
          display: flex; align-items: center; justify-content: center;
          border-radius: 7px;
          border: 1px solid var(--border);
          background: none;
          color: var(--text-3);
          flex-shrink: 0;
          transition: all 0.15s;
        }
        .sidebar-icon-btn { margin-top: 12px; color: var(--text-2); }
        .sidebar-toggle:hover, .sidebar-icon-btn:hover { border-color: var(--accent); color: var(--accent-2); }

        .sidebar-body { display: flex; flex-direction: column; flex: 1; min-height: 0; }
        .sidebar-section {
          padding: 14px 10px;
          border-bottom: 1px solid var(--border);
          display: flex;
          flex-direction: column;
          min-height: 0;
        }
        .sidebar-section--grow { flex: 1; border-bottom: none; }
        .sidebar-section-header {
          display: flex;
          align-items: center;
          gap: 6px;
          font-size: 11px;
          font-weight: 600;
          text-transform: uppercase;
          letter-spacing: 0.07em;
          color: var(--text-3);
          padding: 0 6px 8px;
        }
        .nav-count {
          margin-left: auto;
          background: var(--surface-3);
          border: 1px solid var(--border);
          border-radius: 10px;
          padding: 0 7px;
          font-size: 11px;
          letter-spacing: 0;
          color: var(--text-2);
        }
        .sidebar-icon-btn--bottom { margin-top: auto; margin-bottom: 12px; }
        .sidebar-footer { padding: 8px 12px 12px; border-top: 1px solid var(--border); }
        .settings-btn {
          display: flex; align-items: center; gap: 8px; width: 100%;
          padding: 7px 8px; border: none; border-radius: 8px; background: none;
          color: var(--text-2); font: inherit; font-size: 13px; cursor: pointer;
        }
        .settings-btn:hover { background: var(--surface-2); color: var(--accent-2); }
        .sidebar-empty { font-size: 12px; color: var(--text-3); padding: 2px 8px; line-height: 1.5; }

        .new-conv-btn {
          width: 100%;
          padding: 8px 12px;
          border-radius: 9px;
          border: 1px solid var(--border-hi);
          background: var(--surface-2);
          color: var(--text);
          font-size: 13px;
          font-weight: 500;
          margin-bottom: 14px;
          transition: all 0.15s ease;
          display: flex;
          align-items: center;
          justify-content: center;
          gap: 6px;
        }
        .new-conv-btn:hover {
          background: rgba(79, 70, 229, 0.08);
          border-color: var(--accent);
          color: var(--accent-2);
        }

        .thread-list {
          display: flex;
          flex-direction: column;
          gap: 2px;
          max-height: 220px;
          overflow-y: auto;
        }
        .thread-item, .file-item {
          display: flex;
          align-items: center;
          gap: 8px;
          width: 100%;
          padding: 7px 8px;
          border-radius: 7px;
          border: none;
          background: none;
          font-size: 12.5px;
          color: var(--text-2);
          text-align: left;
          transition: color 0.12s ease;
        }
        .list-row {
          display: flex;
          align-items: center;
          border-radius: 7px;
          transition: background 0.12s ease;
        }
        .list-row:hover { background: var(--surface-2); }
        .list-row .thread-item, .list-row .file-item { flex: 1; min-width: 0; }
        .list-row:hover .thread-item, .list-row:hover .file-item { color: var(--text); }
        .list-row--active { background: rgba(79, 70, 229, 0.1); }
        .list-row--active:hover { background: rgba(79, 70, 229, 0.14); }
        .list-row--active .thread-item, .list-row--active:hover .thread-item { color: var(--accent-2); font-weight: 500; }
        .row-action {
          display: flex;
          align-items: center;
          justify-content: center;
          width: 24px;
          height: 24px;
          margin-right: 4px;
          border-radius: 6px;
          border: none;
          background: none;
          color: var(--text-3);
          flex-shrink: 0;
          opacity: 0;
          transition: all 0.12s;
        }
        .list-row:hover .row-action, .row-action--visible { opacity: 1; }
        .row-action:hover { background: var(--surface-3); color: var(--accent-2); }
        .row-action--danger:hover { background: rgba(220,38,38,0.08); color: var(--red); }
        .list-row--excluded .file-name { text-decoration: line-through; }
        .file-item--excluded { color: var(--text-3); }
        .thread-icon, .file-icon { flex-shrink: 0; opacity: 0.6; }
        .thread-text, .file-name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

        .file-search {
          display: flex;
          align-items: center;
          gap: 6px;
          margin: 0 2px 8px;
          padding: 6px 9px;
          border: 1px solid var(--border);
          border-radius: 8px;
          background: var(--surface-2);
          color: var(--text-3);
          transition: border-color 0.15s;
        }
        .file-search:focus-within { border-color: var(--accent); }
        .file-search input {
          flex: 1;
          min-width: 0;
          border: none;
          outline: none;
          background: none;
          font-family: var(--font-body);
          font-size: 12.5px;
          color: var(--text);
        }
        .file-search input::placeholder { color: var(--text-3); }
        .file-list { display: flex; flex-direction: column; gap: 1px; overflow-y: auto; min-height: 0; }
        .file-item:hover .file-icon { color: var(--accent-2); opacity: 1; }
        .file-status { margin-left: auto; width: 6px; height: 6px; border-radius: 50%; flex-shrink: 0; }
        .file-item--empty { color: var(--text-3); }
        .file-item--empty .file-status { background: var(--amber); }
        .file-item--error .file-status { background: var(--red); }
        .list-row--pending:hover { background: none; }
        .file-item--pending, .list-row--pending:hover .file-item--pending { color: var(--text-3); cursor: progress; }
        .file-spinner { margin-left: auto; margin-right: 6px; flex-shrink: 0; color: var(--accent-2); animation: fileSpin 0.9s linear infinite; }
        @keyframes fileSpin { to { transform: rotate(360deg); } }
        @media (prefers-reduced-motion: reduce) { .file-spinner { animation-duration: 2.4s; } }

        /* ── Main ───────────────────────────────────────────── */
        .main {
          flex: 1;
          display: flex;
          flex-direction: column;
          overflow: hidden;
          min-width: 0;
        }

        .topbar {
          display: flex;
          align-items: center;
          justify-content: space-between;
          gap: 16px;
          padding: 10px 24px;
          border-bottom: 1px solid var(--border);
          background: rgba(255,255,255,0.8);
          backdrop-filter: blur(8px);
          flex-shrink: 0;
          min-height: 56px;
        }
        .topbar-left { display: flex; align-items: center; gap: 10px; min-width: 0; }
        .topbar-title {
          font-size: 13.5px;
          font-weight: 500;
          color: var(--text);
          overflow: hidden;
          text-overflow: ellipsis;
          white-space: nowrap;
        }
        .status-dot {
          width: 8px; height: 8px;
          border-radius: 50%;
          flex-shrink: 0;
        }
        .status-dot--online  { background: var(--green); box-shadow: 0 0 8px var(--green); animation: pulse 2s ease-in-out infinite; }
        .status-dot--offline { background: var(--red); }
        @keyframes pulse {
          0%,100% { opacity:1; }
          50% { opacity:0.5; }
        }
        .offline-label { font-size: 12px; font-weight: 500; color: var(--red); }
        .topbar-right { display: flex; align-items: center; gap: 10px; flex-shrink: 0; }

        .scroll-area {
          flex: 1;
          overflow-y: auto;
          padding: 0 24px;
        }
        .chat-container {
          max-width: 780px;
          margin: 0 auto;
          min-height: 100%;
          display: flex;
          flex-direction: column;
        }

        .input-area {
          background: linear-gradient(to top, var(--bg) 80%, transparent);
          padding: 12px 24px 18px;
          flex-shrink: 0;
        }
        .input-container {
          max-width: 780px;
          margin: 0 auto;
        }

        /* ── Narrow screens: the sidebar overlays the chat ─── */
        @media (max-width: ${NARROW}px) {
          .sidebar--open {
            position: absolute;
            top: 0; bottom: 0; left: 0;
            box-shadow: 8px 0 32px rgba(15,15,26,0.12);
          }
          .sidebar-backdrop {
            display: block;
            position: absolute;
            inset: 0;
            background: rgba(15,15,26,0.2);
            z-index: 15;
          }
          .topbar { padding: 10px 16px; }
          .scroll-area { padding: 0 16px; }
          .input-area { padding: 10px 16px 14px; }
        }
      `}</style>
    </div>
    </ViewerContext.Provider>
  );
}
