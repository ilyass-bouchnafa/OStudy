import React, { useCallback, useEffect, useState } from "react";
import { ArrowRight, BookOpen, Check, Download, GraduationCap, HelpCircle, Layers, Loader2, X } from "lucide-react";
import { api } from "../api";
import { t, useI18n, useT } from "../i18n";
import { Notice } from "./States";

// The welcome questionnaire (src/learner_store.py): six closed choices, each can be skipped.
// Labels are read when shown, in the language of the moment.
export const QUESTIONS = {
  age: { title: () => t("Your age"), choices: [
    ["under_15", () => t("Under 15")], ["15_17", () => t("15 to 17")], ["18_plus", () => t("18 or older")]] },
  level: { title: () => t("You study in…"), choices: [
    ["middle_school", () => t("Middle school")], ["high_school", () => t("High school")],
    ["undergraduate", () => t("University, years 1 to 3")],
    ["graduate_or_vocational", () => t("Master's and beyond, or vocational training")]] },
  goal: { title: () => t("Your goal"), choices: [
    ["exam_soon", () => t("An exam soon")], ["follow_course", () => t("Follow the course")],
    ["catch_up", () => t("Catch up on the basics")]] },
  stuck: { title: () => t("Stuck on an exercise, you prefer"), choices: [
    ["hint", () => t("A hint")], ["method", () => t("The method")], ["worked_example", () => t("A similar worked example")]] },
  length: { title: () => t("Length of answers"), choices: [
    ["short", () => t("Short")], ["balanced", () => t("Balanced")], ["detailed", () => t("Detailed, with examples")]] },
  language: { title: () => t("Course and question in two languages"), choices: [
    ["mine", () => t("My language")], ["course", () => t("The course's language")],
    ["mine_with_course_terms", () => t("My language, with the course's terms")]] },
};
export const QUESTION_IDS = Object.keys(QUESTIONS);

export const answerLabel = (question, value) =>
  (QUESTIONS[question]?.choices.find(([v]) => v === value)?.[1] || (() => value))();

// The questions still to ask, one at a time: a choice is saved at once, "Skip" moves on, "Skip all" ends.
export function ProfileQuestions({ pending, onFinished }) {
  const t = useT();
  const [index, setIndex] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const question = pending[index];

  const run = async (action, last = false) => {
    setBusy(true);
    try {
      await action();
      setError(null);
      if (last || index + 1 >= pending.length) onFinished();
      else setIndex(i => i + 1);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };
  if (!question) return null;
  const { title, choices } = QUESTIONS[question];
  return (
    <div className="lp-question os-rise" key={question}>
      <span className="lp-count">{t("Question {n} of {total}", { n: index + 1, total: pending.length })}</span>
      <h3 id={`lp-q-${question}`}>{title()}</h3>
      <div className="lp-choices" role="radiogroup" aria-labelledby={`lp-q-${question}`}>
        {choices.map(([value, label]) => (
          <button key={value} className="lp-choice" role="radio" aria-checked="false" disabled={busy}
                  onClick={() => run(() => api.answerProfile(question, value))}>
            {label()}
          </button>
        ))}
      </div>
      {error && <Notice tone="danger" compact title={t("Your answer could not be saved")}>{error}</Notice>}
      <div className="lp-actions">
        <button className="os-btn os-btn--quiet" disabled={busy} onClick={() => run(() => api.skipQuestion(question))}>
          {t("Skip")}
        </button>
        <button className="os-btn os-btn--quiet" disabled={busy} onClick={() => run(() => api.skipAllQuestions(), true)}>
          {t("Skip all")}
        </button>
      </div>
    </div>
  );
}

// For an account that already had documents (no welcome): a card at its first tutor message, closed for good.
export function ProfileCard({ pending, onClose }) {
  const t = useT();
  return (
    <section className="lp-card" aria-labelledby="lp-card-title" data-testid="profile-card">
      <div className="lp-card-head">
        <h2 id="lp-card-title">{t("Help your tutor answer the way you need")}</h2>
        <button className="lp-close" onClick={onClose} aria-label={t("Close")} title={t("Close")}><X size={15} /></button>
      </div>
      <p className="lp-lead">{t("A few closed choices, each can be skipped. Change or erase them at any time in Settings.")}</p>
      <ProfileQuestions pending={pending} onFinished={onClose} />
    </section>
  );
}

// Under the answer it came from: what the tutor just deduced, announced once
export function LearnedNotice({ learned, onConfirm, onForget, onChange }) {
  const t = useT();
  const [done, setDone] = useState(null);
  if (done === "forgotten") return null;
  const act = async (action, result) => {
    try {
      await action();
      setDone(result);
    } catch {
      /* stays shown: the student can try again */
    }
  };
  return (
    <div className="lp-learned" data-testid="learned">
      <span>{t("Noted. {question}: {answer}", { question: QUESTIONS[learned.question].title(),
                                                answer: answerLabel(learned.question, learned.value) })}</span>
      {done === "kept" ? <span className="lp-learned-kept"><Check size={12} /> {t("Kept")}</span> : (
        <span className="lp-learned-actions">
          <button className="lp-link" onClick={() => act(onConfirm, "kept")}>{t("OK")}</button>
          <button className="lp-link" onClick={onChange}>{t("Change")}</button>
          <button className="lp-link" onClick={() => act(onForget, "forgotten")}>{t("Forget")}</button>
        </span>
      )}
    </div>
  );
}

// Under the tutor's answer to "what do you know about me?": what is kept now, and the way to the page
export function MemoryRecap({ onOpen }) {
  const t = useT();
  const [items, setItems] = useState(null);
  useEffect(() => {
    let live = true;
    api.learnerProfile().then(view => live && setItems(view.items)).catch(() => live && setItems([]));
    return () => { live = false; };
  }, []);
  if (!items) return null;
  return (
    <div className="lp-recap" data-testid="memory-recap">
      {items.length > 0 && (
        <ul>
          {items.map(item => (
            <li key={item.question}>
              <span>{QUESTIONS[item.question].title()} : {answerLabel(item.question, item.value)}</span>
              <span className={`st-badge${item.source === "inferred" ? " st-badge--warn" : ""}`}>
                {item.source === "inferred" ? t("Deduced") : t("Your answer")}
              </span>
            </li>
          ))}
        </ul>
      )}
      {onOpen && <button className="lp-link" onClick={onOpen}>{t("Open what OStudy knows about you")}</button>}
    </div>
  );
}

const day = (seconds, lang) => new Date(seconds * 1000).toLocaleDateString(lang, { day: "numeric", month: "long", year: "numeric" });

// Settings, "What OStudy knows about you": each answer with its source and date, the switch for deducing,
// export and erase.
// ── The memory in three layers (the idea of DeepTutor's memory) ──
// L1 the traces (questions, exercises, quizzes, flashcards), L2 what is concluded from them (notes
// the AI writes, facts the code computes per notion), L3 the profile (the answers below): each
// layer rests on the one before.
const LAYERS = [
  { id: "traces", level: "L1", label: () => t("Traces"), hint: () => t("Your questions, exercises, quizzes and flashcards") },
  { id: "facts", level: "L2", label: () => t("Facts"), hint: () => t("What the AI noted and what your answers show") },
  { id: "profile", level: "L3", label: () => t("Profile"), hint: () => t("How you like to learn, below") },
];

const TRACE_KINDS = {
  quiz: () => t("Quiz"), flashcard: () => t("Flashcards"), question: () => t("Question"), exercise: () => t("Exercise"),
  hint: () => t("Hint"), check: () => t("Your attempt"), simpler: () => t("Explained again"),
  lookup: () => t("In my course?"), study: () => t("Study tool"),
};

function traceResult(trace) {
  if (trace.kind === "flashcard") return trace.correct === null ? t("Mark removed") : trace.correct ? t("Knew it") : t("To review");
  if (trace.kind === "quiz") return trace.correct ? t("Right") : t("Wrong");
  if (trace.kind === "check") return trace.correct ? t("Right") : t("Not yet");
  if (trace.kind === "study") return trace.detail?.skill || "";
  return "";
}

const NOTE_CATEGORIES = {
  level: () => t("Level"), difficulty: () => t("Recurring difficulty"), explanation: () => t("What works for you"),
  format: () => t("Form you prefer"),
};

// A sentence the AI wrote about how the student learns, with what it rests on; the student has the last word
function MemoryNote({ note, act, onOpenThread }) {
  const { t, lang } = useI18n();
  const [draft, setDraft] = useState(null);
  const threads = [...new Set(note.evidence.map(e => e.thread_id))];
  return (
    <li className="lp-note" data-testid={`note-${note.id}`}>
      <div className="lp-note-head">
        <span className="lp-note-category">{(NOTE_CATEGORIES[note.category] || NOTE_CATEGORIES.level)()}</span>
        <span className={`st-badge${note.edited ? "" : " st-badge--warn"}`}>{note.edited ? t("Your words") : t("Written by the AI")}</span>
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
          <span className="st-note">{t("{n} traces", { n: note.evidence.length })}</span>
          {!note.confirmed && <button className="lp-link" onClick={() => act(() => api.confirmNote(note.id))}>{t("OK")}</button>}
          <button className="lp-link" onClick={() => setDraft(note.text)}>{t("Edit")}</button>
          <button className="lp-link" onClick={() => act(() => api.forgetNote(note.id))}>{t("Forget")}</button>
        </div>
      )}
    </li>
  );
}

export function MemoryLayers({ onOpenThread }) {
  const { t, lang } = useI18n();
  const [memory, setMemory] = useState(null);
  const [error, setError] = useState(null);
  const [open, setOpen] = useState(null);
  const act = (change) => change().then(m => { setMemory(m); setError(null); }).catch(err => setError(err.message));
  // Shown above the profile: if it cannot be read, the page shows the profile alone
  useEffect(() => { Promise.resolve().then(() => api.learnerMemory()).then(setMemory).catch(() => setMemory(false)); }, []);
  if (!memory) return null;

  const choose = (id) => {
    if (id === "profile") {
      setOpen(null);
      document.getElementById("memory-profile")?.scrollIntoView?.({ behavior: "smooth", block: "start" });
      return;
    }
    setOpen(o => (o === id ? null : id));
  };
  return (
    <section className="lp-layers" aria-label={t("Memory in three layers")}>
      <div className="lp-layers-flow">
        {LAYERS.map((layer, i) => (
          <React.Fragment key={layer.id}>
            {i > 0 && <ArrowRight size={16} className="lp-layers-arrow flip-rtl" aria-hidden="true" />}
            <button className={`lp-layer${open === layer.id ? " lp-layer--open" : ""}`} onClick={() => choose(layer.id)}
                    aria-expanded={layer.id === "profile" ? undefined : open === layer.id} data-testid={`layer-${layer.id}`}>
              <span className="lp-layer-level">{layer.level}</span>
              <span className="lp-layer-count">{memory.counts[layer.id]}</span>
              <span className="lp-layer-label">{layer.label()}</span>
              <small>{layer.hint()}</small>
            </button>
          </React.Fragment>
        ))}
      </div>
      {open === "facts" && (
        <div className="lp-layer-body" data-testid="layer-facts-body">
          {error && <Notice tone="danger" title={t("Your change could not be saved")}>{error}</Notice>}
          <h4 className="lp-layer-title">{t("What the AI noted")}</h4>
          {memory.notes.length > 0 ? (
            <ul className="lp-notes">
              {memory.notes.map(note => <MemoryNote key={note.id} note={note} act={act} onOpenThread={onOpenThread} />)}
            </ul>
          ) : <p className="st-note">{t("Nothing noted yet. The AI writes a few sentences here after several questions or exercises, if “Deduce from my conversations” is on.")}</p>}
          {memory.notes.length > 0 && (
            <p className="st-note">{t("The tutor does not use these notes yet. A note you edit is no longer changed by the AI; one you forget is never written again.")}</p>
          )}
          <h4 className="lp-layer-title">{t("What your answers show")}</h4>
          {!memory.facts.length && <p className="st-note">{t("No fact yet: a notion needs two answers to “Test me”.")}</p>}
          <ul className="lp-facts">
            {memory.facts.map(f => (
              <li key={`${f.drive_id}-${f.notion}`} className={`lp-fact lp-chip--${f.state}`}>
                <span className={`lp-dot lp-dot--${f.state}`} aria-hidden="true" />
                <span className="lp-fact-text">
                  <b dir="auto">{f.notion}</b>
                  <small>{[STATE_LABELS[f.state](), f.document,
                    t("{correct} right out of {n}", { correct: f.correct, n: f.answers }),
                    t("{n} traces", { n: f.traces })].filter(Boolean).join(" · ")}</small>
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {open === "traces" && (
        <div className="lp-layer-body" data-testid="layer-traces-body">
          {!memory.traces.length && <p className="st-note">{t("No trace yet: they come with your questions, exercises, quizzes and flashcards.")}</p>}
          <ul className="lp-traces">
            {memory.traces.map(trace => (
              <li key={trace.ref} className="lp-trace">
                <span className="st-note">{day(trace.created_at, lang)}</span>
                <span className="st-badge">{(TRACE_KINDS[trace.kind] || TRACE_KINDS.question)()}</span>
                <span className="lp-trace-notion" dir="auto">{trace.notion || t("Outside your course")}</span>
                <span className={`lp-trace-result lp-trace-result--${trace.correct ? "right" : "other"}`}>{traceResult(trace)}</span>
                {onOpenThread && (
                  <button className="lp-link" onClick={() => onOpenThread(trace.thread_id)}>{t("Open the conversation")}</button>
                )}
              </li>
            ))}
          </ul>
          {memory.counts.traces > memory.traces.length && (
            <p className="st-note">{t("The {n} newest of {total}.", { n: memory.traces.length, total: memory.counts.traces })}</p>
          )}
          <p className="st-note">{t("Deleting a conversation deletes its traces, and the facts are computed again without them.")}</p>
        </div>
      )}
    </section>
  );
}

export function MemorySection({ onOpenThread }) {
  const { t, lang } = useI18n();
  const [view, setView] = useState(null);
  const [error, setError] = useState(null);
  const [erasing, setErasing] = useState(false);
  const [forgetting, setForgetting] = useState(null);   // a deduction with its message: forget it alone, or both

  const load = useCallback(async () => {
    try {
      setView(await api.learnerProfile());
      setError(null);
    } catch (err) {
      setError(err.message);
    }
  }, []);
  useEffect(() => { load(); }, [load]);
  const act = async (action) => {
    try {
      const next = await action();
      if (next?.items) setView(next); else await load();
      setError(null);
    } catch (err) {
      setError(err.message);
    }
  };
  const download = async () => {
    try {
      const data = await api.exportLearner();
      const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }));
      const link = document.createElement("a");
      link.href = url;
      link.download = "ostudy-what-it-knows.json";
      link.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setError(err.message);
    }
  };

  if (!view) {
    return error ? <Notice tone="danger" title={t("Could not be loaded")}>{error}</Notice>
      : <p className="st-note"><Loader2 size={13} className="st-spin" /> {t("Loading…")}</p>;
  }
  const { deducing } = view;
  return (
    <>
      <p className="sp-lead">
        {t("Your answers, and what the tutor deduced from your messages. Only the tutor and the Direct mode use them, and they are sent only to providers whose terms say they do not train on your data.")}
      </p>
      {error && <Notice tone="danger" title={t("Your change could not be saved")}>{error}</Notice>}
      <MemoryLayers onOpenThread={onOpenThread} />
      <h3 className="lp-section-title" id="memory-profile"><Layers size={15} aria-hidden="true" /> {t("Profile")} · L3</h3>
      <ul className="lp-list">
        {QUESTION_IDS.map(question => {
          const item = view.items.find(i => i.question === question);
          const { title, choices } = QUESTIONS[question];
          return (
            <li key={question} className="st-card lp-row" data-testid={`memory-${question}`}>
              <label className="lp-row-main">
                <span className="st-card-title">{title()}</span>
                <select className="st-input lp-select" value={item?.value || ""} onChange={(e) => e.target.value
                  && act(async () => { await api.answerProfile(question, e.target.value); return null; })}>
                  {!item && <option value="">{t("Not answered")}</option>}
                  {choices.map(([value, label]) => <option key={value} value={value}>{label()}</option>)}
                </select>
              </label>
              {item && (
                <div className="lp-row-meta">
                  <span className={`st-badge${item.source === "inferred" ? " st-badge--warn" : ""}`}>
                    {item.source === "inferred" ? t("Deduced") : t("Your answer")}
                  </span>
                  <span className="st-note">{day(item.updated_at, lang)}</span>
                  {item.source === "inferred" && !item.active && <span className="st-note">{t("Expired: no longer used")}</span>}
                  {item.evidence && onOpenThread && (
                    <button className="lp-link" onClick={() => onOpenThread(item.evidence.thread_id)}>{t("See the message")}</button>
                  )}
                  {item.source === "inferred" && !item.confirmed && (
                    <button className="lp-link" onClick={() => act(() => api.confirmAnswer(question))}>{t("OK")}</button>
                  )}
                  {forgetting === question ? (
                    <span className="lp-forget" role="group" aria-label={t("Forget")}>
                      <button className="lp-link" onClick={() => { setForgetting(null); act(() => api.forgetAnswer(question)); }}>
                        {t("Forget only this")}
                      </button>
                      <button className="lp-link" onClick={() => { setForgetting(null); act(() => api.forgetAnswer(question, true)); }}>
                        {t("Also delete the message")}
                      </button>
                      <button className="lp-link" onClick={() => setForgetting(null)}>{t("Cancel")}</button>
                    </span>
                  ) : (
                    <button className="lp-link" onClick={() => (item.source === "inferred" && item.evidence
                      ? setForgetting(question) : act(() => api.forgetAnswer(question)))}>{t("Forget")}</button>
                  )}
                </div>
              )}
            </li>
          );
        })}
      </ul>

      <div className="st-card lp-deducing">
        <label className="ms-allow">
          <input type="checkbox" checked={deducing.allowed} disabled={deducing.locked}
                 onChange={(e) => act(() => api.setDeducing(e.target.checked))} />
          <span>{t("Deduce from my conversations")}</span>
        </label>
        <span className="st-note">
          {deducing.locked ? t("Off under 15, or while your age is not given.")
            : t("Only these closed choices, from what you write plainly or the help you keep asking for. Each deduction is announced once.")}
        </span>
      </div>

      <div className="st-row lp-end">
        <button className="st-btn" onClick={download}><Download size={13} /> {t("Export (JSON)")}</button>
        {!erasing ? (
          <button className="st-btn st-btn--danger" onClick={() => setErasing(true)}>{t("Erase everything")}</button>
        ) : (
          <span className="lp-erase" role="group" aria-label={t("Erase everything")}>
            <span className="st-note">{t("Your answers and what was deduced are removed; the questions will be asked again.")}</span>
            <button className="st-btn st-btn--danger-solid" onClick={() => { setErasing(false); act(() => api.eraseLearner()); }}>
              {t("Yes, erase")}
            </button>
            <button className="st-btn" onClick={() => setErasing(false)}>{t("Cancel")}</button>
          </span>
        )}
      </div>
    </>
  );
}

// Settings, "My progress": per document, its notions, the mastery of each (once two answers to "test me"
// rest on it) and the answers and cards behind it.
// The state of a notion, from the student's answers (src/learner_store.py: WEAK, STRONG)
const STATES = ["mastered", "working", "weak", "untried"];
const STATE_LABELS = {
  mastered: () => t("Mastered"), working: () => t("In progress"), weak: () => t("To work on"), untried: () => t("Not tested yet"),
};

export function notionState(n) {
  if (n.mastery != null && n.mastery >= 0.8) return "mastered";
  if (n.mastery != null && n.mastery < 0.4) return "weak";
  if (n.mastery != null || n.answers || n.cards_known || n.cards_to_review) return "working";
  return "untried";
}

const emptyCounts = () => Object.fromEntries(STATES.map(s => [s, 0]));

// Documents by folder: each folder holds its files and its sub-folders. A folder that holds
// nothing but one folder is joined to it ("S7 / MOD 7.1 - EFI"), so that the tree stays short.
export function progressTree(documents) {
  const root = { name: "", folders: new Map(), files: [] };
  for (const doc of documents) {
    const parts = (doc.path || doc.name).split("/").filter(Boolean);
    let node = root;
    for (const part of parts.slice(0, -1)) {
      if (!node.folders.has(part)) node.folders.set(part, { name: part, folders: new Map(), files: [] });
      node = node.folders.get(part);
    }
    node.files.push(doc);
  }
  const finish = (node) => {
    let folders = [...node.folders.values()].map(finish);
    let { name, files } = node;
    while (!files.length && folders.length === 1 && name) {
      const only = folders[0];
      name = `${name} / ${only.name}`;
      files = only.files;
      folders = only.folders;
    }
    const counts = emptyCounts();
    for (const doc of files) for (const n of doc.notions) counts[notionState(n)] += 1;
    for (const folder of folders) for (const state of STATES) counts[state] += folder.counts[state];
    return { name, files, folders, counts, path: name };
  };
  return finish(root);
}

const total = (counts) => STATES.reduce((sum, s) => sum + counts[s], 0);

// A ring: one arc per state, from the top, clockwise
function ProgressRing({ counts, size = 44, label }) {
  const all = total(counts);
  const radius = 15.9155;                       // a circumference of 100: the arcs are in percent
  let start = 0;
  const share = all ? Math.round((counts.mastered / all) * 100) : 0;
  return (
    <svg className="lp-ring" width={size} height={size} viewBox="0 0 40 40" role="img" aria-label={label}>
      <circle className="lp-ring-track" cx="20" cy="20" r={radius} />
      {all > 0 && STATES.filter(s => s !== "untried" && counts[s]).map(state => {
        const length = (counts[state] / all) * 100;
        const arc = (
          <circle key={state} className={`lp-ring-arc lp-ring-arc--${state}`} cx="20" cy="20" r={radius}
                  strokeDasharray={`${length} ${100 - length}`} strokeDashoffset={25 - start} />
        );
        start += length;
        return arc;
      })}
      {size >= 60 && <text x="20" y="20" className="lp-ring-text" textAnchor="middle" dominantBaseline="central">{share}%</text>}
    </svg>
  );
}

function Legend({ counts }) {
  const t = useT();
  return (
    <ul className="lp-legend">
      {STATES.map(state => (
        <li key={state}><span className={`lp-dot lp-dot--${state}`} />{STATE_LABELS[state]()}<b>{counts[state]}</b></li>
      ))}
    </ul>
  );
}

// What a clicked notion can open: each starts a conversation on its document
const NOTION_ACTIONS = [
  { id: "quiz", icon: HelpCircle, label: () => t("Test me") },
  { id: "sheet", icon: BookOpen, label: () => t("Revision sheet") },
  { id: "explain", icon: GraduationCap, label: () => t("Explain") },
];

function NotionChip({ n, chosen, onChoose }) {
  const t = useT();
  const state = notionState(n);
  const detail = [STATE_LABELS[state](),
    n.mastery != null ? t("Mastery {p}%", { p: Math.round(n.mastery * 100) }) : null,
    n.answers > 0 ? t("{correct} right out of {n}", { correct: n.correct, n: n.answers }) : null,
    n.cards_known > 0 || n.cards_to_review > 0 ? t("{knew} known · {review} to review", { knew: n.cards_known, review: n.cards_to_review }) : null,
  ].filter(Boolean).join(" · ");
  const inside = (
    <>
      <span className={`lp-dot lp-dot--${state}`} aria-hidden="true" />
      <span dir="auto">{n.notion}</span>
      <span className="lp-sr">{` — ${detail}`}</span>
    </>
  );
  return (
    <li className={`lp-chip lp-chip--${state}${chosen ? " lp-chip--chosen" : ""}`} title={detail}>
      {onChoose ? <button className="lp-chip-btn" aria-pressed={chosen} onClick={onChoose}>{inside}</button> : inside}
    </li>
  );
}

function FileProgress({ doc, onNotionAction }) {
  const t = useT();
  const [chosen, setChosen] = useState(null);
  const counts = emptyCounts();
  for (const n of doc.notions) counts[notionState(n)] += 1;
  const tried = total(counts) - counts.untried;
  return (
    <details className="lp-file" open={tried > 0} data-testid={`progress-${doc.drive_id}`}>
      <summary>
        <ProgressRing counts={counts} size={24} label={t("{m} of {n} notions mastered", { m: counts.mastered, n: total(counts) })} />
        <span className="lp-file-name" dir="auto">{doc.name}</span>
        <span className="st-note">{t("{n} notions", { n: doc.notions.length })}</span>
      </summary>
      <ul className="lp-chips">
        {doc.notions.map(n => (
          <NotionChip key={n.notion} n={n} chosen={chosen === n.notion}
                      onChoose={onNotionAction ? () => setChosen(c => (c === n.notion ? null : n.notion)) : null} />
        ))}
      </ul>
      {chosen && onNotionAction && (
        <div className="lp-actions-bar" role="group" aria-label={t("What to do with {notion}", { notion: chosen })}>
          <span className="lp-actions-name" dir="auto">{chosen}</span>
          {NOTION_ACTIONS.map(action => (
            <button key={action.id} className="os-btn os-btn--secondary lp-action" onClick={() => onNotionAction(doc, chosen, action.id)}>
              {React.createElement(action.icon, { size: 14 })}{action.label()}
            </button>
          ))}
        </div>
      )}
    </details>
  );
}

function FolderProgress({ node, depth, onNotionAction }) {
  const t = useT();
  const all = total(node.counts);
  return (
    <details className="lp-folder" open={depth === 0 && node.counts.untried < all}>
      <summary>
        <ProgressRing counts={node.counts} size={32} label={t("{m} of {n} notions mastered", { m: node.counts.mastered, n: all })} />
        <span className="lp-folder-name" dir="auto">{node.name}</span>
        <span className="st-note">{t("{m} of {n} notions mastered", { m: node.counts.mastered, n: all })}</span>
      </summary>
      <div className="lp-folder-body">
        {node.folders.map(f => <FolderProgress key={f.name} node={f} depth={depth + 1} onNotionAction={onNotionAction} />)}
        {node.files.map(doc => <FileProgress key={doc.drive_id} doc={doc} onNotionAction={onNotionAction} />)}
      </div>
    </details>
  );
}

export function ProgressSection({ onNotionAction = null }) {
  const t = useT();
  const [documents, setDocuments] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => {
    api.learnerProgress().then(r => setDocuments(r.documents)).catch(err => setError(err.message));
  }, []);

  if (!documents) {
    return error ? <Notice tone="danger" title={t("Could not be loaded")}>{error}</Notice>
      : <p className="st-note"><Loader2 size={13} className="st-spin" /> {t("Loading…")}</p>;
  }
  const tree = progressTree(documents);
  return (
    <>
      <p className="sp-lead">
        {t("Each course, its files and the notions they teach. A notion moves forward with your answers to “Test me” (two are needed) and your flashcards.")}
        {onNotionAction && <>{" "}{t("Click a notion to test yourself on it, revise it or have it explained.")}</>}
      </p>
      {!documents.length ? <p className="st-note">{t("No document read yet.")}</p> : (
        <>
          <div className="st-card lp-overview" data-testid="progress-overview">
            <ProgressRing counts={tree.counts} size={88}
                          label={t("{m} of {n} notions mastered", { m: tree.counts.mastered, n: total(tree.counts) })} />
            <div>
              <div className="st-card-title">{t("All your courses")}</div>
              <Legend counts={tree.counts} />
            </div>
          </div>
          {tree.folders.map(f => <FolderProgress key={f.name} node={f} depth={0} onNotionAction={onNotionAction} />)}
          {tree.files.map(doc => <FileProgress key={doc.drive_id} doc={doc} onNotionAction={onNotionAction} />)}
        </>
      )}
    </>
  );
}
