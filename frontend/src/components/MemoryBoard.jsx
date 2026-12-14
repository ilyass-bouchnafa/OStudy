import React, { useState } from "react";
import { GraduationCap, Plus, SlidersHorizontal, UserRound } from "lucide-react";
import { api } from "../api";
import { t, useT } from "../i18n";
import MemoryNote from "./MemoryNote";
import { Notice } from "./States";

// What is known about the student, in plain sentences, open from the start: what the AI deduced and
// what they wrote themself, in three parts. Each sentence can be confirmed, changed or forgotten,
// and each part takes one more.
const PARTS = [
  { id: "explanation", holds: ["explanation", "format"], icon: SlidersHorizontal, label: () => t("How you like to learn"),
    example: () => t("For example: start with an example, then the rule") },
  { id: "difficulty", holds: ["level", "difficulty"], icon: GraduationCap, label: () => t("Your level and your difficulties"),
    example: () => t("For example: I mix up Dijkstra and Bellman-Ford") },
  { id: "about", holds: ["about"], icon: UserRound, label: () => t("Good to know"),
    example: () => t("For example: my operations research exam is on 20 January") },
];
const MAX_CHARS = 200;                                  // src/student_memory.py

function Part({ part, notes, act, onOpenThread }) {
  const t = useT();
  const [draft, setDraft] = useState(null);             // null: no sentence being written
  const save = async (e) => {
    e.preventDefault();
    if (await act(() => api.addNote(part.id, draft))) setDraft(null);       // refused: what was written stays
  };
  return (
    <section className="lp-sheet" data-testid={`board-${part.id}`}>
      <header className="lp-sheet-head">
        {React.createElement(part.icon, { size: 16, "aria-hidden": true })}
        <div><h4>{part.label()}</h4></div>
        {draft === null && (
          <button className="lp-link lp-add" onClick={() => setDraft("")}><Plus size={13} aria-hidden="true" /> {t("Add")}</button>
        )}
      </header>
      {notes.length > 0 && (
        <ul className="lp-notes">{notes.map(n => <MemoryNote key={n.id} note={n} act={act} onOpenThread={onOpenThread} />)}</ul>
      )}
      {!notes.length && draft === null && <p className="st-note">{t("Nothing yet.")} {part.example()}</p>}
      {draft !== null && (
        <form className="lp-note-edit" onSubmit={save}>
          <textarea className="st-input" dir="auto" rows={2} maxLength={MAX_CHARS} value={draft} autoFocus aria-label={part.label()}
                    placeholder={part.example()} onChange={(e) => setDraft(e.target.value)} />
          <button className="st-btn" type="submit" disabled={!draft.trim()}>{t("Save")}</button>
          <button className="lp-link" type="button" onClick={() => setDraft(null)}>{t("Cancel")}</button>
        </form>
      )}
    </section>
  );
}

export default function MemoryBoard({ memory, act, error, onOpenThread }) {
  const t = useT();
  const waiting = memory.notes.filter(n => !n.confirmed).length;
  return (
    <section className="lp-board" aria-label={t("What OStudy knows about you")} data-testid="memory-board">
      {error && <Notice tone="danger" title={t("Your change could not be saved")}>{error}</Notice>}
      {memory.reader && !memory.reader.receives && (
        <Notice tone="warning" compact title={t("Not used for now")}>
          {t("{provider} answers first and does not receive these sentences: its terms do not say that it never trains on your data. To have them used, put Groq or a model on this computer first in the order of the models.",
             { provider: memory.reader.provider })}
        </Notice>
      )}
      <div className="lp-board-parts">
        {PARTS.map(part => (
          <Part key={part.id} part={part} act={act} onOpenThread={onOpenThread} notes={memory.notes.filter(n => part.holds.includes(n.category))} />
        ))}
      </div>
      {waiting > 0 && <p className="st-note"><b>{t("{n} deductions to check.", { n: waiting })}</b></p>}
      <p className="st-note">
        {t("The tutor uses the sentences you add, edit or confirm. A deduction you have not confirmed changes nothing.")}
      </p>
    </section>
  );
}
