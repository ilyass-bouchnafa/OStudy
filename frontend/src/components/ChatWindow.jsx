import React, { useEffect, useMemo, useRef } from "react";
import MessageBubble from "./MessageBubble";
import { Database } from "lucide-react";
import { BrandLink, TutorAvatar } from "./Brand";
import { AnswerSkeleton } from "./States";
import { t, useT } from "../i18n";

// Functions: read in the language of the moment
const FALLBACK_SUGGESTIONS = () => [
  { title: t("A definition"), text: t("What is an operating system?") },
  { title: t("A comparison"), text: t("What is the difference between a process and a thread?") },
  { title: t("An algorithm"), text: t("What are the scheduling algorithms and how do they work?") },
  { title: t("A method"), text: t("What are the steps to use an explicit cursor in PL/SQL?") },
];

// A conversation limited to documents whose names say nothing of their content
const SCOPED_FALLBACK = () => [
  { title: t("A summary"), text: t("What are the main ideas of these documents?") },
  { title: t("Definitions"), text: t("Which definitions should I remember from these documents?") },
  { title: t("Key points"), text: t("What are the most important points to know?") },
  { title: t("Methods"), text: t("Which methods or algorithms are presented, and how do they work?") },
];

const TEMPLATES = [
  (topic) => t("What are the key concepts of the course \"{topic}\"?", { topic }),
  (topic) => t("Which definitions should I remember from \"{topic}\"?", { topic }),
  (topic) => t("What are the most important points of \"{topic}\"?", { topic }),
  (topic) => t("Explain the main ideas of \"{topic}\"", { topic }),
];

// "Chap3_Les processus_Partie I_Pr_X.pdf" -> "Les processus Partie I"
function courseTopic(fileName) {
  return fileName
    .replace(/\.[a-z0-9]+$/i, "")
    .replace(/_removed$/i, "")
    .replace(/\(\d+\)|\[\d+\]/g, " ")
    .replace(/[_]+/g, " ")
    .replace(/\bpr[-.\s]+(?:[a-z]\.)?[a-z]+\b-?/gi, " ")
    .replace(/\b(?:chap(?:itre)?\s*[ivx\d]+(?:-[ivx\d]+)?|ch(?:\.\s*)?\d+(?:-ch\d+)*|partie\s+\d+)\b/gi, " ")
    .replace(/\b(?:19|20)\d{2}(?:\s*-\s*(?:19|20)?\d{2})?\b/g, " ")
    .replace(/^[\s\d.-]+|[\s\d.-]+$/g, "")
    .replace(/\s+[-–]\s+|\s{2,}/g, " ")
    .trim();
}

// Names that say nothing about the content ("Version Final", "Livrable seance3")
const GENERIC = /\b(?:version|livrable|final|classroom|s[ée]ance|copie|untitled|sans titre)\b/i;

// Suggestions built from the indexed courses (those of the conversation when
// it is limited to some), so they hit real content
export function suggestionsFrom(files, scoped = false) {
  const topics = [];
  for (const f of files) {
    if (f.status !== "indexed") continue;
    const topic = courseTopic(f.name || "");
    const usable = topic.length >= 10 && topic.length <= 48 && topic.includes(" ") && !GENERIC.test(topic);
    if (usable && !topics.some(t => t.toLowerCase() === topic.toLowerCase())) topics.push(topic);
  }
  if (!topics.length) return scoped ? SCOPED_FALLBACK() : FALLBACK_SUGGESTIONS();
  // Fewer than 4 courses: several questions on the same course
  const picked = [...topics].sort(() => Math.random() - 0.5).slice(0, 4);
  return TEMPLATES.map((template, i) => {
    const topic = picked[i % picked.length];
    return { title: topic, text: template(topic) };
  });
}

// What the tutor is doing before the first words (stages sent by the server)
export const STAGE_LABELS = {
  get searching() { return t("Searching your documents…"); },
  get ranking() { return t("Reading the best passages…"); },
  get second_chance() { return t("Trying the words of your documents…"); },
  get writing() { return t("Writing…"); },
};

export default function ChatWindow({ messages, loading, stage = null, progress, files, scoped = false, onSuggestion, onAskDirect, onSearchAll, onExplainAnyway, onMove, onQuizAnswer, onExamAnswer, onHint, onLearned, onOpenMemory, onFlashcardMark, onEditQuestion, onRate, onStudy, onAddExam }) {
  const t = useT();
  const bottomRef = useRef(null);
  // Once the first words are on screen, the answer itself shows the progress
  const waiting = Boolean(loading) && !messages[messages.length - 1]?.streaming;
  const indexedCount = files.filter(f => f.status === "indexed").length;
  // Drawn once per file list: the cards do not reshuffle on every render
  // The language is a dependency: the cards are read again in a new language
  const suggestions = useMemo(() => suggestionsFrom(files, scoped), [files, scoped, t]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, loading]);

  if (messages.length === 0) {
    // The card under the pointer lights up where the pointer is
    const glow = (e) => {
      const box = e.currentTarget.getBoundingClientRect();
      e.currentTarget.style.setProperty("--mx", `${e.clientX - box.left}px`);
      e.currentTarget.style.setProperty("--my", `${e.clientY - box.top}px`);
    };
    return (
      <div className="os-home chat-empty">
        <BrandLink className="os-mark-in" onClick={() => {}} />
        <h1 className="os-rise" style={{ "--i": 2 }}>{t("What are we studying today?")}</h1>
        <p className="os-rise" style={{ "--i": 3 }}>
          {t("Ask about your courses: every answer cites the file and page it comes from.")}
        </p>
        {indexedCount > 0 && (
          <div className="empty-badge os-rise" style={{ "--i": 4 }}>
            <Database size={12} />
            {scoped ? t("{n} documents in this conversation", { n: indexedCount }) : t("{n} documents ready", { n: indexedCount })}
          </div>
        )}
        <div className="os-cards">
          {suggestions.map((s, i) => (
            <button key={s.text} className="os-card os-rise" style={{ "--i": i + 5 }}
                    onClick={() => onSuggestion(s.text)} onMouseMove={glow}>
              <span className="os-card-num">{String(i + 1).padStart(2, "0")}</span>
              <strong>{s.title}</strong>
              <span>{s.text}</span>
            </button>
          ))}
        </div>

        <style>{`
          .chat-empty { flex: 1; justify-content: center; padding-top: var(--space-10); padding-bottom: var(--space-10); }
          .chat-empty .os-brand { cursor: default; }
          .chat-empty > p { margin-bottom: var(--space-4); }
          .empty-badge {
            display: inline-flex; align-items: center; gap: 6px; margin-bottom: var(--space-8);
            padding: 4px 12px; border-radius: var(--radius-full);
            background: var(--success-soft); border: 1px solid var(--success-line);
            font-size: 12px; font-weight: 500; color: var(--success);
          }
          .os-card { font: inherit; text-align: start; }
        `}</style>
      </div>
    );
  }

  // The quick-reply buttons go under the last answer only: they take it up again
  const lastAnswer = messages.reduce((last, m, i) => (m.role === "assistant" ? i : last), -1);
  return (
    <div className="chat-window" aria-live="polite">
      {messages.map((msg, i) => (
        <MessageBubble
          key={msg.id || i}
          message={msg}
          onAskDirect={onAskDirect}
          onSearchAll={onSearchAll}
          onExplainAnyway={onExplainAnyway}
          onMove={i === lastAnswer ? onMove : undefined}
          onQuizAnswer={onQuizAnswer}
          onExamAnswer={onExamAnswer}
          onHint={onHint}
          onLearned={onLearned}
          onOpenMemory={onOpenMemory}
          onFlashcardMark={onFlashcardMark}
          onEditQuestion={onEditQuestion}
          onRate={onRate}
          onStudy={onStudy}
          onAddExam={onAddExam}
          hasFollowUps={i < messages.length - 2}
          disabled={Boolean(loading)}
        />
      ))}

      {waiting && (
        <div className="os-msg os-msg--ai typing-row">
          <TutorAvatar />
          <div className="os-thinking" role="status">
            <span className="os-dots" aria-hidden="true"><i /><i /><i /></span>
            <span className="os-shimmer">
              {loading === "study" ? (progress || t("Reading your documents and writing…"))
                : STAGE_LABELS[stage] || (loading === "rag" || loading === "tutor" ? STAGE_LABELS.searching : t("Thinking…"))}
            </span>
          </div>
        </div>
      )}
      {/* The shape of the answer on its way (a study tool shows its own progress instead) */}
      {waiting && loading !== "study" && <AnswerSkeleton />}

      <div ref={bottomRef} />

      <style>{`
        .chat-window {
          display: flex;
          flex-direction: column;
          gap: 22px;
          padding: 24px 0 8px;
        }
        .typing-row .os-shimmer { font-size: 13.5px; }
      `}</style>
    </div>
  );
}
