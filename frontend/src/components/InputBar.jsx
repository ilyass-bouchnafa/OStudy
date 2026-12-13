import React, { useState, useRef, useEffect } from "react";
import { Send, Square, Plus, X, Cpu, Database, Trash2, ChevronDown, ChevronLeft, ChevronRight, Upload, Settings2,
         GraduationCap, BookCheck, Sparkles } from "lucide-react";
import { ModelMenuItems } from "./ModelChoice";
import { api } from "../api";
import { DEFAULT_SKILLS, iconOf, matchingSkills, skillDescription, skillName, skillNamed } from "../skills";
import { t, useT } from "../i18n";

// Skills (quiz, revision sheet... and the user's own): chosen in "+" or by
// typing "@" at the start of the box (a list opens, filtered as you type), they
// sit as a tag in the box; the text typed after is the topic (or the text to
// work on), nothing = the conversation's documents
const MENTION_RE = /^@(\S*)$/;          // "@", "@qu"... while the word is being typed
const TYPED_RE = /^@(\S+)\s/;           // "@quiz " typed in full

function SkillOptions({ skills, isActive, onPick, onHover, role }) {
  const t = useT();
  const groups = [[t("Study"), skills.filter(s => s.builtin)], [t("My skills"), skills.filter(s => !s.builtin)]];
  let index = -1;
  return groups.filter(([, list]) => list.length).map(([label, list]) => (
    <React.Fragment key={label}>
      <div className="menu-section-label menu-section-label--sub">{label}</div>
      {list.map((skill) => {
        index += 1;
        const i = index;
        const Icon = iconOf(skill);
        return (
          <button key={skill.id} role={role} aria-selected={role === "option" ? isActive(skill, i) : undefined}
                  className={`menu-item${isActive(skill, i) ? (role === "option" ? " mention-item--active" : " menu-item--active") : ""}`}
                  onMouseEnter={onHover ? () => onHover(i) : undefined}
                  onMouseDown={role === "option" ? (e) => { e.preventDefault(); onPick(skill); } : undefined}
                  onClick={role === "option" ? undefined : () => onPick(skill)}>
            <Icon size={14} />
            <span className="menu-text">{skillName(skill)}<small>{skillDescription(skill) || `@${skill.handle}`}</small></span>
          </button>
        );
      })}
    </React.Fragment>
  ));
}

// "+" acts on this conversation: files added here join the library and this
// conversation's scope; study tools, the mode and the model, each in a side menu
// (one long list mixed them all); clearing it. Adding to the library alone is in
// DOCUMENTS, choosing among existing documents in the scope bar.
// The three answer modes: the tutor by default
export const ANSWER_MODES = [
  { id: "tutor", icon: GraduationCap, label: () => t("Tutor"),
    hint: () => t("Your course first, then a short general explanation, kept apart") },
  { id: "rag", icon: Database, label: () => t("Course only"), hint: () => t("Only what your documents say, with the page cited") },
  { id: "direct", icon: Cpu, label: () => t("Direct"), hint: () => t("General knowledge, no documents") },
];

// A row of "+" that opens a side menu (study tools, mode, model)
function SubRow({ id, open, onOpen, onHover, icon, label, hint }) {
  return (
    <button className={`menu-item menu-item--sub${open === id ? " menu-item--open" : ""}`} role="menuitem"
            data-sub={id} aria-haspopup="menu" aria-expanded={open === id}
            onMouseEnter={onHover} onClick={(e) => onOpen(open === id ? null : id, e.detail === 0)}>
      {React.createElement(icon, { size: 14 })}
      <span className="menu-text">{label}<small>{hint}</small></span>
      <ChevronRight size={14} className="menu-chevron flip-rtl" />
    </button>
  );
}

export default function InputBar({ onSend, mode, onModeChange, onClear, onImportHere, onStudy, onManageSkills,
                                   skills = DEFAULT_SKILLS, scoped = false, disabled, onStop = null, fileCount,
                                   local = false, model = null, onModelChange = null }) {
  const t = useT();
  const current = ANSWER_MODES.find(m => m.id === mode) || ANSWER_MODES[0];
  const [value, setValue]               = useState("");
  const [menuOpen, setMenuOpen]         = useState(false);
  const [sub, setSub]                   = useState(null);     // side menu of "+": "tools" | "mode" | "model"
  const [modesOpen, setModesOpen]       = useState(false);
  const [uploadMsg, setUploadMsg]       = useState(null);
  const [recording, setRecording]       = useState(false);
  const [transcribing, setTranscribing] = useState(false);

  const textareaRef  = useRef(null);
  const menuRef      = useRef(null);
  const mainRef      = useRef(null);
  const subRef       = useRef(null);
  const focusSub     = useRef(false);   // the side menu was opened from the keyboard: its first item gets the focus
  const modesRef     = useRef(null);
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
      if (modesRef.current && !modesRef.current.contains(e.target)) setModesOpen(false);
    };
    document.addEventListener("mousedown", handler);
    return () => document.removeEventListener("mousedown", handler);
  }, []);

  const [tool, setTool] = useState(null);     // skill waiting for its topic or text
  // Tutor mode, "is this in my course?": the question typed next gets a yes (with the pages) or a no
  const [lookup, setLookup] = useState(false);
  useEffect(() => { if (mode !== "tutor") setLookup(false); }, [mode]);
  const topic = value.trim();
  // Something must be typed after these skills, even with documents chosen
  const needsText = tool?.input_mode === "text" || tool?.input_mode === "notions";
  const ready = tool ? (Boolean(topic) || (scoped && !needsText)) && !disabled : Boolean(topic) && !disabled;
  const activeSkills = skills.filter(s => s.active);

  useEffect(() => {
    if (!menuOpen) setSub(null);
  }, [menuOpen]);

  useEffect(() => {
    if (sub && focusSub.current) {
      focusSub.current = false;
      subRef.current?.querySelector("button:not([disabled])")?.focus();
    }
  }, [sub]);

  // Arrow keys move between the items of a menu; the side menus open towards the reading direction
  const rtl = () => document.documentElement.dir === "rtl";
  const moveFocus = (e, panel) => {
    if (e.key !== "ArrowDown" && e.key !== "ArrowUp") return false;
    e.preventDefault();
    const items = [...(panel?.querySelectorAll("button:not([disabled])") || [])];
    const at = items.indexOf(document.activeElement);
    const next = e.key === "ArrowDown" ? (at + 1) % items.length : (at - 1 + items.length) % items.length;
    items[next]?.focus();
    return true;
  };
  const openSub = (id, fromKeyboard = false) => { focusSub.current = fromKeyboard; setSub(id); };
  const backToMain = () => {
    const opened = sub;
    setSub(null);
    mainRef.current?.querySelector(`[data-sub="${opened}"]`)?.focus();
  };
  const mainKeys = (e) => {
    if (moveFocus(e, mainRef.current)) return;
    const trigger = e.target.closest?.("[data-sub]");
    if (trigger && e.key === (rtl() ? "ArrowLeft" : "ArrowRight")) { e.preventDefault(); openSub(trigger.dataset.sub, true); }
    if (e.key === "Escape") { e.preventDefault(); setMenuOpen(false); }
  };
  const subKeys = (e) => {
    if (moveFocus(e, subRef.current)) return;
    if (e.key === "Escape" || e.key === (rtl() ? "ArrowRight" : "ArrowLeft")) { e.preventDefault(); backToMain(); }
  };
  // With a mouse, pointing at a row opens its side menu, and pointing at another row closes it
  const canHover = () => typeof window !== "undefined" && window.matchMedia?.("(hover: hover)").matches;
  const hoverSub = (id) => () => { if (canHover()) setSub(id); };

  const pickTool = (skill) => {
    setTool(skill);
    setMenuOpen(false);
    textareaRef.current?.focus();
  };

  // "@" at the start of an empty box: the list of active skills
  const [active, setActive] = useState(0);
  const [listClosed, setListClosed] = useState(false);
  const mention = onStudy && !tool && !listClosed ? MENTION_RE.exec(value) : null;
  const matched = mention ? matchingSkills(activeSkills, mention[1]) : [];
  // Listed as shown: Study first, then My skills (arrow keys follow this order)
  const choices = [...matched.filter(s => s.builtin), ...matched.filter(s => !s.builtin)];

  const chooseFromList = (skill) => {
    setTool(skill);
    setValue("");
    textareaRef.current?.focus();
  };

  const changeText = (text) => {
    setListClosed(false);
    setActive(0);
    const typed = onStudy && !tool && TYPED_RE.exec(text);
    const found = typed && skillNamed(activeSkills, typed[1]);
    if (found) { setTool(found); setValue(text.slice(typed[0].length)); return; }
    setValue(text);
  };

  const submit = () => {
    if (disabled) return;
    if (tool) {
      if (!topic && (needsText || !scoped)) {
        setUploadMsg({ type: "err", text: tool.input_mode === "notions" ? t("Type the notions to compare, e.g. trigger vs procedure")
          : needsText ? t("Type or paste the text for {name} to work on", { name: skillName(tool) })
          : t("Type a topic, or choose the documents of this conversation (Searching in)") });
        setTimeout(() => setUploadMsg(null), 4000);
        return;
      }
      onStudy(tool, topic || null);
      setTool(null);
      setValue("");
      return;
    }
    if (!topic) return;
    if (lookup) {
      onSend(topic, null, { inCourse: true });
      setLookup(false);
    } else {
      onSend(topic);
    }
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
      if (e.key === "Enter" || e.key === "Tab") { e.preventDefault(); chooseFromList(choices[Math.min(active, choices.length - 1)]); return; }
      if (e.key === "Escape") { e.preventDefault(); setListClosed(true); return; }
    }
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); submit(); }
    if (e.key === "Backspace" && tool && !value) setTool(null);
    if (e.key === "Backspace" && lookup && !value) setLookup(false);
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
          setUploadMsg({ type: "err", text: t("Recording too short or empty") });
          setTimeout(() => setUploadMsg(null), 4000);
          return;
        }
        
        setTranscribing(true);
        try {
          const result = await api.transcribe(blob);
          if (result.text) setValue(prev => (prev + " " + result.text).trim());
        } catch (err) {
          setUploadMsg({ type: "err", text: t("Transcription error: {error}", { error: err.message }) });
          setTimeout(() => setUploadMsg(null), 4000);
        } finally {
          setTranscribing(false);
        }
      };
      mr.start();
      setRecording(true);
    } catch (err) {
      setUploadMsg({ type: "err", text: t("Microphone access denied") });
      setTimeout(() => setUploadMsg(null), 4000);
    }
  };

  const stopRecording = () => { mediaRecRef.current?.stop(); setRecording(false); };
  const toggleMic = () => { if (recording) stopRecording(); else startRecording(); };

  return (
    <div className="inputbar-shell">
      <input ref={fileInputRef} type="file" multiple accept=".pdf,.docx,.pptx,.txt,.md" style={{ display: "none" }} onChange={handleImport} />

      {uploadMsg && <div className={`upload-msg upload-msg--${uploadMsg.type}`}>{uploadMsg.text}</div>}
      {transcribing && <div className="upload-msg upload-msg--ok">{t("Transcribing audio…")}</div>}

      <div className="os-composer inputbar">
        {choices.length > 0 && (
          <div className="mention-list" role="listbox" aria-label={t("Skills")}>
            <div className="menu-section-label">{t("Skills")}<small className="menu-section-hint">{t("Then type a topic, or nothing for this conversation's documents")}</small></div>
            <SkillOptions skills={choices} role="option" isActive={(s, i) => i === active} onPick={chooseFromList} onHover={setActive} />
          </div>
        )}
        <div className="menu-wrap" ref={menuRef}>
          <button className={`icon-btn ${menuOpen ? "active" : ""}`} onClick={() => setMenuOpen(v => !v)} title={t("More options")}>
            {menuOpen ? <X size={16} /> : <Plus size={16} />}
          </button>
          {menuOpen && (
            <div className={`floating-menu floating-menu--main${sub ? " floating-menu--behind" : ""}`} role="menu"
                 aria-label={t("More options")} ref={mainRef} onKeyDown={mainKeys}>
              <button className="menu-item" role="menuitem" onMouseEnter={hoverSub(null)} onClick={() => fileInputRef.current?.click()}>
                <Upload size={14} />
                <span className="menu-text">{t("Add files to this conversation")}<small>{t("Also kept in your documents")}</small></span>
              </button>
              {mode === "tutor" && (
                <button className={`menu-item ${lookup ? "menu-item--active" : ""}`} role="menuitem" onMouseEnter={hoverSub(null)}
                        onClick={() => { setLookup(true); setTool(null); setMenuOpen(false); textareaRef.current?.focus(); }}>
                  <BookCheck size={14} />
                  <span className="menu-text">{t("Is this in my course?")}<small>{t("Yes or no, with the pages")}</small></span>
                </button>
              )}
              <div className="menu-divider" />
              {onStudy && (
                <SubRow id="tools" open={sub} onOpen={openSub} onHover={hoverSub("tools")} icon={Sparkles}
                        label={t("Study tools")} hint={tool ? skillName(tool) : t("Quiz, revision sheet, flashcards…")} />
              )}
              <SubRow id="mode" open={sub} onOpen={openSub} onHover={hoverSub("mode")} icon={current.icon}
                      label={t("Mode")} hint={current.label()} />
              {onModelChange && !local && (
                <SubRow id="model" open={sub} onOpen={openSub} onHover={hoverSub("model")} icon={Cpu}
                        label={t("Model")} hint={model?.name || t("Automatic")} />
              )}
              <div className="menu-divider" />
              <button className="menu-item menu-item--danger" role="menuitem" onMouseEnter={hoverSub(null)}
                      onClick={() => { onClear(); setMenuOpen(false); }}><Trash2 size={14} />{t("Clear conversation")}</button>
            </div>
          )}
          {menuOpen && sub && (
            <div className={`floating-menu floating-menu--sub floating-menu--sub-${sub}`} role="menu" ref={subRef} onKeyDown={subKeys}
                 aria-label={sub === "tools" ? t("Study tools") : sub === "mode" ? t("Mode") : t("Model")}>
              <button className="menu-back" onClick={backToMain}>
                <ChevronLeft size={14} className="flip-rtl" />{t("Back")}
              </button>
              {sub === "tools" && (
                <>
                  <div className="menu-section-label">{t("Study tools")}<small className="menu-section-hint">{t("Then type a topic, or nothing for this conversation's documents")}</small></div>
                  <SkillOptions skills={activeSkills} isActive={(s) => tool?.id === s.id} onPick={pickTool} />
                  {onManageSkills && (
                    <button className="menu-item menu-item--quiet" onClick={() => { setMenuOpen(false); onManageSkills(); }}>
                      <Settings2 size={14} />{t("Manage skills…")}
                    </button>
                  )}
                </>
              )}
              {sub === "mode" && (
                <>
                  <div className="menu-section-label">{t("Mode")}</div>
                  {ANSWER_MODES.map(m => (
                    <button key={m.id} role="menuitemradio" aria-checked={mode === m.id}
                            className={`menu-item ${mode === m.id ? "menu-item--active" : ""}`}
                            onClick={() => { onModeChange(m.id); setMenuOpen(false); }}>
                      {React.createElement(m.icon, { size: 14 })}
                      <span className="menu-text">{m.label()}<small>{m.hint()}</small></span>
                      {mode === m.id && <span className="menu-check">✓</span>}
                    </button>
                  ))}
                </>
              )}
              {sub === "model" && (
                <ModelMenuItems current={model} onChoose={(choice) => { onModelChange(choice); setMenuOpen(false); }} />
              )}
            </div>
          )}
        </div>

        <div className="mode-wrap" ref={modesRef}>
          <button
            className={`os-mode mode-pill mode-pill--${current.id}`}
            onClick={() => setModesOpen(v => !v)}
            aria-haspopup="menu"
            aria-expanded={modesOpen}
            title={`${current.label()}: ${current.hint()}`}
          >
            {current.label()}
            <ChevronDown size={10} />
          </button>
          {modesOpen && (
            <div className="floating-menu mode-menu" role="menu" aria-label={t("Mode")}
                 onKeyDown={(e) => { if (e.key === "Escape") setModesOpen(false); }}>
              {ANSWER_MODES.map(m => (
                <button key={m.id} role="menuitemradio" aria-checked={mode === m.id}
                        className={`menu-item ${mode === m.id ? "menu-item--active" : ""}`}
                        onClick={() => { onModeChange(m.id); setModesOpen(false); }}>
                  {React.createElement(m.icon, { size: 14 })}
                  <span className="menu-text">{m.label()}<small>{m.hint()}</small></span>
                  {mode === m.id && <span className="menu-check">✓</span>}
                </button>
              ))}
            </div>
          )}
        </div>

        {model && !local && onModelChange && (
          <span className="study-tag model-tag" title={t("Tried first in this conversation: {model} ({provider})", model)}>
            <Cpu size={12} />
            {model.name}
            <button className="study-tag-x" onClick={() => onModelChange(null)} title={t("Back to Automatic")}><X size={11} /></button>
          </span>
        )}

        {lookup && !tool && (
          <span className="study-tag" data-testid="lookup-tag">
            <BookCheck size={12} />
            {t("Is this in my course?")}
            <button className="study-tag-x" onClick={() => setLookup(false)} title={t("Cancel")}><X size={11} /></button>
          </span>
        )}

        {tool && (
          <span className="study-tag" data-testid="study-tag">
            {React.createElement(iconOf(tool), { size: 12 })}
            {skillName(tool)}
            <button className="study-tag-x" onClick={() => setTool(null)} title={t("Cancel")}><X size={11} /></button>
          </span>
        )}

        <textarea
          ref={textareaRef}
          className="input-textarea"
          dir="auto"
          rows={1}
          placeholder={recording ? t("Recording… click the mic to stop") : transcribing ? t("Transcribing…")
            : tool?.input_mode === "notions" ? t("Notions to compare, e.g. trigger vs procedure")
            : needsText ? t("Type or paste the text to work on")
            : tool ? (scoped ? t("Topic (optional): leave empty for this conversation's documents") : t("Topic"))
            : lookup ? t("The question to look for in your course")
            : mode === "tutor" ? t("Ask about your course or give an exercise, or type @ for study tools")
            : mode === "rag" ? t("Ask anything about your documents, or type @ for study tools") : t("Ask the AI directly…")}
          value={value}
          onChange={(e) => changeText(e.target.value)}
          onKeyDown={handleKey}
          disabled={disabled || transcribing}
        />

        {onStop ? (
          // An answer is being written: the same place stops it
          <button className="os-send send-btn send-btn--stop" onClick={onStop} title={t("Stop the answer")} aria-label={t("Stop the answer")}>
            <Square />
          </button>
        ) : (
          <button className={`os-send send-btn ${ready ? "os-send--ready send-btn--ready" : ""}`} onClick={submit} disabled={disabled || (!tool && !topic)}
                  title={tool ? t("Run {name} (Enter)", { name: skillName(tool) }) : t("Send (Enter)")}>
            <Send className="flip-rtl" />
          </button>
        )}

        <button
          className={`mic-btn ${recording ? "mic-btn--recording" : ""} ${transcribing ? "mic-btn--transcribing" : ""}`}
          onClick={toggleMic}
          disabled={disabled || transcribing}
          title={recording ? t("Stop recording") : t("Start voice input")}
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

      <p className="os-composer-hint inputbar-hint">
        {mode === "tutor" ? t("Your course first ({n} documents, with the page), then a general explanation if needed, kept apart", { n: fileCount })
          : mode === "rag" ? t("Answers from {n} documents, with the page cited", { n: fileCount }) : t("Direct mode: no documents, no sources")}
        {local && <>{" · "}<span className="inputbar-local" title={t("Local mode: answers written on this computer")}>{t("on this computer")}</span></>}
        {" · "}{t("Enter to send, Shift+Enter for a new line")}
      </p>

      <style>{`
        .inputbar-shell { width: 100%; display: flex; flex-direction: column; gap: 10px; }
        .inputbar-local { color: var(--teal-strong); font-weight: 600; }
        .upload-msg { padding: 8px 14px; border-radius: 8px; font-size: 13px; font-weight: 500; }
        .upload-msg--ok  { background: var(--success-soft);  border: 1px solid var(--success-line);  color: var(--green); }
        .upload-msg--err { background: var(--danger-soft);  border: 1px solid var(--danger-line);  color: var(--red); }
        .inputbar { align-items: flex-end; gap: var(--space-1); }
        .menu-wrap { position: relative; flex-shrink: 0; }
        .icon-btn { width: 40px; height: 40px; display: flex; align-items: center; justify-content: center; border-radius: 14px; border: 0; background: transparent; color: var(--ink-3); transition: background-color var(--dur-2) var(--ease-out), color var(--dur-2) var(--ease-out); cursor: pointer; }
        .icon-btn:hover, .icon-btn.active { color: var(--teal-strong); background: var(--teal-soft); }
        .floating-menu { position: absolute; bottom: calc(100% + 10px); inset-inline-start: 0; width: 270px; max-height: min(70vh, 560px); overflow-y: auto; background: var(--surface); border: 1px solid var(--border-hi); border-radius: 12px; padding: 6px; box-shadow: 0 8px 32px var(--shadow-tint); z-index: 100; animation: menuIn 0.18s cubic-bezier(0.16,1,0.3,1) both; }
        @keyframes menuIn { from { opacity:0; transform: translateY(8px) scale(0.97); } to { opacity:1; transform: translateY(0) scale(1); } }
        .menu-section-label { font-size: 10px; font-weight: 600; text-transform: uppercase; letter-spacing: 0.08em; color: var(--text-3); padding: 4px 8px 6px; }
        .menu-divider { height: 1px; background: var(--border); margin: 4px 0; }
        .menu-item { display: flex; align-items: center; gap: 10px; width: 100%; padding: 9px 10px; border-radius: 8px; border: none; background: none; font-family: var(--font-body); font-size: 13.5px; color: var(--text-2); text-align: start; transition: all 0.12s; cursor: pointer; }
        .menu-item svg { flex-shrink: 0; }
        .menu-item:hover { background: var(--surface-2); color: var(--text); }
        .menu-section-hint { display: block; font-size: 10.5px; font-weight: 400; text-transform: none; letter-spacing: 0; color: var(--text-3); margin-top: 2px; }
        .menu-text { display: flex; flex-direction: column; gap: 1px; }
        .menu-text small { font-size: 10.5px; color: var(--text-3); }
        .menu-item--active { color: var(--accent-2); }
        .menu-item--active:hover { background: var(--teal-tint); }
        .menu-item--danger:hover { background: var(--danger-soft); color: var(--red); }
        .menu-check { margin-inline-start: auto; font-size: 12px; color: var(--accent-2); }
        .mode-pill { flex-shrink: 0; align-self: flex-end; margin: 0 var(--space-1) 7px; transition: filter var(--dur-2) var(--ease-out); }
        .mode-wrap { position: relative; flex-shrink: 0; align-self: flex-end; }
        .mode-menu { width: 300px; }
        .mode-pill--rag { color: var(--ink); background: var(--canvas-tint); }
        .mode-pill--rag::before { background: var(--ink); }
        .mode-pill--direct { color: var(--blue); background: var(--blue-soft); }
        .mode-pill--direct::before { background: var(--blue); }
        .mode-pill:hover { filter: brightness(0.97); }
        .inputbar { position: relative; }
        .mention-list { position: absolute; bottom: calc(100% + 8px); inset-inline-start: 0; width: 300px; background: var(--surface); border: 1px solid var(--border-hi); border-radius: 12px; padding: 6px; box-shadow: 0 8px 32px var(--shadow-tint); z-index: 100; animation: menuIn 0.18s cubic-bezier(0.16,1,0.3,1) both; }
        .menu-section-label--sub { padding-top: 6px; padding-bottom: 2px; }
        .menu-item--quiet { font-size: 12.5px; color: var(--text-3); }
        .floating-menu, .mention-list { max-height: min(70vh, 520px); overflow-y: auto; }
        /* "+": a short menu, and each group in its own menu at its side */
        .floating-menu--main { width: 250px; }
        .floating-menu--sub { inset-inline-start: calc(250px + 8px); width: 290px; }
        .menu-item--sub .menu-chevron { margin-inline-start: auto; color: var(--text-3); }
        .menu-item--open { background: var(--surface-2); color: var(--text); }
        .menu-item--open .menu-chevron { color: var(--teal-strong); }
        .menu-text small { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; max-width: 170px; }
        .menu-back { display: none; align-items: center; gap: 6px; width: 100%; padding: 8px 10px; border: 0; border-radius: 8px; background: none; font-size: 12.5px; font-weight: 600; color: var(--text-2); text-align: start; }
        .menu-back:hover { background: var(--surface-2); color: var(--text); }
        /* A narrow screen: the side menu takes the place of the menu, with a way back */
        @media (max-width: 640px) {
          .floating-menu--sub { inset-inline-start: 0; width: min(300px, calc(100vw - 32px)); }
          .floating-menu--behind { visibility: hidden; }
          .menu-back { display: flex; }
        }
        .mention-item--active { background: var(--surface-2); color: var(--text); }
        .study-tag { display: inline-flex; align-items: center; gap: 5px; flex-shrink: 0; align-self: flex-end; margin-bottom: 7px; height: 26px; padding: 0 4px 0 9px; border-radius: var(--radius-full); background: var(--teal-soft); color: var(--teal-strong); font-size: 12px; font-weight: 600; }
        .study-tag-x { display: inline-flex; align-items: center; justify-content: center; width: 18px; height: 18px; border-radius: 5px; border: none; background: transparent; color: var(--teal-strong); cursor: pointer; }
        .study-tag-x:hover { background: var(--teal-glow); }
        .os-composer .input-textarea { height: auto; min-height: 40px; max-height: 160px; overflow-y: auto; }
        /* The bar shows the focus around itself: no second frame around the text */
        .os-composer .input-textarea:focus, .os-composer .input-textarea:focus-visible { outline: none; box-shadow: none; }
        .input-textarea::placeholder { color: var(--text-3); }
        .input-textarea:disabled { opacity: 0.5; cursor: not-allowed; }
        .send-btn:disabled { cursor: not-allowed; }
        .send-btn--stop { background: var(--grad-ink); color: var(--on-ink); cursor: pointer; }
        .send-btn--stop svg { width: 12px; height: 12px; fill: currentColor; }
        .mic-btn { width: 40px; height: 40px; display: flex; align-items: center; justify-content: center; border-radius: 14px; border: 1px solid transparent; background: transparent; color: var(--ink-3); flex-shrink: 0; transition: background-color var(--dur-2) var(--ease-out), color var(--dur-2) var(--ease-out); cursor: pointer; }
        .mic-btn:hover { color: var(--teal-strong); background: var(--teal-soft); }
        .mic-btn--recording, .mic-btn--recording:hover { background: var(--danger-soft); border-color: var(--danger); color: var(--danger); animation: micPulse 1s ease-in-out infinite; }
        .mic-btn--transcribing { opacity: 0.6; cursor: not-allowed; }
        @keyframes micPulse { 0%,100% { box-shadow: 0 0 0 0 var(--danger-line); } 50% { box-shadow: 0 0 0 8px transparent; } }
        .inputbar-hint { margin: 0; }
        @keyframes spin { to { transform: rotate(360deg); } }
      `}</style>
    </div>
  );
}
