import React, { useState, useEffect, useCallback, useMemo, useRef } from "react";
import { FileText, MessageSquare, PanelLeftClose, PanelLeftOpen, Plus, Search } from "lucide-react";
import { api, driveUrl } from "./api";
import ChatWindow from "./components/ChatWindow";
import InputBar from "./components/InputBar";
import SyncBadge from "./components/SyncBadge";

const NARROW = 820;   // below this width the sidebar overlays the chat

const now = () => new Date().toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });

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
      setMessages(history.map(m => ({ ...m, id: crypto.randomUUID() })));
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

  const indexedCount = files.filter(f => f.status === "indexed").length;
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

    setMessages(prev => [...prev, { id: crypto.randomUUID(), role: "user", content: text, timestamp: now() }]);
    loadingRef.current = true;
    setLoading(sendMode);

    try {
      const result = await api.chat({ message: text, mode: sendMode, thread_id: threadId });
      setMessages(prev => [...prev, {
        id: crypto.randomUUID(),
        role: "assistant",
        content: result.answer || "Pas de réponse.",
        sources: result.sources || [],
        refused: Boolean(result.refused),
        unsourced: Boolean(result.unsourced),
        mode: result.mode || sendMode,
        question: text,
        timestamp: now(),
      }]);
    } catch (err) {
      setMessages(prev => [...prev, {
        id: crypto.randomUUID(),
        role: "assistant",
        error: true,
        content: `Erreur : ${err.message}`,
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
    const result = await api.upload(file);
    await loadFiles();
    return result;
  }, [loadFiles]);

  const handleClear = useCallback(async () => {
    setMessages([]);
    try { await api.clearMemory(threadId); } catch {}
  }, [threadId]);

  const currentTitle = pastThreads.find(t => t.thread_id === threadId)?.preview
    || messages.find(m => m.role === "user")?.content
    || "Nouvelle conversation";

  return (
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
            title={sidebarOpen ? "Masquer le panneau" : "Afficher le panneau"}
          >
            {sidebarOpen ? <PanelLeftClose size={15} /> : <PanelLeftOpen size={15} />}
          </button>
        </div>

        {!sidebarOpen && (
          <button className="sidebar-icon-btn" onClick={handleNewConversation} title="Nouvelle conversation">
            <Plus size={16} />
          </button>
        )}

        {sidebarOpen && (
          <div className="sidebar-body">
            <div className="sidebar-section">
              <button className="new-conv-btn" onClick={handleNewConversation}>
                <Plus size={14} /> Nouvelle conversation
              </button>
              <div className="sidebar-section-header">Conversations</div>
              <div className="thread-list">
                {pastThreads.length === 0 && <p className="sidebar-empty">Aucune conversation pour l'instant.</p>}
                {pastThreads.map((t) => (
                  <button
                    key={t.thread_id}
                    className={`thread-item ${t.thread_id === threadId ? "thread-item--active" : ""}`}
                    onClick={() => handleSelectThread(t.thread_id)}
                    title={t.preview}
                  >
                    <MessageSquare size={12} className="thread-icon" />
                    <span className="thread-text">{t.preview || "Nouvelle conversation"}</span>
                  </button>
                ))}
              </div>
            </div>

            <div className="sidebar-section sidebar-section--grow">
              <div className="sidebar-section-header">
                Mes documents
                {files.length > 0 && <span className="nav-count">{indexedCount}</span>}
              </div>
              {files.length > 6 && (
                <label className="file-search">
                  <Search size={12} />
                  <input
                    value={fileFilter}
                    onChange={(e) => setFileFilter(e.target.value)}
                    placeholder="Filtrer…"
                  />
                </label>
              )}
              <div className="file-list">
                {files.length === 0 ? (
                  <p className="sidebar-empty">Aucun document indexé. Lance une synchronisation de ton Drive.</p>
                ) : visibleFiles.length === 0 ? (
                  <p className="sidebar-empty">Aucun document ne correspond.</p>
                ) : (
                  visibleFiles.map((f) => (
                    <button
                      key={f.drive_id}
                      className={`file-item file-item--${f.status}`}
                      onClick={() => window.open(driveUrl(f.drive_id), "_blank", "noopener")}
                      title={f.status === "empty" ? `${f.path} : aucun texte extrait (PDF scanné ?)`
                        : f.status === "error" ? `${f.path} : erreur d'indexation`
                        : `${f.path} · ${f.n_chunks} passages`}
                    >
                      <FileText size={12} className="file-icon" />
                      <span className="file-name">{f.name}</span>
                      {f.status !== "indexed" && <span className="file-status" />}
                    </button>
                  ))
                )}
              </div>
            </div>
          </div>
        )}
      </aside>

      {/* ── Main ──────────────────────────────────────────────── */}
      <main className="main">
        <header className="topbar">
          <div className="topbar-left">
            <div
              className={`status-dot ${online ? "status-dot--online" : "status-dot--offline"}`}
              title={online ? "Serveur connecté" : "Serveur injoignable"}
            />
            <span className="topbar-title">{messages.length ? currentTitle : "Nouvelle conversation"}</span>
          </div>
          <div className="topbar-right">
            {!online && <span className="offline-label">Hors ligne</span>}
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
          transition: all 0.12s ease;
        }
        .thread-item:hover, .file-item:hover { background: var(--surface-2); color: var(--text); }
        .thread-item--active { background: rgba(79, 70, 229, 0.1); color: var(--accent-2); font-weight: 500; }
        .thread-item--active:hover { background: rgba(79, 70, 229, 0.14); color: var(--accent-2); }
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
  );
}
