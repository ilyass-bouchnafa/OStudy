import React, { useState } from "react";
import { AlertTriangle, Check, ChevronDown, ChevronUp, CircleCheck, CircleDashed, CircleX, Eye, EyeOff, GraduationCap, Lightbulb, PencilLine, X } from "lucide-react";
import { rich, useT } from "../i18n";
import { HintButton, HintNotes } from "./StudyHints";

// Probable exam questions: the student writes their answer, with hints if they
// want, and gets it corrected point by point, the expected answer beside it and
// the page that states it. A question modelled on a past exam says so; which
// page, only with the answer (that page holds the answer key).
// onAnswer(question, text, answerSeen) and onHint(question): promises; without
// them (a skill being tried), the answers are only shown.
const HINTS_MAX = 2;
const ANSWER_MAX = 6000;
// What is being written survives a change of conversation (not a reload)
const drafts = new Map();

const VERDICTS = {
  correct: { icon: CircleCheck, label: (t) => t("Right") },
  partial: { icon: CircleDashed, label: (t) => t("Partly right") },
  incorrect: { icon: CircleX, label: (t) => t("Not yet") },
};

function Correction({ attempt }) {
  const t = useT();
  const { icon: Icon, label } = VERDICTS[attempt.verdict] || VERDICTS.partial;
  return (
    <div className={`ex-mark ex-mark--${attempt.verdict}`} role="status">
      <p className="ex-mark-head">
        <Icon aria-hidden="true" /> <strong>{label(t)}</strong>
        {attempt.out_of > 0 && <span className="ex-mark-score">{t("{score} / {n} points", { score: attempt.score, n: attempt.out_of })}</span>}
      </p>
      <p className="ex-mine">{attempt.answer}</p>
      {attempt.points?.length > 0 && (
        <ul className="ex-points">
          {attempt.points.map((p, i) => (
            <li key={i} className={p.got ? "ex-point ex-point--got" : "ex-point ex-point--missing"}>
              {p.got ? <Check aria-label={t("Found in your answer")} /> : <X aria-label={t("Missing")} />}<span>{p.text}</span>
            </li>
          ))}
        </ul>
      )}
      {attempt.mistakes?.map((m, i) => (
        <p key={i} className="ex-mistake"><q>{m.quote}</q> {m.why}</p>
      ))}
      {attempt.advice && <p className="ex-advice">{attempt.advice}</p>}
      {!attempt.out_of && <p className="ex-advice">{t("Read the expected answer, then write it in your own words without looking.")}</p>}
    </div>
  );
}

// The box where the student writes, until it is corrected
function AnswerBox({ draftKey, first, onSend, onCancel, children }) {
  const t = useT();
  const [text, setText] = useState(drafts.get(draftKey) ?? first ?? "");
  const [state, setState] = useState({ sending: false, error: null });
  const write = (value) => { setText(value); drafts.set(draftKey, value); };
  const send = async () => {
    if (!text.trim() || state.sending) return;
    setState({ sending: true, error: null });
    try {
      await onSend(text.trim());
      drafts.delete(draftKey);
    } catch (err) {
      setState({ sending: false, error: err.message });
    }
  };
  return (
    <div className="ex-write">
      <textarea className="ex-box" value={text} maxLength={ANSWER_MAX} rows={4} dir="auto" disabled={state.sending}
                aria-label={t("Your answer")} placeholder={t("Write your answer here…")}
                onChange={(e) => write(e.target.value)}
                onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); send(); } }} />
      {state.error && <p className="ex-error" role="alert"><AlertTriangle size={13} /> {state.error}</p>}
      <div className="ex-actions">
        <button type="button" className="os-btn os-btn--primary ex-send" onClick={send} disabled={!text.trim() || state.sending}>
          {state.sending ? t("Correcting your answer…") : t("Correct my answer")}
        </button>
        {children}
        {onCancel && <button type="button" className="os-btn os-btn--quiet ex-small" onClick={onCancel}>{t("Cancel")}</button>}
      </div>
    </div>
  );
}

const samePage = (a, b) => a && b && a.file === b.file && a.page === b.page;
const bare = (name) => name.replace(/\.[a-z0-9]+$/i, "");

export default function ExamQuestions({ questions, examFiles = [], suggestions = [], onAddExam, disabled, renderSource, onAnswer, onHint, draftKey = "" }) {
  const t = useT();
  // A corrected question shows its expected answer, beside the student's
  const [shown, setShown] = useState(() => Object.fromEntries(questions.flatMap((q, i) => (q.attempt ? [[i, true]] : []))));
  const [seen, setSeen] = useState({});              // the expected answer was read before answering: it will not count
  const [again, setAgain] = useState({});
  const corrected = questions.filter(q => q.attempt).length;
  const allShown = questions.every((_, i) => shown[i]);
  const read = (list) => setSeen(s => ({ ...s, ...Object.fromEntries(list.map(i => [i, true])) }));
  const showAll = () => {
    setShown(allShown ? {} : Object.fromEntries(questions.map((_, i) => [i, true])));
    if (!allShown) read(questions.map((_, i) => i));
  };
  const toggle = (i) => { setShown(s => ({ ...s, [i]: !s[i] })); read([i]); };
  const send = async (i, text) => {
    await onAnswer(i, text, Boolean(seen[i]));
    setAgain(s => ({ ...s, [i]: false }));
    setShown(s => ({ ...s, [i]: true }));
  };
  return (
    <div className="ex">
      <div className="ex-head">
        <p className="ex-basis">
          <GraduationCap size={14} />
          {examFiles.length
            ? <span>{rich(t("Course and past exams: {files}"), { files: <strong>{examFiles.map(bare).join(", ")}</strong> })}</span>
            : <span title={t("Mark your past exams in DOCUMENTS to get questions in their style")}>
                {t("Course only: no past exam among these documents. Mark your past exams in DOCUMENTS.")}
              </span>}
        </p>
        <button className="os-btn os-btn--quiet ex-all" onClick={showAll}>
          {allShown ? <><EyeOff size={13} /> {t("Hide all answers")}</> : <><Eye size={13} /> {t("Show all answers")}</>}
        </button>
      </div>

      {suggestions.map(exam => (
        // An exam of this course outside the chosen documents: never used without the user's click
        <div key={exam.drive_id} className="ex-suggest" role="note">
          <span className="os-note-icon"><Lightbulb /></span>
          <div className="ex-suggest-text">
            <strong>{t("A past exam of this course is in your library")}</strong>
            <span>{t("{name} is not among this conversation's documents.", { name: bare(exam.name) })}</span>
          </div>
          {onAddExam && (
            <button className="os-btn os-btn--secondary ex-suggest-btn" onClick={() => onAddExam(exam)} disabled={disabled}>
              {t("Add it and write again")}
            </button>
          )}
        </div>
      ))}

      <ol className="ex-list">
        {questions.map((q, i) => {
          const writing = onAnswer && (!q.attempt || again[i]);
          const hint = <HintButton count={q.hints?.length} most={HINTS_MAX} onHint={onHint && (() => onHint(i))} disabled={disabled} />;
          return (
          <li key={i} className="ex-card">
            <div className="ex-card-head">
              <span className="ex-n">{i + 1}</span>
              <p className="ex-question">{q.question}</p>
              {(q.from_exam || q.kind === "exercise") && (
                <div className="ex-tags">
                  {q.kind === "exercise" && <span className="ex-tag ex-tag--exercise">{t("Exercise")}</span>}
                  {q.from_exam && <span className="ex-tag">{t("Like a past exam")}</span>}
                </div>
              )}
            </div>
            {(q.hints?.length > 0 || writing) && (
              <div className="ex-work">
                <HintNotes hints={q.hints} />
                {writing && (
                  <AnswerBox draftKey={`${draftKey}:${i}`} first={q.attempt?.answer} onSend={(text) => send(i, text)}
                             onCancel={q.attempt && (() => setAgain(s => ({ ...s, [i]: false })))}>
                    {hint}
                  </AnswerBox>
                )}
              </div>
            )}
            <div className={q.attempt && !writing && shown[i] ? "ex-both" : undefined}>
            {q.attempt && !writing && <Correction attempt={q.attempt} />}
            {shown[i] && !again[i] && (
              <div className="ex-answer">
                {q.attempt && <p className="ex-answer-title">{t("Expected answer")}</p>}
                <p className="ex-answer-text">{q.answer}</p>
                <div className="ex-answer-foot">
                  {renderSource(q.source)}
                  {q.from_exam && (
                    // Shown with the answer only: the past exam page holds its answer key
                    samePage(q.from_exam, q.source)
                      ? <span className="ex-model">{t("Modelled on this past exam page")}</span>
                      : <span className="ex-model">{rich(t("Modelled on {page}"), { page: renderSource(q.from_exam) })}</span>
                  )}
                </div>
                {(q.kind === "exercise" || q.attempt?.expected_wrong) && (
                  <p className="ex-check"><AlertTriangle size={12} /> {q.attempt?.expected_wrong
                    ? t("The correction found an error in this generated solution: check it with the page.")
                    : t("Generated solution: check the steps.")}</p>
                )}
              </div>
            )}
            </div>
            <div className="ex-foot">
              {!again[i] && (
                <button className="ex-reveal" onClick={() => toggle(i)} aria-expanded={Boolean(shown[i])}>
                  {shown[i] ? <>{t("Hide the answer")} <ChevronUp size={13} /></> : <>{t("Show the answer")} <ChevronDown size={13} /></>}
                </button>
              )}
              {onAnswer && q.attempt && !again[i] && (
                <button className="ex-reveal" onClick={() => setAgain(s => ({ ...s, [i]: true }))}>
                  <PencilLine size={13} /> {t("Write it again")}
                </button>
              )}
            </div>
          </li>
          );
        })}
      </ol>
      {onAnswer && corrected > 0 && (
        <p className="ex-total">{t("{answered} / {n} answered", { answered: corrected, n: questions.length })}</p>
      )}
      <style>{`
        .ex { display: flex; flex-direction: column; gap: var(--space-3); }
        .ex-head { display: flex; align-items: center; justify-content: space-between; gap: var(--space-3); }
        .ex-basis { display: flex; align-items: center; gap: 7px; min-width: 0; margin: 0; font-size: 12.5px; color: var(--ink-3); }
        .ex-basis svg { flex-shrink: 0; color: var(--teal-strong); }
        .ex-basis strong { color: var(--ink-2); font-weight: 600; }
        .ex-all { flex-shrink: 0; height: 32px; font-size: 12.5px; }
        .ex-all svg { width: 14px; height: 14px; }
        /* A suggestion: a note in the tutor's teal, never a warning */
        .ex-suggest {
          display: flex; align-items: center; gap: var(--space-3); padding: var(--space-3) var(--space-4);
          border-radius: var(--radius-md); background: var(--canvas); border: 1px solid var(--teal-line);
          box-shadow: var(--shadow-xs); animation: os-rise var(--dur-3) var(--ease-out) both;
        }
        .ex-suggest .os-note-icon { grid-row: auto; flex-shrink: 0; }
        .ex-suggest-text { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; font-size: 13px; color: var(--ink-2); }
        .ex-suggest-text strong { color: var(--ink); font-size: 13px; }
        .ex-suggest-btn { flex-shrink: 0; height: 34px; font-size: 13px; }
        .ex-suggest-btn:disabled { opacity: 0.5; cursor: default; transform: none; }
        .ex-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: var(--space-3); }
        .ex-card {
          border: 1px solid var(--hairline); border-radius: var(--radius-lg); background: var(--canvas);
          box-shadow: var(--shadow-xs); overflow: hidden;
        }
        .ex-card-head { display: flex; align-items: flex-start; gap: 10px; padding: var(--space-3) var(--space-4) var(--space-2); }
        .ex-n {
          flex-shrink: 0; width: 22px; height: 22px; border-radius: var(--radius-full); background: var(--teal-soft); color: var(--teal-strong);
          font: 600 11.5px/1 var(--font-mono); display: inline-flex; align-items: center; justify-content: center;
        }
        .ex-question { flex: 1; min-width: 0; margin: 1px 0 0; font-weight: 600; color: var(--ink); line-height: 1.5; }
        .ex-tags { flex-shrink: 0; display: flex; flex-direction: column; align-items: flex-end; gap: 4px; }
        .ex-tag {
          font-size: 10px; font-weight: 600; letter-spacing: 0.06em; text-transform: uppercase; white-space: nowrap;
          color: var(--blue); background: var(--blue-soft); border-radius: 6px; padding: 2px 7px;
        }
        .ex-tag--exercise { color: var(--teal-strong); background: var(--teal-soft); }
        /* The expected answer: the tutor's note, in teal */
        .ex-answer {
          margin: 0 var(--space-4) var(--space-1) 46px; padding: 10px var(--space-3); border-radius: var(--radius-md);
          background: var(--teal-tint); border-inline-start: 3px solid var(--teal); display: flex; flex-direction: column; gap: var(--space-2);
          animation: os-rise var(--dur-3) var(--ease-out) both;
        }
        .ex-answer-text { margin: 0; white-space: pre-wrap; font-size: 14px; color: var(--ink); line-height: 1.6; }
        .ex-answer-foot { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 12px; }
        .ex-model { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; color: var(--ink-3); }
        /* A generated solution may be wrong: a real warning */
        .ex-check {
          margin: 0; display: inline-flex; align-self: flex-start; align-items: center; gap: 5px; padding: 3px 8px;
          border-radius: var(--radius-sm); background: var(--warning-soft); font-size: 12px; color: var(--warning);
        }
        .ex-answer-title { margin: 0; font-size: 12.5px; font-weight: 600; color: var(--teal-strong); }
        /* Where the student works: hints, then the box */
        .ex-work { display: flex; flex-direction: column; gap: var(--space-2); margin: 0 var(--space-4) var(--space-2) 46px; }
        .ex-write { display: flex; flex-direction: column; gap: var(--space-2); }
        .ex-box {
          width: 100%; box-sizing: border-box; min-height: 92px; resize: vertical; padding: 10px var(--space-3); border-radius: var(--radius-md);
          border: 1px solid var(--hairline-strong); background: var(--canvas); color: var(--ink); font: inherit; font-size: 14px; line-height: 1.6;
          transition: border-color var(--dur-2) var(--ease-out);
        }
        .ex-box::placeholder { color: var(--ink-3); }
        .ex-box:focus { border-color: var(--teal); }
        .ex-box:disabled { opacity: 0.7; }
        .ex-actions { display: flex; flex-wrap: wrap; align-items: center; gap: var(--space-2); }
        .ex-send { height: 34px; font-size: 13px; }
        .ex-send:disabled { opacity: 0.5; cursor: default; transform: none; }
        .ex-small { height: 32px; font-size: 12.5px; }
        .ex-error { margin: 0; display: flex; align-items: center; gap: 6px; font-size: 13px; color: var(--danger); }
        .ex-error svg { flex-shrink: 0; }
        /* Corrected: the student's answer and the expected one, side by side when there is room */
        .ex-both { display: grid; grid-template-columns: repeat(auto-fit, minmax(260px, 1fr)); gap: var(--space-3); margin: 0 var(--space-4) var(--space-1) 46px; }
        .ex-both .ex-answer, .ex-both .ex-mark { margin: 0; }
        .ex-mark {
          margin: 0 var(--space-4) var(--space-1) 46px; padding: 10px var(--space-3); border-radius: var(--radius-md); min-width: 0;
          border: 1px solid var(--teal-line); background: var(--canvas); display: flex; flex-direction: column; gap: var(--space-2);
          font-size: 13.5px; line-height: 1.55; color: var(--ink); animation: os-rise var(--dur-3) var(--ease-out) both;
        }
        .ex-mark p { margin: 0; overflow-wrap: anywhere; }
        .ex-mark-head { display: flex; align-items: center; gap: 6px; }
        .ex-mark-head svg { width: 17px; height: 17px; color: var(--teal-strong); }
        .ex-mark-score { margin-inline-start: auto; font: 600 12px/1 var(--font-mono); color: var(--ink-2); }
        .ex-mark--correct { border-color: var(--success-line); background: var(--success-soft); }
        .ex-mark--correct .ex-mark-head svg { color: var(--success); }
        .ex-mark--incorrect { border-color: var(--danger-line); background: var(--danger-soft); }
        .ex-mark--incorrect .ex-mark-head svg { color: var(--danger); }
        .ex-mine { white-space: pre-wrap; color: var(--ink-2); padding-inline-start: 10px; border-inline-start: 2px solid var(--hairline-strong); }
        .ex-points { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 4px; }
        .ex-point { display: flex; align-items: flex-start; gap: 6px; }
        .ex-point svg { flex-shrink: 0; width: 14px; height: 14px; margin-top: 4px; }
        .ex-point--got svg { color: var(--success); }
        .ex-point--missing svg { color: var(--danger); }
        .ex-mistake q { font-style: italic; color: var(--danger); }
        .ex-advice { color: var(--ink-2); }
        .ex-foot { display: flex; flex-wrap: wrap; gap: var(--space-2); margin: 0 0 var(--space-2) 40px; }
        .ex-total { margin: 0; font-size: 13px; font-weight: 600; color: var(--ink-2); }
        .ex-reveal {
          display: inline-flex; align-items: center; gap: 4px; margin: 0; padding: 4px 6px; border: none;
          background: none; border-radius: var(--radius-sm); font: inherit; font-size: 12.5px; font-weight: 500; color: var(--teal-strong);
          cursor: pointer; transition: background-color var(--dur-2) var(--ease-out);
        }
        .ex-reveal:hover { background: var(--teal-soft); }
        @media (max-width: 560px) {
          .ex-head { flex-direction: column; align-items: flex-start; }
          .ex-suggest { flex-wrap: wrap; }
          .ex-answer, .ex-mark, .ex-work, .ex-both { margin-inline-start: 14px; }
          .ex-foot { margin-inline-start: 8px; }
        }
      `}</style>
    </div>
  );
}
