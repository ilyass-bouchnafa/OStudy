import React, { useMemo, useState } from "react";
import { useI18n } from "../i18n";
import { day, NOTE_CATEGORIES, STATE_LABELS, TRACE_KINDS, traceResult } from "../learnerLabels";
import { connected, memoryGraph, RADIUS, SHEETS } from "../memoryGraph";
import { SHEET_LABELS } from "./MemorySheets";

const SIZE = 176;
const DOT = { sheet: 15, note: 7, fact: 7, trace: 3.6 };

function nodeLabel(node) {
  if (node.kind === "sheet") return SHEET_LABELS[node.id].label();
  if (node.kind === "note") return node.data.text;
  if (node.kind === "fact") return `${node.data.notion}: ${STATE_LABELS[node.data.state]()}`;
  return [(TRACE_KINDS[node.data.kind] || TRACE_KINDS.question)(), node.data.notion, traceResult(node.data)].filter(Boolean).join(" · ");
}

// The three layers as rings: the synthesis at the centre, the notes and facts, the traces outside.
// A node chosen lights up what it rests on and what rests on it; its text is read beside.
export default function MemoryGraph({ memory, onOpenThread }) {
  const { t, lang } = useI18n();
  const { nodes, links, sectors } = useMemo(() => memoryGraph(memory), [memory]);
  const [chosen, setChosen] = useState(null);
  const lit = useMemo(() => (chosen ? connected(chosen, links) : null), [chosen, links]);
  const byId = useMemo(() => Object.fromEntries(nodes.map(n => [n.id, n])), [nodes]);
  const node = chosen && byId[chosen];
  const choose = (id) => setChosen(c => (c === id ? null : id));
  const dim = (id) => (lit && !lit.has(id) ? " lp-dim" : "");
  const threads = node?.kind === "note" ? [...new Set(node.data.evidence.map(e => e.thread_id))]
    : node?.kind === "trace" ? [node.data.thread_id] : [];

  return (
    <div className="lp-graph" data-testid="memory-graph">
      <svg className="lp-graph-svg" viewBox={`${-SIZE} ${-SIZE} ${2 * SIZE} ${2 * SIZE}`} role="group" aria-label={t("Memory in three layers")}>
        {[RADIUS.fact, RADIUS.trace].map(r => <circle key={r} className="lp-graph-ring" r={r} />)}
        {sectors.map(s => (
          <line key={s.sheet} className="lp-graph-sector" transform={`rotate(${s.start})`} y1={-60} y2={-(RADIUS.trace + 22)} />
        ))}
        {links.map(l => (
          <line key={`${l.from}-${l.to}`} x1={byId[l.from].x} y1={byId[l.from].y} x2={byId[l.to].x} y2={byId[l.to].y}
                className={`lp-graph-link${lit && lit.has(l.from) && lit.has(l.to) ? " lp-graph-link--lit" : lit ? " lp-dim" : ""}`} />
        ))}
        {nodes.map(n => {
          const Icon = n.kind === "sheet" ? SHEET_LABELS[n.id].icon : null;
          const state = n.kind === "fact" ? ` lp-node--${n.data.state}` : "";
          return (
            <g key={n.id} role="button" tabIndex={0} aria-label={nodeLabel(n)} aria-pressed={chosen === n.id}
               className={`lp-node lp-node--${n.kind}${state}${chosen === n.id ? " lp-node--chosen" : ""}${dim(n.id)}`}
               data-testid={`node-${n.id}`} transform={`translate(${n.x} ${n.y})`} onClick={() => choose(n.id)}
               onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); choose(n.id); } }}>
              <title>{nodeLabel(n)}</title>
              {n.kind === "trace" && <circle className="lp-node-touch" r={7} />}
              <circle className="lp-node-dot" r={DOT[n.kind]} />
              {Icon && <Icon x={-8} y={-8} width={16} height={16} aria-hidden="true" />}
            </g>
          );
        })}
      </svg>
      <div className="lp-graph-side">
        <ul className="lp-graph-legend">
          {SHEETS.map(id => {
            const Icon = SHEET_LABELS[id].icon;
            return (
              <li key={id}>
                <button className={`lp-graph-sheet${chosen === id ? " lp-graph-sheet--chosen" : ""}`} onClick={() => choose(id)}>
                  <Icon size={14} aria-hidden="true" />{SHEET_LABELS[id].label()}
                </button>
              </li>
            );
          })}
        </ul>
        <div className="lp-graph-detail" aria-live="polite">
          {!node && <p className="st-note">{t("The synthesis is at the centre, the facts around it, your traces outside. Choose a point to see what it rests on.")}</p>}
          {node?.kind === "sheet" && <><b>{SHEET_LABELS[node.id].label()}</b><p>{SHEET_LABELS[node.id].hint()}</p></>}
          {node?.kind === "note" && (
            <>
              <span className="lp-note-category">{NOTE_CATEGORIES[node.data.category]()}</span>
              <p dir="auto" className="lp-note-text">{node.data.text}</p>
              <span className="st-note">{node.data.edited ? t("Your words") : t("Written by the AI")} · {t("{n} traces", { n: node.data.evidence.length })}</span>
            </>
          )}
          {node?.kind === "fact" && (
            <>
              <b dir="auto">{node.data.notion}</b>
              <p>{[STATE_LABELS[node.data.state](), node.data.document,
                   t("{correct} right out of {n}", { correct: node.data.correct, n: node.data.answers })].filter(Boolean).join(" · ")}</p>
            </>
          )}
          {node?.kind === "trace" && (
            <>
              <b>{(TRACE_KINDS[node.data.kind] || TRACE_KINDS.question)()}</b>
              <p dir="auto">{[node.data.notion || t("Outside your course"), traceResult(node.data)].filter(Boolean).join(" · ")}</p>
              <span className="st-note">{day(node.data.created_at, lang)}</span>
            </>
          )}
          {onOpenThread && threads.map((thread, i) => (
            <button key={thread} className="lp-link" onClick={() => onOpenThread(thread)}>
              {threads.length > 1 ? t("Evidence {n}", { n: i + 1 }) : t("Open the conversation")}
            </button>
          ))}
        </div>
      </div>
    </div>
  );
}
