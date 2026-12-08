import React, { useState } from "react";

const last = (path) => path.split("/").pop();

// The course a past exam is for: by default the folder it is filed in; the
// user can choose another folder, a file, or none. An exam with no course can
// ask for a suggestion (the folder whose words are closest), used on a click.
export default function ExamCourse({ file, folders, courseFiles, onChange, suggest }) {
  const [suggestion, setSuggestion] = useState(undefined);     // undefined: not asked; null: no clear match
  const [busy, setBusy] = useState(false);
  const value = file.exam_for_auto ? "auto" : file.exam_for ? `${file.exam_for.type}:${file.exam_for.id}` : "none";

  const change = (v) => {
    if (v === "auto" || v === "none") onChange(file, { type: v });
    else {
      const [type, ...rest] = v.split(":");
      onChange(file, { type, id: rest.join(":") });
    }
  };
  const ask = async () => {
    setBusy(true);
    try {
      setSuggestion((await suggest(file.drive_id)).suggestion);
    } catch {
      setSuggestion(null);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="exam-course">
      <span>Exam for</span>
      <select value={value} onChange={(e) => change(e.target.value)} aria-label={`Course of ${file.name}`}>
        <option value="auto">{file.exam_folder ? `its folder: ${last(file.exam_folder)}` : "no course yet (not in a folder)"}</option>
        {folders.map(f => <option key={f} value={`folder:${f}`}>{f}</option>)}
        {courseFiles.map(f => <option key={f.drive_id} value={`file:${f.drive_id}`}>{f.name}</option>)}
        <option value="none">no course</option>
      </select>
      {!file.exam_for && suggest && (
        suggestion === undefined ? (
          <button className="exam-course-btn" onClick={ask} disabled={busy}>{busy ? "Looking…" : "Suggest"}</button>
        ) : suggestion ? (
          <button className="exam-course-btn" onClick={() => onChange(file, { type: "folder", id: suggestion.id })}>
            Use {suggestion.name}
          </button>
        ) : (
          <span className="exam-course-none">No clear match: choose one.</span>
        )
      )}
    </div>
  );
}
