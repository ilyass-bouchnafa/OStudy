import React, { useEffect, useState } from "react";
import { CircleAlert, Loader2, Pencil, Play, Plus, Trash2, X } from "lucide-react";
import { api } from "../api";
import { iconOf, skillDescription, skillName } from "../skills";
import { rich, t, useT } from "../i18n";
import MessageBubble from "./MessageBubble";

// Library of skills. Active ones are offered after "@" and in "+"; the others
// wait under "Available". Built-in skills can only be removed from the active
// list; the user's own skills are also edited and deleted here.

const EMPTY = { name: "", description: "", instructions: "", input_mode: "topic", length: "medium" };
const INSTRUCTIONS_MAX = 2000;
const LENGTHS = () => [["short", t("Short")], ["medium", t("Medium")], ["long", t("Long")]];

function SkillRow({ skill, busy, onToggle, onEdit, onDelete }) {
  const t = useT();
  const Icon = iconOf(skill);
  return (
    <div className="sk-row">
      <span className="sk-icon"><Icon size={15} /></span>
      <span className="sk-text">
        <span className="sk-name">{skillName(skill)} <span className="sk-handle">@{skill.handle}</span></span>
        {skillDescription(skill) && <span className="sk-desc">{skillDescription(skill)}</span>}
      </span>
      <span className={`sk-badge${skill.builtin ? "" : " sk-badge--mine"}`}>{skill.builtin ? t("Built-in") : t("Mine")}</span>
      {!skill.builtin && (
        <>
          <button className="sk-icon-btn" onClick={() => onEdit(skill)} title={t("Edit")} disabled={busy}><Pencil size={13} /></button>
          <button className="sk-icon-btn sk-icon-btn--danger" onClick={() => onDelete(skill)} title={t("Delete")} disabled={busy}>
            <Trash2 size={13} />
          </button>
        </>
      )}
      <button className={`sk-btn${skill.active ? "" : " sk-btn--primary"}`} onClick={() => onToggle(skill)} disabled={busy}>
        {skill.active ? t("Remove") : t("Add")}
      </button>
    </div>
  );
}

function SkillEditor({ initial, threadId, onSaved, onCancel }) {
  const t = useT();
  const [draft, setDraft] = useState({ ...EMPTY, ...initial });
  const [error, setError] = useState(null);
  const [saving, setSaving] = useState(false);
  const [tryInput, setTryInput] = useState("");
  const [trying, setTrying] = useState(false);
  const [preview, setPreview] = useState(null);
  const set = (field) => (e) => setDraft(d => ({ ...d, [field]: e.target.value }));
  const fields = { name: draft.name, description: draft.description, instructions: draft.instructions,
                   input_mode: draft.input_mode, length: draft.length };

  const save = async () => {
    setSaving(true);
    setError(null);
    try {
      onSaved(initial.id ? await api.updateSkill(initial.id, fields) : await api.createSkill(fields));
    } catch (err) {
      setError(err.message);
    } finally {
      setSaving(false);
    }
  };

  const tryIt = async () => {
    setTrying(true);
    setError(null);
    setPreview(null);
    try {
      const result = await api.trySkill(fields, threadId, tryInput.trim());
      setPreview({ id: "preview", role: "assistant", mode: "study", content: result.answer, sources: result.sources,
                   study: result.study, scope: result.scope });
    } catch (err) {
      setError(err.message);
    } finally {
      setTrying(false);
    }
  };

  const text = draft.input_mode === "text";
  return (
    <div className="sk-editor">
      <h3>{initial.id ? t("Edit the skill") : t("New skill")}</h3>
      <label className="sk-label">{t("Name")}
        <input className="sk-input" value={draft.name} onChange={set("name")} maxLength={40} autoFocus />
      </label>
      <label className="sk-label">{t("Description")} <small>{t("(optional, shown in the list)")}</small>
        <input className="sk-input" value={draft.description} onChange={set("description")} maxLength={120} />
      </label>
      <label className="sk-label">{t("Instructions")}
        <textarea className="sk-input sk-textarea" value={draft.instructions} onChange={set("instructions")}
                  maxLength={INSTRUCTIONS_MAX} rows={6}
                  placeholder={t("What to write from the documents: its form, its parts, its tone…")} />
        <small className="sk-count">{draft.instructions.length} / {INSTRUCTIONS_MAX}</small>
      </label>
      <p className="sk-note">
        {t("Whatever the instructions say, the skill writes only from your documents and cites the page of each sentence or bullet; a result without any citation is not kept.")}
      </p>
      <fieldset className="sk-choice">
        <legend>{t("What is typed after its tag")}</legend>
        <label><input type="radio" checked={!text} onChange={() => setDraft(d => ({ ...d, input_mode: "topic" }))} />
          {t("A topic to look for (or nothing: the documents of the conversation)")}</label>
        <label><input type="radio" checked={text} onChange={() => setDraft(d => ({ ...d, input_mode: "text" }))} />
          {t("A text to work on (pasted or typed)")}</label>
      </fieldset>
      <fieldset className="sk-choice sk-choice--row">
        <legend>{t("Length")}</legend>
        {LENGTHS().map(([value, label]) => (
          <label key={value}>
            <input type="radio" checked={draft.length === value} onChange={() => setDraft(d => ({ ...d, length: value }))} />
            {label}
          </label>
        ))}
      </fieldset>

      <div className="sk-try">
        <span className="sk-label">{t("Try it in this conversation")} <small>{t("(nothing is saved)")}</small></span>
        <div className="sk-try-row">
          <input className="sk-input" value={tryInput} onChange={(e) => setTryInput(e.target.value)}
                 placeholder={text ? t("Text to work on") : t("Topic (optional)")} />
          <button className="sk-btn" onClick={tryIt} disabled={trying || saving}>
            {trying ? <Loader2 size={13} className="sk-spin" /> : <Play size={13} className="flip-rtl" />} {t("Try")}
          </button>
        </div>
        {preview && <div className="sk-preview"><MessageBubble message={preview} /></div>}
      </div>

      {error && <p className="sk-error"><CircleAlert size={12} /> {error}</p>}
      <div className="sk-actions">
        <button className="sk-btn" onClick={onCancel} disabled={saving}>{t("Cancel")}</button>
        <button className="sk-btn sk-btn--primary" onClick={save} disabled={saving || !draft.name.trim() || !draft.instructions.trim()}>
          {saving ? t("Saving…") : t("Save")}
        </button>
      </div>
    </div>
  );
}

export default function SkillsPanel({ skills, threadId, onChange, onReload, onClose }) {
  const t = useT();
  const [editing, setEditing] = useState(null);      // null | {} (new) | a skill
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  useEffect(() => { onReload?.(); }, [onReload]);
  useEffect(() => {
    const onKey = (e) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  const run = async (fn) => {
    setBusy(true);
    setError(null);
    try { await fn(); } catch (err) { setError(err.message); } finally { setBusy(false); }
  };
  const replace = (updated) => onChange(skills.map(s => (s.id === updated.id ? updated : s)));
  const toggle = (skill) => run(async () => replace(await api.setSkillActive(skill.id, !skill.active)));
  const remove = (skill) => {
    if (!window.confirm(t("Delete the skill \"{name}\"? This cannot be undone.", { name: skillName(skill) }))) return;
    run(async () => onChange(await api.deleteSkill(skill.id)));
  };
  const saved = (skill) => {
    onChange(skills.some(s => s.id === skill.id) ? skills.map(s => (s.id === skill.id ? skill : s)) : [...skills, skill]);
    setEditing(null);
  };

  const active = skills.filter(s => s.active);
  const available = skills.filter(s => !s.active);
  const rowProps = { busy, onToggle: toggle, onEdit: setEditing, onDelete: remove };

  return (
    <div className="sk-backdrop" onClick={onClose}>
      <div className="sk-panel" role="dialog" aria-modal="true" aria-labelledby="sk-title" onClick={(e) => e.stopPropagation()}>
        <div className="sk-header">
          <h2 id="sk-title">{t("Skills")}</h2>
          <button className="sk-icon-btn" onClick={onClose} title={t("Close")}><X size={16} /></button>
        </div>
        <div className="sk-body">
          {editing ? (
            <SkillEditor initial={editing} threadId={threadId} onSaved={saved} onCancel={() => setEditing(null)} />
          ) : (
            <>
              <p className="sk-note">
                {rich(t("Skills write from your documents and cite the page of everything they say. Active skills appear when you type {at} in the question box, or in {plus}."),
                      { at: <b>@</b>, plus: <b>+</b> })}
              </p>
              {error && <p className="sk-error"><CircleAlert size={12} /> {error}</p>}
              <section>
                <h3>{t("Active")}</h3>
                {active.length ? active.map(s => <SkillRow key={s.id} skill={s} {...rowProps} />)
                  : <p className="sk-note">{t("No active skill: add one below.")}</p>}
              </section>
              <section>
                <h3>{t("Available")}</h3>
                {available.length ? available.map(s => <SkillRow key={s.id} skill={s} {...rowProps} />)
                  : <p className="sk-note">{t("Removed skills wait here, ready to be added back.")}</p>}
              </section>
              <button className="sk-btn sk-btn--new" onClick={() => setEditing({})}><Plus size={14} /> {t("Create a skill")}</button>
            </>
          )}
        </div>
      </div>

      <style>{`
        .sk-backdrop { position: fixed; inset: 0; z-index: 50; background: var(--overlay); display: flex; justify-content: flex-end; }
        .sk-panel {
          width: min(560px, 100%); height: 100%; background: var(--surface); border-inline-start: 1px solid var(--border-hi);
          display: flex; flex-direction: column; box-shadow: -12px 0 32px var(--shadow-tint);
        }
        .sk-header { display: flex; align-items: center; justify-content: space-between; padding: 16px 20px; border-bottom: 1px solid var(--border); }
        .sk-header h2 { font-family: var(--font-display); font-size: 17px; font-weight: 600; }
        .sk-body { overflow-y: auto; padding: 12px 20px 32px; }
        .sk-body section { margin-top: 18px; }
        .sk-body h3 { font-size: 11px; font-weight: 600; letter-spacing: 0.06em; text-transform: uppercase; color: var(--text-2); margin-bottom: 8px; }
        .sk-note { font-size: 12.5px; color: var(--text-2); line-height: 1.5; margin-bottom: 8px; }
        .sk-error { display: flex; gap: 6px; align-items: flex-start; font-size: 12.5px; color: var(--red); margin: 8px 0; }
        .sk-row { display: flex; align-items: center; gap: 10px; padding: 9px 10px; border: 1px solid var(--border); border-radius: 10px; margin-bottom: 6px; }
        .sk-icon { color: var(--accent-2); display: inline-flex; flex-shrink: 0; }
        .sk-text { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 1px; }
        .sk-name { font-weight: 600; font-size: 13.5px; color: var(--text); }
        .sk-handle { font-weight: 400; font-size: 11.5px; color: var(--text-3); }
        .sk-desc { font-size: 12px; color: var(--text-2); }
        .sk-badge { font-size: 10.5px; color: var(--text-2); background: var(--surface-2); border-radius: 999px; padding: 2px 8px; flex-shrink: 0; }
        .sk-badge--mine { color: var(--accent-2); background: var(--accent-glow); }
        .sk-btn {
          display: inline-flex; align-items: center; justify-content: center; gap: 5px; min-width: 64px;
          border: 1px solid var(--border-hi); border-radius: 8px; padding: 6px 12px;
          background: var(--surface); color: var(--text); font: inherit; font-size: 12.5px; cursor: pointer; flex-shrink: 0;
        }
        .sk-btn:hover:not(:disabled) { border-color: var(--accent); color: var(--accent-2); }
        .sk-btn:disabled { opacity: 0.45; cursor: default; }
        .sk-btn--primary { background: var(--grad-ink); border-color: transparent; color: var(--on-ink); box-shadow: inset 0 1px 0 var(--sheen), var(--glow-ink); }
        .sk-btn--primary:hover:not(:disabled) { color: var(--on-ink); transform: translateY(-1px); box-shadow: inset 0 1px 0 var(--sheen), var(--shadow-md); }
        .sk-btn--new { margin-top: 18px; }
        .sk-icon-btn {
          display: inline-flex; align-items: center; justify-content: center; width: 26px; height: 26px;
          border-radius: 6px; border: none; background: none; color: var(--text-2); cursor: pointer; flex-shrink: 0;
        }
        .sk-icon-btn:hover:not(:disabled) { background: var(--surface-2); color: var(--accent-2); }
        .sk-icon-btn--danger:hover:not(:disabled) { color: var(--red); }
        .sk-editor { display: flex; flex-direction: column; gap: 12px; }
        .sk-label { display: flex; flex-direction: column; gap: 5px; font-size: 12.5px; font-weight: 600; color: var(--text); position: relative; }
        .sk-label small { font-weight: 400; color: var(--text-3); }
        .sk-input {
          border: 1px solid var(--border-hi); border-radius: 8px; padding: 7px 10px; font: inherit; font-size: 13px;
          font-weight: 400; background: var(--surface); color: var(--text); min-width: 0;
        }
        .sk-input:focus { outline: none; border-color: var(--accent); box-shadow: 0 0 0 3px var(--accent-glow); }
        .sk-textarea { resize: vertical; line-height: 1.5; }
        .sk-count { align-self: flex-end; font-weight: 400; }
        .sk-choice { border: none; display: flex; flex-direction: column; gap: 5px; font-size: 13px; color: var(--text-2); }
        .sk-choice legend { font-size: 12.5px; font-weight: 600; color: var(--text); margin-bottom: 4px; }
        .sk-choice label { display: flex; gap: 8px; align-items: center; cursor: pointer; }
        .sk-choice--row { flex-direction: row; flex-wrap: wrap; gap: 14px; }
        .sk-try { display: flex; flex-direction: column; gap: 6px; padding: 10px; border: 1px dashed var(--border-hi); border-radius: 10px; }
        .sk-try-row { display: flex; gap: 6px; }
        .sk-try-row .sk-input { flex: 1; }
        .sk-preview { margin-top: 6px; }
        .sk-actions { display: flex; justify-content: flex-end; gap: 8px; }
        .sk-spin { animation: skSpin 0.9s linear infinite; }
        @keyframes skSpin { to { transform: rotate(360deg); } }
      `}</style>
    </div>
  );
}
