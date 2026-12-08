import React, { useState } from "react";
import { AlertTriangle, ChevronDown, ChevronUp, Eye, EyeOff, GraduationCap, Lightbulb } from "lucide-react";

// Probable exam questions: try to answer, then show the expected answer and
// the page that states it. A question modelled on a past exam says so; which
// page, only with the answer (that page holds the answer key).
const samePage = (a, b) => a && b && a.file === b.file && a.page === b.page;
const bare = (name) => name.replace(/\.[a-z0-9]+$/i, "");

export default function ExamQuestions({ questions, examFiles = [], suggestions = [], onAddExam, disabled, renderSource }) {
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
            ? <span>Course and past exams: <strong>{examFiles.map(bare).join(", ")}</strong></span>
            : <span title="Mark your past exams in DOCUMENTS to get questions in their style">
                Course only: no past exam among these documents. Mark your past exams in DOCUMENTS.
              </span>}
        </p>
        <button className="ex-all" onClick={showAll}>
          {allShown ? <><EyeOff size={13} /> Hide all answers</> : <><Eye size={13} /> Show all answers</>}
        </button>
      </div>

      {suggestions.map(exam => (
        // An exam of this course outside the chosen documents: never used without the user's click
        <div key={exam.drive_id} className="ex-suggest" role="note">
          <Lightbulb size={16} className="ex-suggest-icon" />
          <div className="ex-suggest-text">
            <strong>A past exam of this course is in your library</strong>
            <span>{bare(exam.name)} is not among this conversation's documents.</span>
          </div>
          {onAddExam && (
            <button className="ex-suggest-btn" onClick={() => onAddExam(exam)} disabled={disabled}>
              Add it and write again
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
                  {q.kind === "exercise" && <span className="ex-tag ex-tag--exercise">Exercise</span>}
                  {q.from_exam && <span className="ex-tag">Like a past exam</span>}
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
                      ? <span className="ex-model">Modelled on this past exam page</span>
                      : <span className="ex-model">Modelled on {renderSource(q.from_exam)}</span>
                  )}
                </div>
                {q.kind === "exercise" && (
                  <p className="ex-check"><AlertTriangle size={12} /> Generated solution: check the steps.</p>
                )}
              </div>
            )}
            <button className="ex-reveal" onClick={() => toggle(i)} aria-expanded={Boolean(shown[i])}>
              {shown[i] ? <>Hide the answer <ChevronUp size={13} /></> : <>Show the answer <ChevronDown size={13} /></>}
            </button>
          </li>
        ))}
      </ol>
      <style>{`
        .ex { display: flex; flex-direction: column; gap: 12px; }
        .ex-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; }
        .ex-basis { display: flex; align-items: center; gap: 7px; min-width: 0; font-size: 12px; color: var(--text-3); }
        .ex-basis svg { flex-shrink: 0; color: var(--accent); }
        .ex-basis strong { color: var(--text-2); font-weight: 600; }
        .ex-all {
          flex-shrink: 0; display: inline-flex; align-items: center; gap: 5px; padding: 5px 10px; border-radius: 8px;
          border: 1px solid var(--border-hi); background: var(--surface); color: var(--text-2);
          font: inherit; font-size: 12px; cursor: pointer; transition: all 0.12s;
        }
        .ex-all:hover { color: var(--accent-2); border-color: var(--accent); }
        .ex-suggest {
          display: flex; align-items: center; gap: 12px; padding: 12px 14px; border-radius: 10px;
          background: rgba(217,119,6,0.06); border: 1px solid rgba(217,119,6,0.28);
        }
        .ex-suggest-icon { flex-shrink: 0; color: var(--amber); }
        .ex-suggest-text { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 2px; font-size: 12.5px; color: var(--text-2); }
        .ex-suggest-text strong { color: var(--text); font-size: 13px; }
        .ex-suggest-btn {
          flex-shrink: 0; padding: 7px 12px; border-radius: 8px; border: none; background: var(--amber); color: white;
          font: inherit; font-size: 12px; font-weight: 600; cursor: pointer;
        }
        .ex-suggest-btn:hover:not(:disabled) { filter: brightness(0.95); }
        .ex-suggest-btn:disabled { opacity: 0.5; cursor: default; }
        .ex-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 10px; }
        .ex-card {
          border: 1px solid var(--border); border-radius: 12px; background: var(--surface); overflow: hidden;
        }
        .ex-card-head { display: flex; align-items: flex-start; gap: 10px; padding: 12px 14px 8px; }
        .ex-n {
          flex-shrink: 0; width: 22px; height: 22px; border-radius: 11px; background: var(--accent-glow); color: var(--accent-2);
          font-size: 11.5px; font-weight: 700; display: inline-flex; align-items: center; justify-content: center;
        }
        .ex-question { flex: 1; min-width: 0; margin: 1px 0 0; font-weight: 600; color: var(--text); line-height: 1.5; }
        .ex-tags { flex-shrink: 0; display: flex; flex-direction: column; align-items: flex-end; gap: 4px; }
        .ex-tag {
          font-size: 10px; font-weight: 600; letter-spacing: 0.04em; text-transform: uppercase; white-space: nowrap;
          color: var(--amber); background: rgba(217,119,6,0.08); border-radius: 5px; padding: 2px 7px;
        }
        .ex-tag--exercise { color: var(--accent-2); background: var(--accent-glow); }
        .ex-answer {
          margin: 0 14px 4px 46px; padding: 10px 12px; border-radius: 9px; background: rgba(22,163,74,0.06);
          border-left: 3px solid rgba(22,163,74,0.5); display: flex; flex-direction: column; gap: 8px;
        }
        .ex-answer-text { margin: 0; white-space: pre-wrap; font-size: 13.5px; color: var(--text); line-height: 1.55; }
        .ex-answer-foot { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 12px; }
        .ex-model { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; color: var(--text-3); }
        .ex-check { margin: 0; display: flex; align-items: center; gap: 5px; font-size: 11.5px; color: var(--amber); }
        .ex-reveal {
          display: inline-flex; align-items: center; gap: 3px; margin: 0 0 8px 40px; padding: 4px 6px; border: none;
          background: none; border-radius: 6px; font: inherit; font-size: 12px; font-weight: 500; color: var(--accent-2);
          cursor: pointer;
        }
        .ex-reveal:hover { background: var(--accent-glow); }
        @media (max-width: 560px) {
          .ex-head { flex-direction: column; align-items: flex-start; }
          .ex-suggest { flex-wrap: wrap; }
          .ex-answer { margin-left: 14px; }
          .ex-reveal { margin-left: 8px; }
        }
      `}</style>
    </div>
  );
}
