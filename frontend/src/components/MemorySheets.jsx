import React from "react";
import { CalendarDays, Compass, SlidersHorizontal, UserRound } from "lucide-react";
import { t, useT } from "../i18n";
import { answerLabel, QUESTIONS, TRACE_KINDS } from "../learnerLabels";
import MemoryNote from "./MemoryNote";

// The synthesis (L3): four sheets. Nothing is said here without its evidence in the layer before:
// "recent" and "knowledge" are counted by the code, "profile" and "preferences" sort the notes of
// the AI and the student's own answers.
export const SHEET_LABELS = {
  recent: { icon: CalendarDays, label: () => t("Recent"), hint: () => t("What you worked on these last weeks") },
  knowledge: { icon: Compass, label: () => t("Knowledge"), hint: () => t("What you know, from your answers") },
  profile: { icon: UserRound, label: () => t("Profile"), hint: () => t("Your level and what gives you trouble") },
  preferences: { icon: SlidersHorizontal, label: () => t("Preferences"), hint: () => t("How you like to learn") },
};

const PERIODS = { week: () => t("This week"), earlier: () => t("The three weeks before") };
const KNOWLEDGE = [["familiar", "mastered", () => t("Familiar")], ["practicing", "working", () => t("Practicing")],
                   ["unsure", "weak", () => t("Unsure")], ["met", "untried", () => t("Met, not tested yet")]];
const MET_SHOWN = 12;

function Sheet({ id, origin, children }) {
  const { icon: Icon, label, hint } = SHEET_LABELS[id];
  return (
    <section className="lp-sheet" data-testid={`sheet-${id}`}>
      <header className="lp-sheet-head">
        <Icon size={16} aria-hidden="true" />
        <div><h4>{label()}</h4><small>{hint()}</small></div>
        <span className="st-badge">{origin}</span>
      </header>
      {children}
    </section>
  );
}

const Notions = ({ list, state }) => (
  <ul className="lp-chips lp-sheet-chips">
    {list.map(n => (
      <li key={`${n.drive_id}-${n.notion}`} className={`lp-chip lp-chip--${state}`} title={n.document || undefined}>
        <span className={`lp-dot lp-dot--${state}`} aria-hidden="true" /><span dir="auto">{n.notion}</span>
      </li>
    ))}
  </ul>
);

export default function MemorySheets({ memory, act, onOpenThread }) {
  const t = useT();
  const notes = (...categories) => memory.notes.filter(n => categories.includes(n.category));
  const about = notes("level", "difficulty", "about");
  const form = notes("explanation", "format");
  const known = KNOWLEDGE.filter(([id]) => memory.knowledge[id].length);
  const list = (some) => some.length > 0 && (
    <ul className="lp-notes">{some.map(n => <MemoryNote key={n.id} note={n} act={act} onOpenThread={onOpenThread} />)}</ul>
  );
  return (
    <div className="lp-sheets" data-testid="layer-profile-body">
      <Sheet id="recent" origin={t("Computed")}>
        {!memory.recent.length && <p className="st-note">{t("Nothing in the last four weeks.")}</p>}
        {memory.recent.map(p => (
          <div key={p.period} className="lp-period">
            <b>{PERIODS[p.period]()}</b>
            <span className="st-note">{t("{n} traces", { n: p.traces })} · {t("{n} days of work", { n: p.days })}</span>
            <p className="lp-period-kinds">{Object.entries(p.kinds).map(([kind, n]) =>
              `${(TRACE_KINDS[kind] || TRACE_KINDS.question)()} × ${n}`).join(" · ")}</p>
            <Notions list={p.notions} state="untried" />
          </div>
        ))}
      </Sheet>
      <Sheet id="knowledge" origin={t("Computed")}>
        {!known.length && <p className="st-note">{t("No notion worked on yet.")}</p>}
        {known.map(([id, state, label]) => (
          <div key={id} className="lp-period">
            <b>{label()}</b>
            <Notions list={memory.knowledge[id].slice(0, id === "met" ? MET_SHOWN : undefined)} state={state} />
            {id === "met" && memory.knowledge.met.length > MET_SHOWN && (
              <span className="st-note">{t("and {n} more", { n: memory.knowledge.met.length - MET_SHOWN })}</span>
            )}
          </div>
        ))}
      </Sheet>
      <Sheet id="profile" origin={t("Written by the AI")}>
        {list(about) || <p className="st-note">{t("The AI has not noted your level or a difficulty yet.")}</p>}
      </Sheet>
      <Sheet id="preferences" origin={t("Your answers")}>
        {memory.profile.length > 0 && (
          <dl className="lp-answers">
            {memory.profile.filter(i => QUESTIONS[i.question]).map(i => (
              <div key={i.question}><dt>{QUESTIONS[i.question].title()}</dt><dd>{answerLabel(i.question, i.value)}</dd></div>
            ))}
          </dl>
        )}
        {list(form)}
        {!memory.profile.length && !form.length && <p className="st-note">{t("Answer the questions below: the tutor adapts to them.")}</p>}
      </Sheet>
    </div>
  );
}
