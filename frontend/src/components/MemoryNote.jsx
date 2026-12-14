import React, { useState } from "react";
import { api } from "../api";
import { useI18n } from "../i18n";
import { day, NOTE_CATEGORIES } from "../learnerLabels";

// A sentence the AI wrote about how the student learns, with what it rests on; the student has the last word
export default function MemoryNote({ note, act, onOpenThread }) {
  const { t, lang } = useI18n();
  const [draft, setDraft] = useState(null);
  const threads = [...new Set(note.evidence.map(e => e.thread_id))];
  return (
    <li className="lp-note" data-testid={`note-${note.id}`}>
      <div className="lp-note-head">
        <span className="lp-note-category">{(NOTE_CATEGORIES[note.category] || NOTE_CATEGORIES.level)()}</span>
        <span className={`st-badge${note.confirmed ? "" : " st-badge--warn"}`}>
          {note.edited ? t("Your words") : note.confirmed ? t("Deduced, confirmed by you") : t("Deduced, to confirm")}
        </span>
        <span className="st-note">{day(note.updated_at, lang)}</span>
      </div>
      {draft === null ? <p dir="auto" className="lp-note-text">{note.text}</p> : (
        <form className="lp-note-edit" onSubmit={(e) => { e.preventDefault(); act(() => api.editNote(note.id, draft)); setDraft(null); }}>
          <textarea className="st-input" dir="auto" rows={2} maxLength={200} value={draft} aria-label={t("Edit")} autoFocus
                    onChange={(e) => setDraft(e.target.value)} />
          <button className="lp-link" type="submit" disabled={!draft.trim()}>{t("Save")}</button>
          <button className="lp-link" type="button" onClick={() => setDraft(null)}>{t("Cancel")}</button>
        </form>
      )}
      {draft === null && (
        <div className="lp-row-meta">
          {onOpenThread && threads.map((thread, i) => (
            <button key={thread} className="lp-link" onClick={() => onOpenThread(thread)}>
              {threads.length > 1 ? t("Evidence {n}", { n: i + 1 }) : t("See the evidence")}
            </button>
          ))}
          {note.evidence.length > 0 && <span className="st-note">{t("{n} traces", { n: note.evidence.length })}</span>}
          {!note.confirmed && <button className="lp-link" onClick={() => act(() => api.confirmNote(note.id))}>{t("That's right")}</button>}
          <button className="lp-link" onClick={() => setDraft(note.text)}>{t("Edit")}</button>
          <button className="lp-link" onClick={() => act(() => api.forgetNote(note.id))}>{t("Forget")}</button>
        </div>
      )}
    </li>
  );
}
