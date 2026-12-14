import React, { useContext, useMemo, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import {
  AlertTriangle, Check, ChevronDown, ChevronRight, ChevronUp, Copy, Cpu, ExternalLink, FileText, Library, Pencil, SearchX,
  CircleCheck, CircleX, RotateCcw, ThumbsDown, ThumbsUp, User, X, BookCheck, BookOpen, BookX, Lightbulb, Sparkles,
  Footprints, Feather, ListChecks, MessageCircleQuestion, ClipboardCheck,
} from "lucide-react";
import { driveUrl } from "../api";
import { VIEWABLE_FORMATS, ViewerContext } from "../viewerContext";
import Flashcards from "./Flashcards";
import ExamQuestions from "./ExamQuestions";
import { HintButton, HintNotes } from "./StudyHints";
import MindMap from "./MindMap";
import { TutorAvatar } from "./Brand";
import { Notice } from "./States";
import ExportMenu from "./ExportMenu";
import { t, useT } from "../i18n";
import { skillName } from "../skills";
import { LearnedNotice, MemoryRecap } from "./LearnerProfile";

// One chip per cited page (two excerpts of the same page give one chip,
// whose passages are all highlighted in the viewer)
function uniquePages(sources) {
  const byPage = new Map();
  for (const s of sources) {
    const key = `${s.drive_id || s.file}:${s.page}`;
    const page = byPage.get(key) || { ...s, excerpts: [] };
    if (s.excerpt) page.excerpts.push(s.excerpt);
    byPage.set(key, page);
  }
  return [...byPage.values()];
}

// "[Cours.pdf, Page 12]" written by the backend after each sentence -> numbered marker
// rendered as a small badge (the full reference stays in the copied text)
const CITATION_RE = /\[([^[\]]+?), (?:Page|Slide) (\d+)\]/g;

// "... its process [1][2]." -> "... its process. [1][2]": a full stop never wraps alone after the badges
const MARKERS_BEFORE_STOP = /[^\S\n]*((?:[^\S\n]*\[\d+\]\(#source-\d+\))+)[^\S\n]*([.,;:!?])(?=\s|$)/g;

export function withCitationMarkers(content, pages) {
  if (!pages.length) return content;
  const index = new Map(pages.map((s, i) => [`${s.file}:${s.page}`, i + 1]));
  return content.replace(CITATION_RE, (match, file, page) => {
    const n = index.get(`${file}:${page}`);
    return n ? `[${n}](#source-${n})` : match;
  }).replace(MARKERS_BEFORE_STOP, (_, markers, stop) => `${stop} ${markers.trim()}`);
}

const unitOf = (src) => (src.format === "pptx" || src.format === "gslides" ? "slide" : "page");
// "slide 4", "page 12" in the language of the interface
const whereOf = (src) => (unitOf(src) === "slide" ? t("slide {n}", { n: src.page }) : t("page {n}", { n: src.page }));
const openAt = (src) => t("Open \"{file}\" at {where}, passage highlighted", { file: src.file, where: whereOf(src) });

function SourceChip({ src, n, highlighted }) {
  const openViewer = useContext(ViewerContext);
  const unit = unitOf(src) === "slide" ? t("slide") : t("p.");
  const label = (src.file || t("Document")).replace(/\.[a-z0-9]+$/i, "");
  const inViewer = Boolean(src.drive_id && openViewer && VIEWABLE_FORMATS.has(src.format));
  const open = !src.drive_id ? undefined
    : inViewer ? () => openViewer(src)
    : () => window.open(driveUrl(src.drive_id), "_blank", "noopener");
  return (
    <button
      className={`source-chip ${open ? "" : "source-chip--static"} ${highlighted ? "source-chip--flash" : ""}`}
      onClick={open}
      title={inViewer ? openAt(src)
        : src.drive_id ? t("Open \"{file}\" in Google Drive ({where})", { file: src.file, where: whereOf(src) }) : src.file}
    >
      <span className="source-num">{n}</span>
      <FileText size={12} className="source-chip-icon" />
      <span className="source-file">{label}</span>
      {src.page != null && <span className="source-page">{unit} {src.page}</span>}
      {src.ocr && <span className="source-ocr" title={t("Scanned page: its text was read by OCR")}>OCR</span>}
      {open && !inViewer && <ExternalLink size={10} className="source-open" />}
    </button>
  );
}

// A refusal that came close: the closest passages, to read and rephrase with the course's words
function NearPassages({ items }) {
  const openViewer = useContext(ViewerContext);
  return (
    <div className="near">
      <span className="near-label">{t("The closest passages, not enough to answer. Their wording may help you rephrase:")}</span>
      <div className="near-list">
        {items.map((s, i) => {
          const inViewer = Boolean(s.drive_id && openViewer && VIEWABLE_FORMATS.has(s.format));
          const open = !s.drive_id ? undefined
            : inViewer ? () => openViewer({ ...s, excerpts: s.excerpt ? [s.excerpt] : [] })
            : () => window.open(driveUrl(s.drive_id), "_blank", "noopener");
          return (
            <button key={i} className="near-item" onClick={open} disabled={!open}
                    title={inViewer ? openAt(s) : s.file}>
              <span className="near-title">{s.title}</span>
              <span className="near-where">
                {(s.file || "").replace(/\.[a-z0-9]+$/i, "")}{s.page != null && ` · ${unitOf(s) === "slide" ? t("slide") : t("p.")} ${s.page}`}
              </span>
            </button>
          );
        })}
      </div>
    </div>
  );
}

// The name of the skill that wrote a result (a built-in one in the language of the interface)
const studyLabel = (study, fallback) => skillName(study.skill || { id: study.kind }) || fallback;
// Title of an exported result: the skill and what it was about, or the question answered
const exportTitle = (message) => {
  const study = message.study;
  if (study) return `${studyLabel(study, t("Result"))} · ${study.topic || t("documents of the conversation")}`;
  return message.question || t("OStudy answer");
};
const pageIndex = (pages, src) => pages.findIndex(p => (p.drive_id || p.file) === (src.drive_id || src.file) && p.page === src.page);
// The chip of a card or a question: same number as in the list of sources
const chipFor = (pages, src) => {
  const n = pageIndex(pages, src);
  return <SourceChip src={{ ...(n >= 0 ? pages[n] : src) }} n={n >= 0 ? n + 1 : "·"} />;
};
const fileName = (topic) => ["flashcards", ...(topic || "").normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase()
  .split(/[^a-z0-9]+/).filter(Boolean).slice(0, 6)].join("-");

// A quiz: pick a choice to see if it is right, why, and the page it comes from
// onAnswer: a quiz checked by the server (the tutor's "test me"): the answers arrive once a choice is sent,
// the first choice stays (no starting again). Otherwise the answers are in the quiz, checked here.
// onHint(question): a hint before choosing, kept under the question.
function Quiz({ questions, pages, onAnswer, onHint }) {
  const t = useT();
  const graded = Boolean(onAnswer);
  const [local, setLocal] = useState({});
  const [sending, setSending] = useState(null);
  const picked = graded
    ? Object.fromEntries(questions.flatMap((q, i) => (q.picked != null ? [[i, q.picked]] : [])))
    : local;
  const choose = (i, c) => {
    if (!graded) { setLocal(p => ({ ...p, [i]: c })); return; }
    setSending(i);
    Promise.resolve(onAnswer(i, c)).finally(() => setSending(null));
  };
  const answered = Object.keys(picked).length;
  const score = questions.filter((q, i) => picked[i] === q.answer).length;
  const pageOf = (src) => pages.findIndex(p => (p.drive_id || p.file) === (src.drive_id || src.file) && p.page === src.page);
  return (
    <div className="quiz">
      {questions.map((q, i) => {
        const done = picked[i] !== undefined;
        const n = pageOf(q.source);
        return (
          <div key={i} className="quiz-q">
            <p className="quiz-question"><span className="quiz-n">{i + 1}</span>{q.question}</p>
            <div className="quiz-choices">
              {q.choices.map((choice, c) => {
                // The right answer in green with a check, the student's wrong pick in red with a cross
                const right = done && c === q.answer, wrong = done && !right && c === picked[i];
                const state = !done ? "" : right ? " os-choice--correct quiz-choice--right"
                  : wrong ? " os-choice--wrong quiz-choice--wrong" : " quiz-choice--off";
                return (
                  <button key={c} className={`os-choice quiz-choice${state}`} disabled={done || sending === i}
                          onClick={() => choose(i, c)}>
                    <span className="os-choice-key">{String.fromCharCode(65 + c)}</span>
                    <span className="quiz-choice-text">{choice}</span>
                    {right && <Check className="os-choice-mark" aria-label={t("Right answer")} />}
                    {wrong && <X className="os-choice-mark" aria-label={t("Your answer, wrong")} />}
                  </button>
                );
              })}
            </div>
            <HintNotes hints={q.hints} />
            {!done && <HintButton count={q.hints?.length} most={1} onHint={onHint && (() => onHint(i))} disabled={sending === i} />}
            {done && (
              <div className={`os-verdict quiz-feedback ${picked[i] === q.answer ? "quiz-feedback--right" : "quiz-feedback--wrong"}`}
                   role="status">
                {picked[i] === q.answer ? <CircleCheck /> : <CircleX />}
                <div className="quiz-feedback-body">
                  <span>
                    <strong>{picked[i] === q.answer ? t("Right.") : t("Not quite: the answer is {letter}.", { letter: String.fromCharCode(65 + q.answer) })}</strong>{" "}
                    {q.explanation}
                  </span>
                  <SourceChip src={{ ...(n >= 0 ? pages[n] : q.source) }} n={n >= 0 ? n + 1 : "·"} />
                </div>
              </div>
            )}
          </div>
        );
      })}
      <div className="quiz-score">
        {answered === questions.length ? t("Score: {score} / {n}", { score, n: questions.length }) : t("{answered} / {n} answered", { answered, n: questions.length })}
        {answered > 0 && !graded && (
          <button className="edit-btn" onClick={() => setLocal({})}><RotateCcw size={11} /> {t("Start again")}</button>
        )}
      </div>
    </div>
  );
}

// Thumbs up / down under an answer; thumbs down opens an optional comment.
// Clicking the chosen thumb again removes the rating.
function Rating({ message, onRate }) {
  const t = useT();
  const rating = message.feedback?.rating || null;
  const [commenting, setCommenting] = useState(false);
  const [comment, setComment] = useState(message.feedback?.comment || "");
  const rate = (value) => {
    const next = rating === value ? null : value;
    onRate(message, next, next === "down" ? comment : null);
    setCommenting(next === "down");
  };
  const send = () => { onRate(message, "down", comment.trim()); setCommenting(false); };
  return (
    <>
      <span className={`rating${rating ? " rating--set" : ""}`}>
        <button className={`copy-btn rate-btn${rating === "up" ? " rate-btn--on" : ""}`} onClick={() => rate("up")}
                title={rating === "up" ? t("Remove your rating") : t("Good answer")} aria-pressed={rating === "up"}>
          <ThumbsUp size={12} />
        </button>
        <button className={`copy-btn rate-btn${rating === "down" ? " rate-btn--on rate-btn--down" : ""}`}
                onClick={() => rate("down")} title={rating === "down" ? t("Remove your rating") : t("Bad answer")}
                aria-pressed={rating === "down"}>
          <ThumbsDown size={12} />
        </button>
      </span>
      {commenting && (
        <div className="rate-form">
          <textarea className="rate-text" dir="auto" value={comment} onChange={(e) => setComment(e.target.value)} rows={2}
                    maxLength={2000} autoFocus placeholder={t("What was wrong? (optional, e.g. the answer is on page 12)")} />
          <p className="rate-note">{t("Your question and this answer are kept to become a test question, reviewed before use.")}</p>
          <div className="edit-actions">
            <button className="edit-btn" onClick={() => setCommenting(false)}>{t("Skip")}</button>
            <button className="edit-btn edit-btn--primary" onClick={send} disabled={!comment.trim()}>{t("Send")}</button>
          </div>
        </div>
      )}
    </>
  );
}

// Tutor mode: where the answer comes from, decided by the server (never written by the model).
// The icon carries the meaning as well as the colour.
const VERDICTS = {
  in_course: { icon: BookCheck, tone: "course", label: () => t("In your course") },
  partial: { icon: BookOpen, tone: "course", label: () => t("Partly in your course") },
  not_in_course: { icon: BookX, tone: "general", label: () => t("Not in your course") },
  not_in_selection: { icon: BookX, tone: "general", label: () => t("Not in the documents chosen for this conversation") },
  no_documents: { icon: BookX, tone: "general", label: () => t("No documents yet") },
};

export function VerdictLine({ verdict, pages }) {
  useT();   // shown again when the language changes
  const v = VERDICTS[verdict];
  if (!v) return null;
  const where = verdict === "in_course" || verdict === "partial"
    ? [...new Set(pages.map(whereOf))].slice(0, 4).join(", ") : "";
  return (
    <p className={`verdict verdict--${v.tone}`} data-testid="verdict">
      {React.createElement(v.icon, { size: 14, "aria-hidden": true })}
      <span>{v.label()}{where && <span className="verdict-where"> · {where}</span>}</span>
    </p>
  );
}

// The course block (cited), the general block (blue box, announced) and the question put to the
// student (teal note), in the order the answer gives them
function Segments({ segments, pages, components }) {
  const t = useT();
  return segments.map((segment, k) => (segment.kind === "ask" ? (
    <p key={k} className="ask-note" dir="auto">
      <MessageCircleQuestion size={14} aria-hidden="true" />
      <span>{segment.text}</span>
    </p>
  ) : segment.kind === "general" ? (
    <aside key={k} className="general-box" aria-label={t("General explanation, not in your course")}>
      <p className="general-label"><Lightbulb size={13} aria-hidden="true" />{t("General explanation, not in your course")}</p>
      <div dir="auto" className="md-dir">
        <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>{segment.text}</ReactMarkdown>
      </div>
    </aside>
  ) : (
    <div key={k} dir="auto" className="md-dir">
      <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>
        {withCitationMarkers(segment.text, pages)}
      </ReactMarkdown>
    </div>
  )));
}

// Quick-reply buttons under the tutor's last answer; "next hint" only while an exercise is in progress
export const MOVES = [
  { id: "simpler", icon: Feather, label: () => t("Simpler") },
  { id: "example", icon: ListChecks, label: () => t("An example") },
  { id: "next_hint", icon: Footprints, label: () => t("Next hint"), exercise: true },
  { id: "test_me", icon: ClipboardCheck, label: () => t("Test me") },
];
export const LAST_RUNG = 5;

function MoveButtons({ message, onMove, disabled }) {
  useT();
  const state = message.tutor_state;
  const exercise = Boolean(state?.exercise_id) && !state.solved;
  // The notion looks known, or an exam is near (decided by the server): "test me" comes first, put forward
  const suggested = Boolean(message.suggest_test);
  const moves = MOVES.filter(m => !m.exercise || exercise);
  const ordered = suggested ? [...moves.filter(m => m.id === "test_me"), ...moves.filter(m => m.id !== "test_me")] : moves;
  return (
    <div className="moves" role="group" aria-label={t("Continue")}>
      {suggested && <span className="move-suggest" data-testid="suggest-test">{t("A good moment to check what you know.")}</span>}
      {ordered.map(m => (
        <button key={m.id} className={`move-btn${suggested && m.id === "test_me" ? " move-btn--suggested" : ""}`}
                onClick={() => onMove(m.id, m.label())} disabled={disabled}>
          {React.createElement(m.icon, { size: 12, "aria-hidden": true })} {m.label()}
        </button>
      ))}
    </div>
  );
}

// Where the student is in the exercise (no verdict on a hint or a check)
function MoveLine({ message }) {
  useT();
  const state = message.tutor_state;
  if (message.policy === "hint" && state?.rung) {
    return (
      <p className="move-line" data-testid="move-line">
        <Footprints size={13} aria-hidden="true" />
        {state.rung >= LAST_RUNG ? t("Solution") : t("Hint {n} of {total}", { n: state.rung, total: LAST_RUNG })}
      </p>
    );
  }
  if (message.policy === "check" && state) {
    return (
      <p className={`move-line${state.solved ? " move-line--solved" : ""}`} data-testid="move-line">
        {state.solved ? <CircleCheck size={13} aria-hidden="true" /> : <RotateCcw size={13} aria-hidden="true" />}
        {state.solved ? t("Exercise solved") : t("Attempt {n}", { n: state.attempts })}
      </p>
    );
  }
  return null;
}

const BASE_COMPONENTS = {
  // react-markdown 9 no longer passes `inline` : a block is a <pre>, everything else is inline code
  pre({ children }) { return <pre className="code-block">{children}</pre>; },
  code({ className, children }) { return <code className={className || "inline-code"}>{children}</code>; },
  table({ children }) { return <div className="md-table-wrap"><table className="md-table">{children}</table></div>; },
  p({ children }) { return <p className="md-p">{children}</p>; },
  ul({ children }) { return <ul className="md-ul">{children}</ul>; },
  ol({ children }) { return <ol className="md-ol">{children}</ol>; },
  li({ children }) { return <li className="md-li">{children}</li>; },
  strong({ children }) { return <strong className="md-strong">{children}</strong>; },
  blockquote({ children }) { return <blockquote className="md-quote">{children}</blockquote>; },
  h1({ children }) { return <h1 className="md-h">{children}</h1>; },
  h2({ children }) { return <h2 className="md-h md-h2">{children}</h2>; },
  h3({ children }) { return <h3 className="md-h md-h3">{children}</h3>; },
};

// What part of the course a result was written from, and the button for the
// next part: part after part, every page of the course gets read
// A summary, revision sheet or mind map: quick (passages across the course) or
// full (every page); a quick one offers the full one
function WholeCoverage({ study, disabled, onStudy }) {
  const { pages_read: read, pages_total: total, depth } = study.coverage;
  const t = useT();
  const what = studyLabel(study, t("Summary")).toLowerCase();
  // "résumé en version complète…" starts the sentence: its first letter up
  const cap = (text) => text.charAt(0).toUpperCase() + text.slice(1);
  if (depth === "full") {
    return <p className="study-coverage">{cap(t("Full {what}: every page read ({total}).", { what, total }))}</p>;
  }
  if (read >= total) return null;
  return (
    <div className="study-coverage study-coverage--parts">
      <span className="study-coverage-text">
        {cap(t("Quick {what} from {read} of {total} pages, taken across the whole course.", { what, read, total }))}
      </span>
      {onStudy && study.skill && (
        <button className="study-next" onClick={() => onStudy(study.skill, study.topic, { depth: "full" })}
                disabled={disabled} title={t("Reads every page once (a few minutes the first time), then writes")}>
          {cap(t("Full {what}", { what }))} <ChevronRight size={13} className="flip-rtl" />
        </button>
      )}
    </div>
  );
}

// Quiz, flashcards, exam questions: each set is taken across the whole course,
// the next one from other pages, until every page has been used
const PRACTICE = { quiz: "questions", exam: "questions", flashcards: "cards" };

function PracticeCoverage({ study, disabled, onStudy }) {
  const { part, parts, pages_read: read, pages_total: total } = study.coverage;
  if (parts <= 1) return null;
  const t = useT();
  const cards = PRACTICE[study.kind] === "cards";
  const next = () => onStudy(study.skill, study.topic, { part: part + 1, ...(study.count ? { count: study.count } : {}) });
  return (
    <div className="study-coverage study-coverage--parts">
      <span className="study-progress" aria-hidden="true"><span style={{ width: `${(100 * part) / parts}%` }} /></span>
      <span className="study-coverage-text">
        {cards ? t("These cards use {read} of {total} pages, taken across the whole course.", { read, total })
          : t("These questions use {read} of {total} pages, taken across the whole course.", { read, total })}
        {part === parts && ` ${t("Every page has now been used.")}`}
      </span>
      {part < parts && onStudy && study.skill && (
        <button className="study-next" onClick={next} disabled={disabled} title={t("From pages not used yet")}>
          {cards ? t("More cards") : t("More questions")} <ChevronRight size={13} className="flip-rtl" />
        </button>
      )}
    </div>
  );
}

export function StudyCoverage({ study, disabled, onStudy }) {
  const t = useT();
  if (study.coverage.depth) return <WholeCoverage study={study} disabled={disabled} onStudy={onStudy} />;
  if (PRACTICE[study.kind]) return <PracticeCoverage study={study} disabled={disabled} onStudy={onStudy} />;
  const { part, parts, pages_read: read, pages_total: total, spread } = study.coverage;
  if (parts <= 1) {
    return read < total ? <p className="study-coverage">{t("Written from {read} of {total} pages.", { read, total })}</p> : null;
  }
  const next = () => onStudy(study.skill, study.topic, { part: part + 1, ...(study.count ? { count: study.count } : {}) });
  return (
    <div className="study-coverage study-coverage--parts">
      <span className="study-progress" aria-hidden="true"><span style={{ width: `${(100 * part) / parts}%` }} /></span>
      <span className="study-coverage-text">
        {spread ? t("Part {part} of {parts} · {read} of {total} pages, taken across the whole course.", { part, parts, read, total })
          : t("Part {part} of {parts} · {read} of {total} pages.", { part, parts, read, total })}
        {part === parts && ` ${t("Last part: every page has been read.")}`}
      </span>
      {part < parts && onStudy && study.skill && (
        <button className="study-next" onClick={next} disabled={disabled}>
          {t("Next part")} <ChevronRight size={13} className="flip-rtl" />
        </button>
      )}
    </div>
  );
}

export default function MessageBubble({ message, onAskDirect, onSearchAll, onExplainAnyway, onMove, onQuizAnswer, onExamAnswer, onHint, onLearned, onOpenMemory, onFlashcardMark, onEditQuestion, onRate, onStudy, onAddExam, hasFollowUps, disabled }) {
  const t = useT();
  const [copied, setCopied] = useState(false);
  const [showSources, setShowSources] = useState(false);
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(message.content);
  const [highlighted, setHighlighted] = useState(null);
  const isUser = message.role === "user";
  const pages = useMemo(() => uniquePages(message.sources || []), [message.sources]);
  const canAskDirect = message.refused && message.mode === "rag" && message.question && onAskDirect;
  // Searched only in the conversation's documents: the same question can be asked in all of them
  const scope = !message.role || message.role === "assistant" ? message.scope : null;
  const canSearchAll = message.refused && scope && !scope.searched_all && message.question && onSearchAll;
  const scopeNames = scope ? scope.items.map(i => i.name).join(", ") : "";
  const tutor = !isUser && message.mode === "tutor";
  // Tutor, the chosen documents do not cover the question: a general explanation all the same
  const canExplainAnyway = tutor && message.verdict === "not_in_selection" && message.question && onExplainAnyway;
  // Tutor, outside the course: the short general explanation can be taken further in Direct mode
  const canGoDeeper = tutor && ["not_in_course", "no_documents"].includes(message.verdict) && !message.streaming
    && message.question && onAskDirect;
  const content = useMemo(() => withCitationMarkers(message.content, pages), [message.content, pages]);
  const components = useMemo(() => ({
    ...BASE_COMPONENTS,
    a({ href, children }) {
      const n = href?.startsWith("#source-") ? Number(href.slice(8)) : null;
      if (!n) return <a href={href} target="_blank" rel="noopener noreferrer">{children}</a>;
      const src = pages[n - 1];
      // Reveal the source list and point at the matching chip (the chip opens the file)
      const reveal = () => {
        setShowSources(true);
        setHighlighted(n);
        setTimeout(() => setHighlighted(h => (h === n ? null : h)), 1600);
      };
      return (
        <button className="cite" title={`${src.file}, ${whereOf(src)}`} onClick={reveal}>
          {n}
        </button>
      );
    },
  }), [pages]);

  const startEdit = () => { setDraft(message.content); setEditing(true); };
  const saveEdit = () => {
    const text = draft.trim();
    if (!text || disabled) return;
    setEditing(false);
    if (text !== message.content) onEditQuestion(message, text);
  };
  const handleEditKey = (e) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); saveEdit(); }
    if (e.key === "Escape") setEditing(false);
  };

  const handleCopy = () => {
    navigator.clipboard.writeText(message.content);
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  };

  const bubbleClass = isUser && editing ? "msg-bubble--editing"
    : isUser ? "msg-bubble--user"
    : message.error ? "msg-bubble--ai msg-bubble--error"
    : message.refused ? "msg-bubble--ai msg-bubble--refused"
    : "msg-bubble--ai";

  return (
    <div className={`msg-row ${isUser ? "msg-row--user" : "msg-row--ai"}`}>
      {!isUser && (
        <TutorAvatar className="msg-avatar--ai" />
      )}

      <div className="msg-body">
        <div className={`msg-bubble ${bubbleClass}${message.streaming ? " msg-bubble--streaming" : ""}`}
             aria-busy={message.streaming || undefined}>
          {isUser && editing ? (
            <div className="edit-box">
              <textarea
                className="edit-textarea"
                dir="auto"
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                onKeyDown={handleEditKey}
                rows={Math.min(8, Math.max(2, draft.split("\n").length))}
                autoFocus
              />
              {hasFollowUps && (
                <p className="edit-warning">{t("The answer and the messages after this question will be replaced.")}</p>
              )}
              <div className="edit-actions">
                <button className="edit-btn" onClick={() => setEditing(false)}>{t("Cancel")}</button>
                <button className="edit-btn edit-btn--primary" onClick={saveEdit} disabled={!draft.trim() || disabled}>
                  {t("Save & send")}
                </button>
              </div>
            </div>
          ) : isUser ? (
            <p dir="auto">{message.content}</p>
          ) : message.refused ? (
            <div className="refused">
              <div className="refused-body">
                <p className="refused-title"><SearchX size={16} className="refused-icon" aria-hidden="true" />{message.content}</p>
                {message.suggestions?.length > 0 && <NearPassages items={message.suggestions} />}
                {canSearchAll && (
                  <button className="ask-direct-btn" onClick={() => onSearchAll(message)} disabled={disabled}>
                    <Library size={12} /> {t("Search all my documents")}
                  </button>
                )}
                {canExplainAnyway && (
                  <span className="ask-direct">
                    <button className="ask-direct-btn" onClick={() => onExplainAnyway(message)} disabled={disabled}>
                      <Lightbulb size={12} /> {t("Explain anyway")}
                    </button>
                    <span className="ask-direct-hint">{t("A short general explanation, not from your course")}</span>
                  </span>
                )}
                {canAskDirect && (
                  <span className="ask-direct">
                    <button className="ask-direct-btn" onClick={() => onAskDirect(message.question)} disabled={disabled}>
                      <Cpu size={12} /> {t("Ask without my documents")}
                    </button>
                    <span className="ask-direct-hint">{t("General knowledge, no sources")}</span>
                  </span>
                )}
              </div>
            </div>
          ) : message.study?.kind === "quiz" && message.study.questions?.length ? (
            <Quiz questions={message.study.questions} pages={pages}
                  onAnswer={message.study.graded && onQuizAnswer ? (i, c) => onQuizAnswer(message, i, c) : undefined}
                  onHint={onHint && message.dbId ? (i) => onHint(message, i) : undefined} />
          ) : message.study?.kind === "mindmap" && message.study.mindmap?.branches?.length ? (
            <MindMap map={message.study.mindmap} renderSource={(src) => chipFor(pages, src)} />
          ) : message.study?.kind === "exam" && message.study.exam_questions?.length ? (
            <ExamQuestions questions={message.study.exam_questions} examFiles={message.study.exam_files}
                           suggestions={message.study.exam_suggestions || []} disabled={disabled}
                           onAddExam={onAddExam && ((exam) => onAddExam(message.study, exam))} draftKey={message.dbId}
                           onAnswer={onExamAnswer && message.dbId ? (i, text, seen) => onExamAnswer(message, i, text, seen) : undefined}
                           onHint={onHint && message.dbId ? (i) => onHint(message, i) : undefined}
                           renderSource={(src) => chipFor(pages, src)} />
          ) : message.study?.kind === "flashcards" && message.study.cards?.length ? (
            <Flashcards cards={message.study.cards} renderSource={(card) => chipFor(pages, card.source)}
                        marks={message.study.marks}
                        onMark={onFlashcardMark && message.dbId ? (card, mark) => onFlashcardMark(message, card, mark) : null}
                        name={fileName(message.study.topic)} />
          ) : message.segments?.length ? (
            <div className="tutor-answer">
              {message.verdict && <VerdictLine verdict={message.verdict} pages={pages} />}
              <MoveLine message={message} />
              <Segments segments={message.segments} pages={pages} components={components} />
              {message.suggestions?.length > 0 && <NearPassages items={message.suggestions} />}
              {canGoDeeper && (
                <span className="ask-direct">
                  <button className="ask-direct-btn" onClick={() => onAskDirect(message.question)} disabled={disabled}>
                    <Sparkles size={12} /> {t("Go deeper")}
                  </button>
                  <span className="ask-direct-hint">{t("A fuller answer in Direct mode: general knowledge, no sources")}</span>
                </span>
              )}
              {onMove && !message.streaming && !message.stopped && (
                <MoveButtons message={message} onMove={onMove} disabled={disabled} />
              )}
              {message.learned && onLearned && <LearnedNotice learned={message.learned} {...onLearned(message.learned)} />}
            </div>
          ) : (
            <div dir="auto" className="md-dir">
              {tutor && message.verdict && <VerdictLine verdict={message.verdict} pages={pages} />}
              <ReactMarkdown remarkPlugins={[remarkGfm]} components={components}>
                {content}
              </ReactMarkdown>
              {message.policy === "memory" && !message.streaming && <MemoryRecap onOpen={onOpenMemory} />}
            </div>
          )}
          {!isUser && message.study?.coverage ? (
            <StudyCoverage study={message.study} disabled={disabled} onStudy={onStudy} />
          ) : !isUser && message.study && message.study.passages_used < message.study.passages_total && (
            <p className="study-coverage">
              {t("Written from {used} of {total} passages, taken evenly across the documents. Type a topic before choosing a study tool to go deeper on one part.",
                 { used: message.study.passages_used, total: message.study.passages_total })}
            </p>
          )}
        </div>

        {!isUser && message.notice && (
          // Another provider answered (the chosen one used up its daily quota)
          <Notice tone="warning" title={t("Answered by a backup model")} className="msg-notice">{message.notice}</Notice>
        )}
        {!isUser && message.truncated && !message.streaming && (
          <Notice tone="warning" title={t("Answer cut short")} className="msg-notice">
            {t("It reached the length limit. Ask for the rest, or for a shorter answer.")}
          </Notice>
        )}

        {/* Copy, export, rating: once the answer is complete */}
        <div className="msg-meta" hidden={message.streaming}>
          {message.timestamp && <span className="msg-time">{message.timestamp}</span>}
          {message.stopped && (
            <span className="msg-badge msg-badge--stopped" title={t("You stopped this answer: it is not kept in the conversation")}>
              {t("Stopped · not saved")}
            </span>
          )}
          {!isUser && message.study && (
            <span className="msg-badge msg-badge--study">{studyLabel(message.study, t("Skill"))}</span>
          )}
          {!isUser && message.mode === "direct" && (
            <span className="msg-badge msg-badge--direct" title={t("Answered without your documents")}>{t("Direct")}</span>
          )}
          {!isUser && message.unsourced && (
            <span className="msg-badge msg-badge--unsourced" title={t("No valid citation: check this answer against your documents")}>
              <AlertTriangle size={11} /> {t("Unsourced")}
            </span>
          )}
          {!isUser && scope && (
            <span className={`msg-badge msg-badge--scope${scope.notice ? " msg-badge--scope-warn" : ""}`} role="note"
                  title={(scope.searched_all ? t("Searched in all documents") : t("Searched only in: {names}", { names: scopeNames }))
                         + (scope.notice ? `
${scope.notice}` : "")}>
              <Library size={11} />
              {scope.searched_all ? t("All documents") : t("{n} documents", { n: scope.file_count })}
            </span>
          )}
          {pages.length > 0 && (
            <button className="sources-toggle" onClick={() => setShowSources(v => !v)}>
              {showSources ? <ChevronUp size={12} /> : <ChevronDown size={12} />}
              {t("{n} sources", { n: pages.length })}
            </button>
          )}
          {!message.error && (
            <button className="copy-btn" onClick={handleCopy} title={t("Copy message")}>
              {copied ? <Check size={12} style={{ color: "var(--green)" }} /> : <Copy size={12} />}
            </button>
          )}
          {!isUser && !message.error && !message.refused && message.content && (
            <ExportMenu title={exportTitle(message)} content={message.content} sources={message.sources || []} />
          )}
          {!isUser && !message.error && message.dbId != null && onRate && <Rating message={message} onRate={onRate} />}
          {isUser && onEditQuestion && !editing && message.mode !== "study" && (
            <button className="copy-btn" onClick={startEdit} disabled={disabled} title={t("Edit question")}>
              <Pencil size={12} />
            </button>
          )}
        </div>
        {showSources && pages.length > 0 && (
          <div className="sources-list">
            {pages.map((src, k) => <SourceChip key={k} src={src} n={k + 1} highlighted={highlighted === k + 1} />)}
          </div>
        )}
      </div>

      {isUser && (
        <div className="msg-avatar msg-avatar--user">
          <User size={14} />
        </div>
      )}

      <style>{`
        .msg-meta[hidden] { display: none; }
        .msg-bubble--streaming > :last-child::after {
          content: ""; display: inline-block; width: 7px; height: 1em; margin-inline-start: 3px; vertical-align: -2px;
          border-radius: 2px; background: var(--teal); animation: msg-caret 1s steps(1) infinite;
        }
        @keyframes msg-caret { 50% { opacity: 0; } }
        .msg-badge.msg-badge--stopped { color: var(--text-3); border: 1px dashed var(--border-hi); background: none; }
        .msg-row {
          display: flex;
          gap: var(--space-3);
          align-items: flex-start;
          animation: os-msg-ai var(--dur-3) var(--ease-out) both;
        }
        .msg-row--user { animation-name: os-msg-user; }
        @keyframes slideUp {
          from { opacity:0; transform: translateY(12px); }
          to   { opacity:1; transform: translateY(0); }
        }

        .msg-avatar {
          width: 32px;
          height: 32px;
          border-radius: 10px;
          display: flex;
          align-items: center;
          justify-content: center;
          flex-shrink: 0;
          margin-top: 2px;
        }
        .msg-avatar--ai { margin-top: 2px; }
        .msg-avatar--user {
          background: var(--canvas-tint);
          border: 1px solid var(--hairline);
          color: var(--ink-3);
        }

        .msg-body { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 6px; }
        .msg-row--user .msg-body { align-items: flex-end; }

        .msg-bubble {
          max-width: 82%;
          padding: var(--space-3) var(--space-4);
          border-radius: var(--radius-lg);
          overflow-wrap: anywhere;
          font-size: 15px;
          line-height: 24px;
        }
        .msg-row--ai .msg-bubble { max-width: 100%; }
        .msg-bubble--user {
          background: var(--grad-ink);
          color: var(--on-ink);
          border-start-end-radius: 4px;
          box-shadow: var(--glow-ink);
          white-space: pre-wrap;
        }
        .msg-bubble--ai {
          background: var(--surface-ai);
          border: 1px solid var(--hairline);
          border-start-start-radius: 4px;
          color: var(--ink);
          font-size: 16px;
          line-height: 27px;
        }
        .msg-bubble--refused { background: var(--canvas); border: 1px dashed var(--hairline-strong); color: var(--ink-2); }
        .msg-bubble--error { background: var(--danger-soft); border-color: var(--danger-line); color: var(--red); }

        .refused { display: flex; gap: 10px; align-items: flex-start; }
        .refused-title { display: flex; align-items: flex-start; gap: var(--space-2); margin: 0; font-weight: 600; color: var(--ink); }
        .refused-icon { color: var(--ink-3); flex-shrink: 0; margin-top: 5px; }
        .refused-body { display: flex; flex-direction: column; align-items: flex-start; gap: var(--space-3); }
        .tutor-answer { display: flex; flex-direction: column; gap: var(--space-3); }
        .verdict { display: inline-flex; align-items: center; gap: 6px; margin: 0; font-size: 12.5px; font-weight: 600; }
        .verdict--course { color: var(--teal-strong); }
        .verdict--general { color: var(--blue); }
        .verdict-where { font-weight: 500; color: var(--text-3); }
        .general-box { border-inline-start: 3px solid var(--blue); background: var(--blue-soft); border-radius: var(--radius-md); padding: var(--space-3) var(--space-4); }
        .ask-note { display: flex; align-items: flex-start; gap: 8px; margin: 0; padding: var(--space-2) var(--space-3); border-inline-start: 3px solid var(--teal); background: var(--teal-soft); border-radius: var(--radius-md); color: var(--text); font-weight: 500; }
        .ask-note svg { flex-shrink: 0; margin-top: 3px; color: var(--teal-strong); }
        .move-line { display: inline-flex; align-items: center; gap: 6px; margin: 0; font-size: 12.5px; font-weight: 600; color: var(--teal-strong); }
        .move-line--solved { color: var(--success); }
        .moves { display: flex; flex-wrap: wrap; gap: var(--space-2); }
        .move-btn { display: inline-flex; align-items: center; gap: 5px; height: 28px; padding: 0 12px; border: 1px solid var(--teal-line); border-radius: var(--radius-full); background: var(--surface); color: var(--teal-strong); font: 500 12.5px/1 var(--font-sans); cursor: pointer; transition: background var(--dur-2) var(--ease-out); }
        .move-btn:hover:not(:disabled) { background: var(--teal-soft); }
        .move-btn:disabled { opacity: 0.55; cursor: default; }
        .move-btn--suggested { background: var(--teal-strong); border-color: var(--teal-strong); color: var(--on-teal); }
        .move-btn--suggested:hover:not(:disabled) { background: var(--teal-strong); filter: brightness(1.08); }
        .move-suggest { flex-basis: 100%; font-size: 12.5px; color: var(--teal-strong); }
        .general-label { display: inline-flex; align-items: center; gap: 6px; margin: 0 0 var(--space-2); font-size: 12px; font-weight: 600; color: var(--blue); }
        .ask-direct { display: inline-flex; flex-wrap: wrap; align-items: center; gap: var(--space-2) var(--space-3); }
        .ask-direct-hint { font-size: 12px; color: var(--ink-3); }
        .msg-notice { margin-top: var(--space-1); max-width: 82%; }
        .near { display: flex; flex-direction: column; gap: 6px; }
        .near-label { font-size: 12px; color: var(--text-3); }
        .near-list { display: flex; flex-direction: column; gap: 4px; }
        .near-item {
          display: flex; flex-direction: column; align-items: flex-start; gap: 1px; text-align: start;
          padding: 6px var(--space-3); border-radius: var(--radius-md); border: 1px solid var(--hairline); background: var(--canvas);
          box-shadow: var(--shadow-xs); font: inherit; cursor: pointer; max-width: 100%;
          transition: border-color var(--dur-2) var(--ease-out), transform var(--dur-2) var(--ease-out);
        }
        .near-item:hover:not(:disabled) { border-color: var(--teal-line); transform: translateY(-1px); }
        .near-item:disabled { cursor: default; }
        .near-title { font-size: 13px; color: var(--text); font-weight: 500; }
        .near-where { font-size: 11px; color: var(--text-3); }
        .ask-direct-btn {
          display: inline-flex;
          align-items: center;
          gap: 6px;
          height: 34px;
          padding: 0 var(--space-3);
          border-radius: var(--radius-md);
          border: 1px solid var(--hairline);
          background: var(--canvas);
          box-shadow: var(--shadow-xs);
          color: var(--teal-strong);
          font: 500 13px/18px var(--font-sans);
          transition: border-color var(--dur-2) var(--ease-out), background-color var(--dur-2) var(--ease-out), transform var(--dur-1) var(--ease-out);
        }
        .ask-direct-btn:hover:not(:disabled) { background: var(--teal-soft); border-color: var(--teal-line); }
        .ask-direct-btn:active:not(:disabled) { transform: scale(0.97); }
        .ask-direct-btn:disabled { opacity: 0.5; cursor: not-allowed; }

        .sources-list {
          display: flex;
          flex-wrap: wrap;
          align-items: center;
          gap: 6px;
        }
        .sources-toggle {
          display: inline-flex;
          align-items: center;
          gap: 4px;
          background: none;
          border: 1px solid var(--border);
          border-radius: 5px;
          padding: 2px 8px;
          font-size: 11px;
          color: var(--text-3);
          transition: all 0.15s;
        }
        .sources-toggle:hover { border-color: var(--accent); color: var(--accent-2); }
        .sources-list { animation: slideUp 0.2s cubic-bezier(0.16,1,0.3,1) both; }
        .source-chip--flash { border-color: var(--accent); box-shadow: 0 0 0 3px var(--accent-glow); color: var(--accent-2); }
        .source-chip {
          display: inline-flex;
          align-items: center;
          gap: var(--space-2);
          max-width: 100%;
          height: 30px;
          padding: 0 var(--space-3) 0 5px;
          background: var(--canvas);
          border: 1px solid var(--hairline);
          border-radius: var(--radius-full);
          box-shadow: var(--shadow-xs);
          font: 500 12.5px/18px var(--font-sans);
          color: var(--ink);
          animation: os-rise var(--dur-3) var(--ease-out) both;
          transition: border-color var(--dur-2) var(--ease-out), transform var(--dur-2) var(--ease-out);
        }
        .source-chip:hover { border-color: var(--teal-line); transform: translateY(-1px); }
        .source-chip--static { cursor: default; }
        .source-chip--static:hover { border-color: var(--border-hi); color: var(--text-2); box-shadow: none; }
        .source-chip-icon { color: var(--teal); flex-shrink: 0; }
        .source-num, .cite {
          display: inline-flex;
          align-items: center;
          justify-content: center;
          min-width: 19px;
          height: 19px;
          padding: 0 5px;
          border-radius: 6px;
          background: var(--teal-strong);
          color: var(--on-teal);
          font: 600 11.5px/1 var(--font-mono);
          flex-shrink: 0;
        }
        .cite {
          border: none;
          margin: 0 2px;
          vertical-align: 2px;
          background: var(--teal-soft);
          color: var(--teal-strong);
          cursor: pointer;
          animation: os-pop var(--dur-3) var(--ease-spring) both;
          transition: background-color var(--dur-1) var(--ease-out), color var(--dur-1) var(--ease-out), transform var(--dur-1) var(--ease-out);
        }
        .cite:hover { background: var(--teal-strong); color: var(--on-teal); transform: translateY(-1px); }
        .source-file { font-weight: 500; color: var(--text); max-width: 240px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
        .source-page {
          font-size: 12px;
          font-weight: 400;
          color: var(--ink-3);
          white-space: nowrap;
        }
        .source-ocr {
          font-size: 10px; font-weight: 700; letter-spacing: 0.04em; color: var(--text-2);
          border: 1px solid var(--border-hi); border-radius: 5px; padding: 0 4px; white-space: nowrap;
        }
        .source-open { opacity: 0; transition: opacity 0.15s; flex-shrink: 0; }
        .source-chip:hover .source-open { opacity: 0.8; }

        .msg-meta {
          display: flex;
          align-items: center;
          gap: 8px;
          flex-wrap: wrap;
          min-height: 20px;
        }
        .msg-time { font-size: 11px; color: var(--text-3); }
        .msg-badge {
          display: inline-flex; align-items: center; gap: 4px;
          font-size: 10px; font-weight: 600;
          letter-spacing: 0.04em;
          padding: 2px 7px; border-radius: 5px;
        }
        .msg-badge--scope { color: var(--accent); background: var(--accent-glow); border: 1px solid var(--border-hi); }
        .msg-badge--scope-warn { color: var(--amber); background: var(--warning-soft); border-color: var(--warning-line); }
        .msg-badge--study { color: var(--accent-2); background: var(--surface-3); border: 1px solid var(--border-hi); text-transform: uppercase; }
        .study-coverage { margin-top: 10px; font-size: 11.5px; color: var(--text-3); display: flex; flex-wrap: wrap; align-items: center; gap: 4px 8px; }
        .study-coverage--parts {
          margin-top: 16px; padding-top: 12px; border-top: 1px solid var(--border); flex-wrap: nowrap; gap: 12px;
        }
        .study-progress {
          flex-shrink: 0; width: 56px; height: 4px; border-radius: 2px; background: var(--surface-3); overflow: hidden;
        }
        .study-progress span { display: block; height: 100%; background: var(--accent); border-radius: 2px; }
        .study-coverage-text { flex: 1; min-width: 0; }
        .study-next {
          flex-shrink: 0; display: inline-flex; align-items: center; gap: 4px; padding: 6px 12px; border-radius: 8px;
          border: none; background: var(--grad-ink); color: var(--on-ink); box-shadow: inset 0 1px 0 var(--sheen), var(--glow-ink); font: inherit; font-size: 12px; font-weight: 600;
          cursor: pointer; transition: background 0.12s;
        }
        .study-next:hover:not(:disabled) { background: var(--accent-2); }
        .study-next:disabled { opacity: 0.5; cursor: default; }
        .quiz { display: flex; flex-direction: column; gap: var(--space-5); }
        .quiz-q { display: flex; flex-direction: column; gap: var(--space-2); }
        .quiz-question { font-weight: 600; color: var(--ink); display: flex; gap: var(--space-2); align-items: baseline; }
        .quiz-n {
          flex-shrink: 0; min-width: 22px; height: 22px; border-radius: var(--radius-full); background: var(--teal-soft);
          color: var(--teal-strong); font: 600 11.5px/1 var(--font-mono); display: inline-flex; align-items: center; justify-content: center;
        }
        .quiz-choices { display: flex; flex-direction: column; gap: var(--space-2); }
        .quiz-choice:disabled { cursor: default; }
        .quiz-choice:disabled:hover { border-color: var(--hairline); }
        .quiz-choice.os-choice--correct:hover { border-color: var(--success); }
        .quiz-choice.os-choice--wrong:hover { border-color: var(--danger); }
        .quiz-q > .hn-btn { align-self: flex-start; }
        .quiz-choice-text { flex: 1; min-width: 0; }
        .quiz-choice--off { opacity: 0.55; }
        .quiz-feedback {
          padding: var(--space-3) var(--space-4); border-radius: var(--radius-md); border: 1px solid;
        }
        .quiz-feedback--right { background: var(--success-soft); border-color: var(--success-line); }
        .quiz-feedback--right > svg { color: var(--success); }
        .quiz-feedback--wrong { background: var(--danger-soft); border-color: var(--danger-line); }
        .quiz-feedback--wrong > svg { color: var(--danger); }
        .quiz-feedback-body { display: flex; flex-direction: column; align-items: flex-start; gap: var(--space-2); min-width: 0; }
        .quiz-score { display: flex; align-items: center; gap: 10px; font-size: 13px; font-weight: 600; color: var(--ink-2); }
        .quiz-score .edit-btn { display: inline-flex; align-items: center; gap: 4px; padding: 3px 10px; }
        .msg-badge--direct { color: var(--green); background: var(--success-soft); border: 1px solid var(--success-line); text-transform: uppercase; }
        .msg-badge--unsourced { color: var(--amber); background: var(--warning-soft); border: 1px solid var(--warning-line); }

        .copy-btn {
          display: inline-flex;
          align-items: center;
          background: none;
          border: 1px solid var(--border);
          border-radius: 5px;
          padding: 2px 6px;
          color: var(--text-3);
          opacity: 0;
          pointer-events: none;
          transition: all 0.15s;
        }
        .msg-row:hover .copy-btn { opacity: 1; pointer-events: auto; }
        .copy-btn:hover { border-color: var(--accent); color: var(--accent-2); }
        .copy-btn:disabled { cursor: not-allowed; opacity: 0.4 !important; }
        .rating { display: inline-flex; gap: 4px; }
        .rating--set .rate-btn--on { opacity: 1; pointer-events: auto; }
        .rate-btn--on { color: var(--accent-2); border-color: var(--accent); }
        .rate-btn--down { color: var(--amber); border-color: var(--warning-line); }
        .rate-form {
          flex-basis: 100%; display: flex; flex-direction: column; gap: 6px; max-width: 520px;
          padding: 8px; border: 1px solid var(--border-hi); border-radius: 10px; background: var(--surface);
        }
        .rate-text {
          width: 100%; resize: vertical; border: none; outline: none; background: none;
          font-family: var(--font-body); font-size: 13px; color: var(--text);
        }
        .rate-note { font-size: 11px; color: var(--text-3); }

        .msg-bubble--editing {
          width: 100%;
          max-width: 82%;
          padding: 10px;
          background: var(--surface);
          border: 1px solid var(--accent);
          border-radius: 14px;
          box-shadow: 0 0 0 3px var(--accent-glow);
        }
        .edit-box { display: flex; flex-direction: column; gap: 8px; }
        .edit-textarea {
          width: 100%;
          resize: vertical;
          border: none;
          outline: none;
          background: none;
          font-family: var(--font-body);
          font-size: 14.5px;
          line-height: 1.55;
          color: var(--text);
        }
        .edit-warning { font-size: 11.5px; color: var(--amber); }
        .edit-actions { display: flex; justify-content: flex-end; gap: 6px; }
        .edit-btn {
          padding: 5px 12px;
          border-radius: 8px;
          border: 1px solid var(--border-hi);
          background: var(--surface-2);
          font-size: 12.5px;
          font-weight: 500;
          color: var(--text-2);
          transition: all 0.15s;
        }
        .edit-btn:hover { border-color: var(--accent); color: var(--accent-2); }
        .edit-btn--primary { background: var(--grad-ink); border-color: transparent; color: var(--on-ink); box-shadow: inset 0 1px 0 var(--sheen), var(--glow-ink); }
        .edit-btn--primary:hover { color: var(--on-ink); transform: translateY(-1px); box-shadow: inset 0 1px 0 var(--sheen), var(--shadow-md); }
        .edit-btn:disabled { opacity: 0.5; cursor: not-allowed; }

        /* Markdown */
        .md-p { margin-bottom: 10px; }
        .md-p:last-child { margin-bottom: 0; }
        .md-ul, .md-ol { margin: 6px 0 10px 20px; }
        .md-ul:last-child, .md-ol:last-child { margin-bottom: 0; }
        .md-li { margin-bottom: 4px; }
        .md-li > .md-ul, .md-li > .md-ol { margin-top: 4px; margin-bottom: 4px; }
        .md-strong { color: var(--text); font-weight: 600; }
        .md-h { font-family: var(--font-display); margin: 16px 0 8px; color: var(--text); line-height: 1.3; }
        .md-h:first-child { margin-top: 0; }
        .md-h2 { font-size: 16px; }
        .md-h3 { font-size: 14.5px; }
        .md-quote { border-inline-start: 3px solid var(--accent-glow); padding: 2px 0; padding-inline-start: 12px; margin: 8px 0; color: var(--text-2); }
        .msg-bubble a { color: var(--accent); text-decoration: underline; text-underline-offset: 2px; }
        .inline-code {
          background: var(--surface-3);
          border: 1px solid var(--border-hi);
          border-radius: 4px;
          padding: 1px 6px;
          font-size: 13px;
          font-family: var(--font-mono);
          color: var(--accent);
        }
        .code-block {
          background: var(--canvas-tint);
          border: 1px solid var(--border-hi);
          border-radius: 8px;
          padding: 12px 14px;
          margin: 10px 0;
          overflow-x: auto;
          font-size: 13px;
          font-family: var(--font-mono);
          color: var(--text);
          line-height: 1.5;
        }
        .code-block code, .code-block .inline-code {
          background: none; border: none; padding: 0; color: inherit; font-size: inherit; font-family: inherit;
        }
        .md-table-wrap { overflow-x: auto; margin: 10px 0; }
        .md-table { border-collapse: collapse; font-size: 13.5px; min-width: 50%; }
        .md-table th, .md-table td { border: 1px solid var(--border-hi); padding: 6px 10px; text-align: start; vertical-align: top; }
        .md-table th { background: var(--surface-3); font-weight: 600; }
      `}</style>
    </div>
  );
}
