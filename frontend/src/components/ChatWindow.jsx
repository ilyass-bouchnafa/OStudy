import React, { useEffect, useMemo, useRef } from "react";
import MessageBubble from "./MessageBubble";
import { Sparkles, Database } from "lucide-react";

const FALLBACK_SUGGESTIONS = [
  { title: "A definition", text: "What is an operating system?" },
  { title: "A comparison", text: "What is the difference between a process and a thread?" },
  { title: "An algorithm", text: "What are the scheduling algorithms and how do they work?" },
  { title: "A method", text: "What are the steps to use an explicit cursor in PL/SQL?" },
];

// A conversation limited to documents whose names say nothing of their content
const SCOPED_FALLBACK = [
  { title: "A summary", text: "What are the main ideas of these documents?" },
  { title: "Definitions", text: "Which definitions should I remember from these documents?" },
  { title: "Key points", text: "What are the most important points to know?" },
  { title: "Methods", text: "Which methods or algorithms are presented, and how do they work?" },
];

const TEMPLATES = [
  (topic) => `What are the key concepts of the course "${topic}"?`,
  (topic) => `Which definitions should I remember from "${topic}"?`,
  (topic) => `What are the most important points of "${topic}"?`,
  (topic) => `Explain the main ideas of "${topic}"`,
];

// "Chap3_Les processus_Partie I_Pr_Ouatik.pdf" -> "Les processus Partie I"
function courseTopic(fileName) {
  return fileName
    .replace(/\.[a-z0-9]+$/i, "")
    .replace(/_removed$/i, "")
    .replace(/\(\d+\)|\[\d+\]/g, " ")
    .replace(/[_]+/g, " ")
    .replace(/\bpr[-.\s]+(?:[a-z]\.)?[a-z]+\b-?/gi, " ")
    .replace(/\b(?:chap(?:itre)?\s*[ivx\d]+(?:-[ivx\d]+)?|ch\d+(?:-ch\d+)*|partie\s+\d+)\b/gi, " ")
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
  if (!topics.length) return scoped ? SCOPED_FALLBACK : FALLBACK_SUGGESTIONS;
  // Fewer than 4 courses: several questions on the same course
  const picked = [...topics].sort(() => Math.random() - 0.5).slice(0, 4);
  return TEMPLATES.map((template, i) => {
    const topic = picked[i % picked.length];
    return { title: topic, text: template(topic) };
  });
}

export default function ChatWindow({ messages, loading, progress, files, scoped = false, onSuggestion, onAskDirect, onSearchAll, onEditQuestion, onRate, onStudy, onAddExam }) {
  const bottomRef = useRef(null);
  const indexedCount = files.filter(f => f.status === "indexed").length;
  // Drawn once per file list: the cards do not reshuffle on every render
  const suggestions = useMemo(() => suggestionsFrom(files, scoped), [files, scoped]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, loading]);

  if (messages.length === 0) {
    return (
      <div className="chat-empty">
        <div className="empty-hero">
          <div className="empty-orb">
            <Sparkles size={28} />
          </div>
          <h1 className="empty-title">DriveRAG</h1>
          <p className="empty-sub">
            Ask anything about your course documents: every answer cites the file and page it comes from.
          </p>

          {indexedCount > 0 && (
            <div className="empty-badge">
              <Database size={12} />
              {indexedCount} document{indexedCount > 1 ? "s" : ""} {scoped ? "in this conversation" : "ready"}
            </div>
          )}
        </div>

        <div className="empty-cards">
          {suggestions.map((s, i) => (
            <button
              key={s.text}
              className="empty-card"
              onClick={() => onSuggestion(s.text)}
              style={{ animationDelay: `${i * 0.06}s` }}
            >
              <span className="empty-card-num">{String(i + 1).padStart(2, "0")}</span>
              <div className="empty-card-body">
                <div className="empty-card-title">{s.title}</div>
                <div className="empty-card-text">{s.text}</div>
              </div>
            </button>
          ))}
        </div>

        <style>{`
          .chat-empty {
            flex: 1;
            display: flex;
            flex-direction: column;
            align-items: center;
            justify-content: center;
            gap: 44px;
            padding: 40px 0;
          }
          .empty-hero {
            display: flex;
            flex-direction: column;
            align-items: center;
            gap: 14px;
            text-align: center;
          }
          .empty-orb {
            width: 72px;
            height: 72px;
            border-radius: 22px;
            background: linear-gradient(135deg, rgba(124,107,255,0.15), rgba(168,155,255,0.08));
            border: 1px solid rgba(124,107,255,0.35);
            display: flex;
            align-items: center;
            justify-content: center;
            color: var(--accent-2);
            box-shadow: 0 0 40px rgba(124,107,255,0.12), inset 0 1px 0 rgba(255,255,255,0.06);
            animation: orbPulse 3s ease-in-out infinite;
          }
          @keyframes orbPulse {
            0%,100% { box-shadow: 0 0 40px rgba(124,107,255,0.12), inset 0 1px 0 rgba(255,255,255,0.06); }
            50%      { box-shadow: 0 0 60px rgba(124,107,255,0.22), inset 0 1px 0 rgba(255,255,255,0.06); }
          }
          .empty-title {
            font-family: var(--font-display);
            font-size: 42px;
            font-weight: 700;
            background: linear-gradient(135deg, var(--text) 30%, var(--accent-2));
            -webkit-background-clip: text;
            -webkit-text-fill-color: transparent;
            background-clip: text;
            letter-spacing: -0.02em;
          }
          .empty-sub {
            font-size: 15.5px;
            color: var(--text-2);
            max-width: 420px;
            line-height: 1.55;
          }
          .empty-badge {
            display: inline-flex;
            align-items: center;
            gap: 6px;
            padding: 5px 12px;
            background: rgba(22,163,74,0.08);
            border: 1px solid rgba(22,163,74,0.2);
            border-radius: 999px;
            font-size: 12px;
            color: var(--green);
            font-weight: 500;
          }

          .empty-cards {
            display: grid;
            grid-template-columns: repeat(2, 1fr);
            gap: 10px;
            width: 100%;
            max-width: 600px;
          }
          @media (max-width: 560px) { .empty-cards { grid-template-columns: 1fr; } }
          .empty-card {
            display: flex;
            align-items: flex-start;
            gap: 12px;
            padding: 16px;
            background: var(--surface-2);
            border: 1px solid var(--border);
            border-radius: 12px;
            text-align: left;
            transition: all 0.18s;
            animation: cardIn 0.4s cubic-bezier(0.16,1,0.3,1) both;
          }
          @keyframes cardIn {
            from { opacity:0; transform: translateY(16px); }
            to   { opacity:1; transform: translateY(0); }
          }
          .empty-card:hover {
            border-color: var(--accent);
            background: rgba(79,70,229,0.04);
            transform: translateY(-2px);
            box-shadow: 0 8px 24px rgba(79,70,229,0.08);
          }
          .empty-card-num {
            font-family: var(--font-display);
            font-size: 12px;
            font-weight: 700;
            color: var(--accent-2);
            opacity: 0.7;
            margin-top: 1px;
          }
          .empty-card-body { display: flex; flex-direction: column; gap: 3px; min-width: 0; }
          .empty-card-title { font-size: 13px; font-weight: 600; color: var(--text); }
          .empty-card-text  { font-size: 12.5px; color: var(--text-2); line-height: 1.45; }
        `}</style>
      </div>
    );
  }

  return (
    <div className="chat-window">
      {messages.map((msg, i) => (
        <MessageBubble
          key={msg.id || i}
          message={msg}
          onAskDirect={onAskDirect}
          onSearchAll={onSearchAll}
          onEditQuestion={onEditQuestion}
          onRate={onRate}
          onStudy={onStudy}
          onAddExam={onAddExam}
          hasFollowUps={i < messages.length - 2}
          disabled={Boolean(loading)}
        />
      ))}

      {loading && (
        <div className="typing-row">
          <div className="typing-avatar">
            <Sparkles size={14} />
          </div>
          <div className="typing-bubble">
            <span className="dot" /><span className="dot" /><span className="dot" />
            <span className="typing-label">
              {loading === "rag" ? "Searching your documents…"
                : loading === "study" ? (progress || "Reading your documents and writing…") : "Thinking…"}
            </span>
          </div>
        </div>
      )}

      <div ref={bottomRef} />

      <style>{`
        .chat-window {
          display: flex;
          flex-direction: column;
          gap: 22px;
          padding: 24px 0 8px;
        }
        .typing-row {
          display: flex;
          align-items: center;
          gap: 12px;
          animation: slideUp 0.3s cubic-bezier(0.16,1,0.3,1) both;
        }
        @keyframes slideUp {
          from { opacity:0; transform: translateY(12px); }
          to   { opacity:1; transform: translateY(0); }
        }
        .typing-avatar {
          width: 32px; height: 32px;
          border-radius: 10px;
          background: linear-gradient(135deg, rgba(124,107,255,0.2), rgba(168,155,255,0.1));
          border: 1px solid var(--accent);
          color: var(--accent-2);
          display: flex; align-items: center; justify-content: center;
          flex-shrink: 0;
        }
        .typing-bubble {
          display: flex;
          align-items: center;
          gap: 5px;
          padding: 12px 16px;
          background: var(--surface-2);
          border: 1px solid var(--border);
          border-radius: 4px 14px 14px 14px;
        }
        .typing-label { margin-left: 8px; font-size: 12.5px; color: var(--text-2); }
        .dot {
          width: 6px; height: 6px;
          border-radius: 50%;
          background: var(--accent-2);
          opacity: 0.5;
          animation: dotBounce 1.2s ease-in-out infinite;
        }
        .dot:nth-child(2) { animation-delay: 0.15s; }
        .dot:nth-child(3) { animation-delay: 0.3s; }
        @keyframes dotBounce {
          0%,60%,100% { transform: translateY(0); opacity:0.4; }
          30% { transform: translateY(-5px); opacity:1; }
        }
      `}</style>
    </div>
  );
}
