import React, { useState, useRef, useEffect } from "react";
import { Send, Plus, X, Cpu, Database, Trash2, ChevronDown, Upload, ListChecks, BookOpen, AlignLeft } from "lucide-react";
import { api } from "../api";

// Study tools: chosen in "+" or by typing "@" at the start of the box (a list
// opens, filtered as you type), they sit as a tag in the box; the text typed
// after is the topic, nothing = the conversation's documents
const STUDY = [
  { kind: "quiz", label: "Quiz", Icon: ListChecks, hint: "Multiple-choice questions", words: ["quiz", "qcm", "mcq"] },
  { kind: "sheet", label: "Revision sheet", Icon: BookOpen, hint: "What to know, point by point", words: ["revision", "sheet", "fiche"] },
  { kind: "summary", label: "Summary", Icon: AlignLeft, hint: "The main ideas", words: ["summary", "resume", "synthese"] },
];
const STUDY_BY_KIND = Object.fromEntries(STUDY.map(t => [t.kind, t]));
const plain = (text) => text.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();
const matching = (query) => STUDY.filter(t => t.words.some(w => w.startsWith(plain(query))));
const MENTION_RE = /^@(\S*)$/;          // "@", "@qu"... while the word is being typed
const TYPED_RE = /^@(\S+)\s/;           // "@quiz " typed in full

// "+" acts on this conversation: files added here join the library and this
// conversation's scope; study tools; the mode; clearing it. Adding to the
// library alone is in DOCUMENTS, choosing among existing documents in the scope bar.
export default function InputBar({ onSend, mode, onModeChange, onClear, onImportHere, onStudy, scoped = false, disabled, fileCount }) {
  const [value, setValue]               = useState("");
  const [menuOpen, setMenuOpen]         = useState(false);
  const [uploadMsg, setUploadMsg]       = useState(null);
  const [recording, setRecording]       = useState(false);
  const [transcribing, setTranscribing] = useState(false);

  const textareaRef  = useRef(null);
  const menuRef      = useRef(null);
  const fileInputRef = useRef(null);
  const mediaRecRef  = useRef(null);
  const chunksRef    = useRef([]);

  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = Math.min(el.scrollHeight, 160) + "px";
  }, [value]);

  useEffect(() => {
    const handler = (e) => {
      if (menuRef.current && !menuRef.current.contains(e.target)) setMenuOpen(false);
    };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, []);

  const [tool, setTool] = useState(null);     // study tool waiting for its topic
  const topic = value.trim();
  const ready = tool ? (Boolean(topic) || scoped) && !disabled : Boolean(topic) && !disabled;

  const pickTool = (kind) => {
    setTool(kind);
    setMenuOpen(false);
    textareaRef.current?.focus();
  };

  // "@" at the start of an empty box: the list of study tools
  const [active, setActive] = useState(0);
  const [listClosed, setListClosed] = useState(false);
  const mention = onStudy && !tool && !listClosed ? MENTION_RE.exec(value) : null;
  const choices = mention ? matching(mention[1]) : [];

  const chooseFromList = (kind) => {
    setTool(kind);
    setValue("");
    textareaRef.current?.focus();
  };

  const changeText = (text) => {
    setListClosed(false);
    setActive(0);
    const typed = onStudy && !tool && TYPED_RE.exec(text);
    const [found] = typed ? matching(typed[1]).filter(t => t.words.includes(plain(typed[1]))) : [];
    if (found) { setTool(found.kind); setValue(text.slice(typed[0].length)); return; }
    setValue(text);
  };

  const submit = () => {
    if (disabled) return;
    if (tool) {
      if (!topic && !scoped) {
        setUploadMsg({ type: "err", text: "Type a topic, or choose the documents of this conversation (Searching in)" });
        setTimeout(() => setUploadMsg(null), 4000);
        return;
      }
      onStudy(tool, topic || null);
      setTool(null);
      setValue("");
      return;
    }
    if (!topic) return;
    onSend(topic);
    setValue("");
  };

  const handleKey = (e) => {
    if (choices.length) {
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault();
        const step = e.key === "ArrowDown" ? 1 : choices.length - 1;
        setActive(i => (i + step) % choices.length);
        return;
      }
      if (e.key === "Enter" || e.key === "Tab") { e.preventDefault(); chooseFromList(choices[Math.min(active, choices.length - 1)].kind); return; }
      if (e.key === "Escape") { e.preventDefault(); setListClosed(true); return; }
    }
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); submit(); }
    if (e.key === "Backspace" && tool && !value) setTool(null);
  };

  // Several files at once: their progress is shown by the import panel
  const handleImport = (e) => {
    const files = Array.from(e.target.files || []);
    e.target.value = "";
    setMenuOpen(false);
    if (files.length) onImportHere(files);
  };

  const startRecording = async () => {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      chunksRef.current = [];
      const mr = new MediaRecorder(stream);
      mediaRecRef.current = mr;
      mr.ondataavailable = (e) => { if (e.data.size > 0) chunksRef.current.push(e.data); };
      mr.onstop = async () => {
        stream.getTracks().forEach(t => t.stop());
        const blob = new Blob(chunksRef.current, { type: "audio/webm" });
        if (blob.size < 100) {
          setUploadMsg({ type: "err", text: "Recording too short or empty" });
          setTimeout(() => setUploadMsg(null), 4000);
          return;
        }
        
        setTranscribing(true);
        try {
          const result = await api.transcribe(blob);
          if (result.text) setValue(prev => (prev + " " + result.text).trim());
        } catch (err) {
          setUploadMsg({ type: "err", text: `Transcription error: ${err.message}` });
          setTimeout(() => setUploadMsg(null), 4000);
        } finally {
          setTranscribing(false);
        }
      };
      mr.start();
      setRecording(true);
    } catch (err) {
      setUploadMsg({ type: "err", text: "Microphone access denied" });
      setTimeout(() => setUploadMsg(null), 4000);
    }
  };

  const stopRecording = () => { mediaRecRef.current?.stop(); setRecording(false); };
  const toggleMic = () => { if (recording) stopRecording(); else startRecording(); };

  return (
    <div className="inputbar-shell">
      <input ref={fileInputRef} type="file" multiple accept=".pdf,.docx,.pptx,.txt,.md" style={{ display: "none" }} onChange={handleImport} />

      {uploadMsg && <div className={`upload-msg upload-msg--${uploadMsg.type}`}>{uploadMsg.text}</div>}
      {transcribing && <div className="upload-msg upload-msg--ok">Transcribing audio…</div>}

      <div className="inputbar">
        {choices.length > 0 && (
          <div className="mention-list" role="listbox" aria-label="Study tools">
            <div className="menu-section-label">Study tools<small className="menu-section-hint">Then type a topic, or nothing for this conversation's documents</small></div>
            {choices.map(({ kind, label, Icon, hint }, i) => (
              <button key={kind} role="option" aria-selected={i === active}
                      className={`menu-item${i === active ? " mention-item--active" : ""}`}
                      onMouseEnter={() => setActive(i)} onMouseDown={(e) => { e.preventDefault(); chooseFromList(kind); }}>
                <Icon size={14} />
                <span className="menu-text">{label}<small>{hint}</small></span>
              </button>
            ))}
          </div>
        )}
        <div className="menu-wrap" ref={menuRef}>
          <button className={`icon-btn ${menuOpen ? "active" : ""}`} onClick={() => setMenuOpen(v => !v)} title="More options">
            {menuOpen ? <X size={16} /> : <Plus size={16} />}
          </button>
          {menuOpen && (
            <div className="floating-menu">
              <button className="menu-item" onClick={() => fileInputRef.current?.click()}>
                <Upload size={14} />
                <span className="menu-text">Add files to this conversation<small>Also kept in your documents</small></span>
              </button>
              {onStudy && (
                <>
                  <div className="menu-divider" />
                  <div className="menu-section-label">Study<small className="menu-section-hint">Then type a topic, or nothing for this conversation's documents</small></div>
                  {STUDY.map(({ kind, label, Icon }) => (
                    <button key={kind} className={`menu-item ${tool === kind ? "menu-item--active" : ""}`} onClick={() => pickTool(kind)}>
                      <Icon size={14} />{label}{tool === kind && <span className="menu-check">✓</span>}
                    </button>
                  ))}
                </>
              )}
              <div className="menu-divider" />
              <div className="menu-section-label">Mode</div>
              <button className={`menu-item ${mode === "rag" ? "menu-item--active" : ""}`} onClick={() => { onModeChange("rag"); setMenuOpen(false); }}>
                <Database size={14} />RAG — Search my documents{mode === "rag" && <span className="menu-check">✓</span>}
              </button>
              <button className={`menu-item ${mode === "direct" ? "menu-item--active" : ""}`} onClick={() => { onModeChange("direct"); setMenuOpen(false); }}>
                <Cpu size={14} />Direct — General knowledge{mode === "direct" && <span className="menu-check">✓</span>}
              </button>
              <div className="menu-divider" />
              <button className="menu-item menu-item--danger" onClick={() => { onClear(); setMenuOpen(false); }}><Trash2 size={14} />Clear conversation</button>
            </div>
          )}
        </div>

        <button
          className={`mode-pill ${mode === "rag" ? "mode-pill--rag" : "mode-pill--direct"}`}
          onClick={() => onModeChange(mode === "rag" ? "direct" : "rag")}
          title={mode === "rag" ? "Answers from your documents (click for Direct mode)" : "General knowledge answers (click for RAG mode)"}
        >
          {mode === "rag" ? <Database size={10} /> : <Cpu size={10} />}
          {mode === "rag" ? "RAG" : "Direct"}
          <ChevronDown size={10} />
        </button>

        {tool && (
          <span className="study-tag" data-testid="study-tag">
            {React.createElement(STUDY_BY_KIND[tool].Icon, { size: 12 })}
            {STUDY_BY_KIND[tool].label}
            <button className="study-tag-x" onClick={() => setTool(null)} title="Cancel"><X size={11} /></button>
          </span>
        )}

        <textarea
          ref={textareaRef}
          className="input-textarea"
          rows={1}
          placeholder={recording ? "Recording… click the mic to stop" : transcribing ? "Transcribing…"
            : tool ? (scoped ? "Topic (optional): leave empty for this conversation's documents" : "Topic")
            : mode === "rag" ? "Ask anything about your documents, or type @ for study tools" : "Ask the AI directly…"}
          value={value}
          onChange={(e) => changeText(e.target.value)}
          onKeyDown={handleKey}
          disabled={disabled || transcribing}
        />

        <button className={`send-btn ${ready ? "send-btn--ready" : ""}`} onClick={submit} disabled={disabled || (!tool && !topic)}
                title={tool ? `Write the ${STUDY_BY_KIND[tool].label.toLowerCase()} (Enter)` : "Send (Enter)"}>
          <Send size={15} />
        </button>

        <button
          className={`mic-btn ${recording ? "mic-btn--recording" : ""} ${transcribing ? "mic-btn--transcribing" : ""}`}
          onClick={toggleMic}
          disabled={disabled || transcribing}
          title={recording ? "Stop recording" : "Start voice input"}
        >
          {transcribing ? (
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" style={{animation:"spin 1s linear infinite"}}>
              <path d="M21 12a9 9 0 1 1-6.219-8.56"/>
            </svg>
          ) : (
            <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round">
              <path d="M12 1a3 3 0 0 0-3 3v8a3 3 0 0 0 6 0V4a3 3 0 0 0-3-3z"/>
              <path d="M19 10v2a7 7 0 0 1-14 0v-2"/>
              <line x1="12" y1="19" x2="12" y2="23"/>
              <line x1="8" y1="23" x2="16" y2="23"/>
            </svg>
          )}
        </button>
      </div>

      <p className="inputbar-hint">
        {mode === "rag" ? `Answers from ${fileCount} document${fileCount > 1 ? "s" : ""}, with the page cited` : "Direct mode: no documents, no sources"}
        {" · "}Enter to send, Shift+Enter for a new line
      </p>

      <style>{`
        .inputbar-shell { width: 100%; display: flex; flex-direction: column; gap: 10px; }
        .upload-msg { padding: 8px 14px; border-radius: 8px; font-size: 13px; font-weight: 500; }
        .upload-msg--ok  { background: rgba(22,163,74,0.08);  border: 1px solid rgba(22,163,74,0.2);  color: var(--green); }
        .upload-msg--err { background: rgba(220,38,38,0.08);  border: 1px solid rgba(220,38,38,0.2);  color: var(--red); }
        .inputbar { display: flex; align-items: flex-end; gap: 8px; background: var(--surface); border: 1px solid var(--border-hi); border-radius: 16px; padding: 10px; box-shadow: 0 6px 24px rgba(79,70,229,0.07); transition: border-color 0.2s, box-shadow 0.2s; }
        .inputbar:focus-within { border-color: var(--accent); box-shadow: 0 0 0 3px var(--accent-glow); }
        .menu-wrap { position: relative; flex-shrink: 0; }
        .icon-btn { width: 34px; height: 34px; display: flex; align-items: center; justify-content: center; border-radius: 9px; border: 1px solid var(--border); background: var(--surface-3); color: var(--text-2); transition: all 0.15s; cursor: pointer; }
        .icon-btn:hover, .icon-btn.active { border-color: var(--accent); color: var(--accent-2); background: rgba(79,70,229,0.08); }
        .floating-menu { position: absolute; bottom: calc(100% + 10px); left: 0; width: 270px; background: var(--surface); border: 1px solid var(--border-hi); border-radius: 12px; padding: 6px; box-shadow: 0 8px 32px rgba(0,0,0,0.12); z-index: 100; animation: menuIn 0.18s cubic-bezier(0.16,1,0.3,1) both; }
        @keyframes menuIn { from { opacity:0; transform: translateY(8px) scale(0.97); } to { opacity:1; transform: translateY(0) scale(1); } }
        .menu-section-label { font-size: 10px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.08em; color: var(--text-3); padding: 4px 8px 6px; }
        .menu-divider { height: 1px; background: var(--border); margin: 4px 0; }
        .menu-item { display: flex; align-items: center; gap: 10px; width: 100%; padding: 9px 10px; border-radius: 8px; border: none; background: none; font-family: var(--font-body); font-size: 13.5px; color: var(--text-2); text-align: left; transition: all 0.12s; cursor: pointer; }
        .menu-item:hover { background: var(--surface-2); color: var(--text); }
        .menu-section-hint { display: block; font-size: 10.5px; font-weight: 400; text-transform: none; letter-spacing: 0; color: var(--text-3); margin-top: 2px; }
        .menu-text { display: flex; flex-direction: column; gap: 1px; }
        .menu-text small { font-size: 10.5px; color: var(--text-3); }
        .menu-item--active { color: var(--accent-2); }
        .menu-item--active:hover { background: rgba(79,70,229,0.08); }
        .menu-item--danger:hover { background: rgba(220,38,38,0.08); color: var(--red); }
        .menu-check { margin-left: auto; font-size: 12px; color: var(--accent-2); }
        .mode-pill { display: inline-flex; align-items: center; gap: 4px; padding: 4px 10px; border-radius: 7px; border: 1px solid var(--border); background: var(--surface-3); font-size: 11px; font-weight: 600; letter-spacing: 0.05em; text-transform: uppercase; cursor: pointer; flex-shrink: 0; align-self: flex-end; margin-bottom: 2px; transition: all 0.15s; height: 26px; }
        .mode-pill--rag    { color: var(--accent-2); border-color: rgba(79,70,229,0.3); }
        .mode-pill--direct { color: var(--green);    border-color: rgba(22,163,74,0.3); }
        .mode-pill:hover { opacity: 0.8; }
        .inputbar { position: relative; }
        .mention-list { position: absolute; bottom: calc(100% + 8px); left: 0; width: 300px; background: var(--surface); border: 1px solid var(--border-hi); border-radius: 12px; padding: 6px; box-shadow: 0 8px 32px rgba(0,0,0,0.12); z-index: 100; animation: menuIn 0.18s cubic-bezier(0.16,1,0.3,1) both; }
        .mention-item--active { background: var(--surface-2); color: var(--text); }
        .study-tag { display: inline-flex; align-items: center; gap: 5px; flex-shrink: 0; align-self: flex-end; margin-bottom: 2px; height: 26px; padding: 0 4px 0 9px; border-radius: 7px; background: var(--accent); color: white; font-size: 12px; font-weight: 600; }
        .study-tag-x { display: inline-flex; align-items: center; justify-content: center; width: 18px; height: 18px; border-radius: 5px; border: none; background: rgba(255,255,255,0.18); color: white; cursor: pointer; }
        .study-tag-x:hover { background: rgba(255,255,255,0.32); }
        .input-textarea { flex: 1; background: none; border: none; outline: none; resize: none; font-family: var(--font-body); font-size: 14.5px; color: var(--text); line-height: 1.55; min-height: 24px; max-height: 160px; overflow-y: auto; padding: 4px 0; }
        .input-textarea::placeholder { color: var(--text-3); }
        .input-textarea:disabled { opacity: 0.5; cursor: not-allowed; }
        .send-btn { width: 34px; height: 34px; display: flex; align-items: center; justify-content: center; border-radius: 9px; border: 1px solid var(--border); background: var(--surface-3); color: var(--text-3); flex-shrink: 0; transition: all 0.15s; cursor: pointer; }
        .send-btn--ready { background: var(--accent); border-color: var(--accent); color: white; box-shadow: 0 4px 16px var(--accent-glow); }
        .send-btn--ready:hover { transform: scale(1.05); }
        .send-btn:disabled { cursor: not-allowed; }
        .mic-btn { width: 34px; height: 34px; display: flex; align-items: center; justify-content: center; border-radius: 9px; border: 1px solid var(--border); background: var(--surface-3); color: var(--text-2); flex-shrink: 0; transition: all 0.2s; cursor: pointer; }
        .mic-btn:hover { border-color: var(--accent); color: var(--accent-2); }
        .mic-btn--recording { background: var(--red); border-color: var(--red); color: white; animation: micPulse 1s ease-in-out infinite; }
        .mic-btn--transcribing { opacity: 0.6; cursor: not-allowed; }
        @keyframes micPulse { 0%,100% { box-shadow: 0 0 0 0 rgba(220,38,38,0.4); } 50% { box-shadow: 0 0 0 8px rgba(220,38,38,0); } }
        .inputbar-hint { font-size: 11px; color: var(--text-3); text-align: center; }
        @keyframes spin { to { transform: rotate(360deg); } }
      `}</style>
    </div>
  );
}
