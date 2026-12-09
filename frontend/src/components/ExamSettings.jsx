import React, { useState } from "react";
import { Lightbulb, X } from "lucide-react";
import { useT } from "../i18n";

const last = (path) => path.split("/").pop();

// A file's exam settings, opened from its row: whether it is a past exam and,
// if so, the course it is for (by default the folder it is filed in; another
// folder, a file or none can be chosen). An exam with no course can ask for a
// suggestion (the folder whose words are closest), used on a click.
export default function ExamSettings({ file, folders, courseFiles, onMarkExam, onChange, suggest, onClose }) {
  const t = useT();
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
    <div className="exs" role="group" aria-label={t("Exam settings of {name}", { name: file.name })}>
      <div className="exs-row">
        <label className="exs-label" htmlFor={`exs-${file.drive_id}`}>{t("Past exam")}</label>
        <button id={`exs-${file.drive_id}`} role="switch" aria-checked={Boolean(file.exam)}
                className={`exs-switch${file.exam ? " exs-switch--on" : ""}`} onClick={() => onMarkExam(file, !file.exam)}>
          <span />
        </button>
        <button className="exs-close" onClick={onClose} title={t("Close")} aria-label={t("Close")}><X size={12} /></button>
      </div>
      {file.exam ? (
        <>
          <div className="exs-row">
            <label className="exs-label" htmlFor={`exs-course-${file.drive_id}`}>{t("Course")}</label>
            <select id={`exs-course-${file.drive_id}`} className="exs-select" value={value}
                    onChange={(e) => change(e.target.value)}>
              <option value="auto">{file.exam_folder ? t("Its folder ({name})", { name: last(file.exam_folder) }) : t("Its folder (none: at the root)")}</option>
              {folders.length > 0 && (
                <optgroup label={t("Folders")}>
                  {folders.map(f => <option key={f} value={`folder:${f}`}>{f}</option>)}
                </optgroup>
              )}
              {courseFiles.length > 0 && (
                <optgroup label={t("Files")}>
                  {courseFiles.map(f => <option key={f.drive_id} value={`file:${f.drive_id}`}>{f.name}</option>)}
                </optgroup>
              )}
              <option value="none">{t("No course")}</option>
            </select>
          </div>
          {!file.exam_for && suggest && (
            <div className="exs-row exs-row--suggest">
              {suggestion === undefined ? (
                <button className="exs-suggest" onClick={ask} disabled={busy}>
                  <Lightbulb size={12} /> {busy ? t("Looking…") : t("Suggest a course")}
                </button>
              ) : suggestion ? (
                <button className="exs-suggest exs-suggest--use"
                        onClick={() => onChange(file, { type: "folder", id: suggestion.id })}>
                  <Lightbulb size={12} /> {t("Use {name}", { name: suggestion.name })}
                </button>
              ) : (
                <span className="exs-none">{t("No clear match: choose one above.")}</span>
              )}
            </div>
          )}
          <p className="exs-help">{t("Exam questions on this course follow its style.")}</p>
        </>
      ) : (
        <p className="exs-help">{t("Turn on if this file is a past exam, a test or an answer key.")}</p>
      )}
    </div>
  );
}
