import React, { useState } from "react";
import { AlertTriangle, ChevronDown, ChevronUp, Eye, EyeOff, GraduationCap, Lightbulb } from "lucide-react";
import { rich, useT } from "../i18n";

// Probable exam questions: try to answer, then show the expected answer and
// the page that states it. A question modelled on a past exam says so; which
// page, only with the answer (that page holds the answer key).
const samePage = (a, b) => a && b && a.file === b.file && a.page === b.page;
const bare = (name) => name.replace(/\.[a-z0-9]+$/i, "");

export default function ExamQuestions({ questions, examFiles = [], suggestions = [], onAddExam, disabled, renderSource }) {
  const t = useT();
  const [shown, setShown] = useState({});
  const allShown = questions.every((_, i) => shown[i]);
  const showAll = () => setShown(allShown ? {} : Object.fromEntries(questions.map((_, i) => [i, true])));
  const toggle = (i) => setShown(s => ({ ...s, [i]: !s[i] }));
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
        {questions.map((q, i) => (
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
            {shown[i] && (
              <div className="ex-answer">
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
                {q.kind === "exercise" && (
                  <p className="ex-check"><AlertTriangle size={12} /> {t("Generated solution: check the steps.")}</p>
                )}
              </div>
            )}
            <button className="ex-reveal" onClick={() => toggle(i)} aria-expanded={Boolean(shown[i])}>
              {shown[i] ? <>{t("Hide the answer")} <ChevronUp size={13} /></> : <>{t("Show the answer")} <ChevronDown size={13} /></>}
            </button>
          </li>
        ))}
      </ol>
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
        .ex-reveal {
          display: inline-flex; align-items: center; gap: 3px; margin: 0 0 var(--space-2) 40px; padding: 4px 6px; border: none;
          background: none; border-radius: var(--radius-sm); font: inherit; font-size: 12.5px; font-weight: 500; color: var(--teal-strong);
          cursor: pointer; transition: background-color var(--dur-2) var(--ease-out);
        }
        .ex-reveal:hover { background: var(--teal-soft); }
        @media (max-width: 560px) {
          .ex-head { flex-direction: column; align-items: flex-start; }
          .ex-suggest { flex-wrap: wrap; }
          .ex-answer { margin-inline-start: 14px; }
          .ex-reveal { margin-inline-start: 8px; }
        }
      `}</style>
    </div>
  );
}
