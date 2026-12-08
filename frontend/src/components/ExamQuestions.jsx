import React, { useState } from "react";
import { Eye, EyeOff, GraduationCap } from "lucide-react";

// Probable exam questions: try to answer, then show the expected answer and
// the page that states it. A question modelled on a past exam says so; which
// page, only with the answer (that page holds the answer key).
const samePage = (a, b) => a && b && a.file === b.file && a.page === b.page;

export default function ExamQuestions({ questions, examFiles = [], suggestions = [], onAddExam, disabled, renderSource }) {
  const [shown, setShown] = useState({});
  const allShown = questions.every((_, i) => shown[i]);
  const showAll = () => setShown(allShown ? {} : Object.fromEntries(questions.map((_, i) => [i, true])));
  return (
    <div className="ex">
      <p className="ex-basis">
        <GraduationCap size={13} />
        {examFiles.length
          ? <>Written from the course and the past exams: {examFiles.map(f => f.replace(/\.[a-z0-9]+$/i, "")).join(", ")}.</>
          : <>No past exam among these documents: written from the course only. Mark your past exams in DOCUMENTS.</>}
      </p>
      {suggestions.map(exam => (
        // An exam of this course outside the chosen documents: never used without the user's click
        <p key={exam.drive_id} className="ex-suggest">
          A past exam of this course is in your library: <strong>{exam.name.replace(/\.[a-z0-9]+$/i, "")}</strong>.
          {onAddExam && (
            <button className="edit-btn edit-btn--primary" onClick={() => onAddExam(exam)} disabled={disabled}>
              Add it to this conversation and write again
            </button>
          )}
        </p>
      ))}
      {questions.map((q, i) => (
        <div key={i} className="ex-q">
          <p className="ex-question"><span className="ex-n">{i + 1}</span>{q.question}</p>
          {(q.from_exam || q.kind === "exercise") && (
            <div className="ex-past">
              {q.kind === "exercise" && <span className="ex-tag ex-tag--exercise">Exercise</span>}
              {q.from_exam && <span className="ex-tag">Like a past exam</span>}
            </div>
          )}
          {shown[i] ? (
            <div className="ex-answer">
              <span className="ex-answer-text">{q.answer}</span>
              {q.kind === "exercise" && <span className="ex-check">Generated solution: check the steps.</span>}
              {renderSource(q.source)}
              {q.from_exam && (
                // Shown with the answer only: the past exam page holds its answer key
                samePage(q.from_exam, q.source)
                  ? <span className="ex-model">Modelled on this past exam page</span>
                  : <span className="ex-model">Modelled on {renderSource(q.from_exam)}</span>
              )}
            </div>
          ) : (
            <button className="edit-btn ex-show" onClick={() => setShown(s => ({ ...s, [i]: true }))}>
              <Eye size={11} /> Show the answer
            </button>
          )}
        </div>
      ))}
      <div className="ex-actions">
        <button className="edit-btn" onClick={showAll}>
          {allShown ? <><EyeOff size={11} /> Hide the answers</> : <><Eye size={11} /> Show all the answers</>}
        </button>
      </div>
      <style>{`
        .ex { display: flex; flex-direction: column; gap: 14px; }
        .ex-basis { display: flex; align-items: center; gap: 6px; font-size: 12px; color: var(--text-3); }
        .ex-q { display: flex; flex-direction: column; gap: 6px; align-items: flex-start; }
        .ex-question { font-weight: 600; color: var(--text); display: flex; gap: 8px; align-items: baseline; }
        .ex-n {
          flex-shrink: 0; min-width: 20px; height: 20px; border-radius: 10px; background: var(--accent); color: white;
          font-size: 11px; display: inline-flex; align-items: center; justify-content: center;
        }
        .ex-past { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; margin-left: 28px; }
        .ex-tag {
          font-size: 10.5px; font-weight: 600; letter-spacing: 0.04em; text-transform: uppercase; color: var(--amber);
          background: rgba(217,119,6,0.08); border: 1px solid rgba(217,119,6,0.25); border-radius: 5px; padding: 1px 6px;
        }
        .ex-tag--exercise { color: var(--accent-2); background: var(--accent-glow); border-color: var(--accent); }
        .ex-answer-text { white-space: pre-wrap; }
        .ex-suggest {
          display: flex; flex-wrap: wrap; align-items: center; gap: 6px 10px; font-size: 12.5px; color: var(--text-2);
          background: rgba(217,119,6,0.06); border: 1px solid rgba(217,119,6,0.25); border-radius: 9px; padding: 8px 12px;
        }
        .ex-suggest .edit-btn { padding: 3px 10px; }
        .ex-check { font-size: 11.5px; font-style: italic; color: var(--amber); }
        .ex-model { display: inline-flex; align-items: center; gap: 6px; font-size: 12px; color: var(--text-3); }
        .ex-answer {
          display: flex; flex-direction: column; align-items: flex-start; gap: 6px; margin-left: 28px;
          font-size: 13.5px; color: var(--text-2); background: rgba(22,163,74,0.06); padding: 8px 12px; border-radius: 9px;
        }
        .ex-show, .ex-actions .edit-btn { display: inline-flex; align-items: center; gap: 4px; padding: 3px 10px; }
        .ex-show { margin-left: 28px; }
      `}</style>
    </div>
  );
}
