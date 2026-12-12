import React, { useCallback, useEffect, useState } from "react";
import { Check, Download, Loader2, X } from "lucide-react";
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
export function ProgressSection() {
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
  const tried = (n) => Boolean(n.answers || n.cards_known || n.cards_to_review);
  return (
    <>
      <p className="sp-lead">
        {t("What your answers to “Test me” say about each notion of your documents. A bar appears after two answers on a notion.")}
      </p>
      {!documents.length && <p className="st-note">{t("No document read yet.")}</p>}
      {documents.map(doc => {
        const active = doc.notions.filter(tried);
        return (
          <details key={doc.drive_id} className="st-card lp-doc" open={active.length > 0} data-testid={`progress-${doc.drive_id}`}>
            <summary>
              <span className="st-card-title">{doc.name}</span>
              <span className="st-note">{t("{n} notions tested", { n: active.length })} · {t("{n} notions", { n: doc.notions.length })}</span>
            </summary>
            <ul className="lp-notions">
              {doc.notions.map(n => (
                <li key={n.notion} className={`lp-notion${tried(n) ? "" : " lp-notion--untried"}`}>
                  <span className="lp-notion-name" dir="auto">{n.notion}</span>
                  {n.mastery != null ? (
                    <span className="lp-bar" role="meter" aria-valuemin={0} aria-valuemax={100}
                          aria-valuenow={Math.round(n.mastery * 100)} aria-label={t("Mastery of {notion}", { notion: n.notion })}>
                      <span style={{ inlineSize: `${Math.round(n.mastery * 100)}%` }} />
                    </span>
                  ) : <span className="lp-bar lp-bar--empty" aria-hidden="true" />}
                  <span className="st-note lp-notion-meta">
                    {n.answers > 0 ? t("{correct} right out of {n}", { correct: n.correct, n: n.answers }) : t("Not tested yet")}
                    {(n.cards_known > 0 || n.cards_to_review > 0)
                      && ` · ${t("{knew} known · {review} to review", { knew: n.cards_known, review: n.cards_to_review })}`}
                  </span>
                </li>
              ))}
            </ul>
          </details>
        );
      })}
    </>
  );
}
