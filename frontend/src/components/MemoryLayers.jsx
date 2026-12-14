import React, { useEffect, useState } from "react";
import { ArrowRight, Network } from "lucide-react";
import { api } from "../api";
import { t, useI18n } from "../i18n";
import { day, STATE_LABELS, TRACE_KINDS, traceResult } from "../learnerLabels";
import MemoryGraph from "./MemoryGraph";
import MemoryNote from "./MemoryNote";
import MemorySheets from "./MemorySheets";
import { Notice } from "./States";

// ── The memory in three layers (the idea of DeepTutor's memory) ──
// L1 the traces (questions, exercises, quizzes, flashcards), L2 what is concluded from them (notes
// the AI writes, facts the code computes per notion), L3 the synthesis in four sheets: each layer
// rests on the one before. answers: the questionnaire shown under it; a change reads the memory again.
const LAYERS = [
  { id: "traces", level: "L1", label: () => t("Traces"), hint: () => t("Your questions, exercises, quizzes and flashcards") },
  { id: "facts", level: "L2", label: () => t("Facts"), hint: () => t("What the AI noted and what your answers show") },
  { id: "profile", level: "L3", of: 4, label: () => t("Synthesis"), hint: () => t("Recent, knowledge, profile, preferences") },
];

// One reading of the memory, shared by the parts of the page. act(change): true once it is saved
export function useMemory(answers = null, off = false) {
  const [memory, setMemory] = useState(null);
  const [error, setError] = useState(null);
  const act = (change) => change().then(m => { setMemory(m); setError(null); return true; })
    .catch(err => { setError(err.message); return false; });
  // If it cannot be read, the page shows the questionnaire alone
  useEffect(() => {
    if (!off) Promise.resolve().then(() => api.learnerMemory()).then(setMemory).catch(() => setMemory(false));
  }, [answers, off]);
  return { memory, act, error };
}

export default function MemoryLayers({ onOpenThread, answers = null, shared = null }) {
  const { t, lang } = useI18n();
  const own = useMemory(answers, Boolean(shared));
  const { memory, act, error } = shared || own;
  const [open, setOpen] = useState(null);       // the layer read, or "graph"
  if (!memory) return null;

  const choose = (id) => setOpen(o => (o === id ? null : id));
  const body = { act, memory, onOpenThread };
  return (
    <section className="lp-layers" aria-label={t("Memory in three layers")}>
      <div className="lp-layers-flow">
        {LAYERS.map((layer, i) => (
          <React.Fragment key={layer.id}>
            {i > 0 && <ArrowRight size={16} className="lp-layers-arrow flip-rtl" aria-hidden="true" />}
            <button className={`lp-layer${open === layer.id ? " lp-layer--open" : ""}`} onClick={() => choose(layer.id)}
                    aria-expanded={open === layer.id} data-testid={`layer-${layer.id}`}>
              <span className="lp-layer-level">{layer.level}</span>
              <span className="lp-layer-count">{memory.counts[layer.id]}{layer.of && <small>/{layer.of}</small>}</span>
              <span className="lp-layer-label">{layer.label()}</span>
              <small>{layer.hint()}</small>
            </button>
          </React.Fragment>
        ))}
      </div>
      {memory.counts.traces > 0 && (
        <button className="lp-link lp-graph-toggle" onClick={() => choose("graph")} aria-expanded={open === "graph"}>
          <Network size={14} /> {open === "graph" ? t("Hide the graph") : t("See it as a graph")}
        </button>
      )}
      {open === "graph" && <MemoryGraph memory={memory} onOpenThread={onOpenThread} />}
      {open === "profile" && <MemorySheets {...body} />}
      {open === "facts" && (
        <div className="lp-layer-body" data-testid="layer-facts-body">
          {error && <Notice tone="danger" title={t("Your change could not be saved")}>{error}</Notice>}
          <h4 className="lp-layer-title">{t("What the AI noted")}</h4>
          {memory.notes.length > 0 ? (
            <ul className="lp-notes">
              {memory.notes.map(note => <MemoryNote key={note.id} note={note} act={act} onOpenThread={onOpenThread} />)}
            </ul>
          ) : <p className="st-note">{t("Nothing noted yet. The AI writes a few sentences here after several questions or exercises, if “Deduce from my conversations” is on.")}</p>}
          {memory.notes.length > 0 && (
            <p className="st-note">{t("A note you edit is no longer changed by the AI; one you forget is never written again.")}</p>
          )}
          <h4 className="lp-layer-title">{t("What your answers show")}</h4>
          {!memory.facts.length && <p className="st-note">{t("No fact yet: a notion needs two answers to “Test me”.")}</p>}
          <ul className="lp-facts">
            {memory.facts.map(f => (
              <li key={`${f.drive_id}-${f.notion}`} className={`lp-fact lp-chip--${f.state}`}>
                <span className={`lp-dot lp-dot--${f.state}`} aria-hidden="true" />
                <span className="lp-fact-text">
                  <b dir="auto">{f.notion}</b>
                  <small>{[STATE_LABELS[f.state](), f.document,
                    t("{correct} right out of {n}", { correct: f.correct, n: f.answers }),
                    t("{n} traces", { n: f.traces })].filter(Boolean).join(" · ")}</small>
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {open === "traces" && (
        <div className="lp-layer-body" data-testid="layer-traces-body">
          {!memory.traces.length && <p className="st-note">{t("No trace yet: they come with your questions, exercises, quizzes and flashcards.")}</p>}
          <ul className="lp-traces">
            {memory.traces.map(trace => (
              <li key={trace.ref} className="lp-trace">
                <span className="st-note">{day(trace.created_at, lang)}</span>
                <span className="st-badge">{(TRACE_KINDS[trace.kind] || TRACE_KINDS.question)()}</span>
                <span className="lp-trace-notion" dir="auto">{trace.notion || t("Outside your course")}</span>
                <span className={`lp-trace-result lp-trace-result--${trace.correct ? "right" : "other"}`}>{traceResult(trace)}</span>
                {onOpenThread && (
                  <button className="lp-link" onClick={() => onOpenThread(trace.thread_id)}>{t("Open the conversation")}</button>
                )}
              </li>
            ))}
          </ul>
          {memory.counts.traces > memory.traces.length && (
            <p className="st-note">{t("The {n} newest of {total}.", { n: memory.traces.length, total: memory.counts.traces })}</p>
          )}
          <p className="st-note">{t("Deleting a conversation deletes its traces, and the facts are computed again without them.")}</p>
        </div>
      )}
    </section>
  );
}
