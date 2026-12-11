import React, { useMemo, useState } from "react";
import { Check, ChevronLeft, ChevronRight, Download, RotateCcw, Undo2 } from "lucide-react";
import { downloadText } from "../download";
import { t, useT } from "../i18n";

// Flashcards, 4 at a time: the question on the front, a click turns the card
// over to its answer and the page it comes from. "Knew it" / "Review again"
// sort them; the ones to review can be gone through again, and the deck
// exported for Anki.

export const PER_PAGE = 4;

const unit = (src) => (src.format === "pptx" || src.format === "gslides" ? t("slide") : t("p."));
const where = (src) => `${(src.file || "").replace(/\.[a-z0-9]+$/i, "")}, ${unit(src)} ${src.page}`;
const csvCell = (text) => `"${String(text).replace(/"/g, '""')}"`;

// Anki: File > Import reads the header lines (separator, columns) on its own
export function ankiCsv(cards) {
  const rows = cards.map(c => `${csvCell(c.front)},${csvCell(`${c.back} (${where(c.source)})`)}`);
  return ["#separator:Comma", "#html:false", "#columns:Front,Back", ...rows].join("\n") + "\n";
}

function Card({ card, n, flipped, mark, onFlip, onMark, renderSource }) {
  const t = useT();
  const flip = (e) => {
    if (e.type === "keydown" && e.key !== "Enter" && e.key !== " ") return;
    e.preventDefault();
    onFlip();
  };
  const stop = (e) => e.stopPropagation();
  return (
    <div className={`fc-card${flipped ? " fc-card--flipped" : ""}${mark ? ` fc-card--${mark}` : ""}`}
         role="button" tabIndex={0} aria-pressed={flipped}
         aria-label={flipped ? t("Card {n}, answer shown", { n }) : t("Card {n}: {front}", { n, front: card.front })}
         onClick={flip} onKeyDown={flip}>
      <div className="fc-inner">
        <div className="fc-face fc-front" aria-hidden={flipped}>
          <span className="fc-n">{n}</span>
          <p className="fc-text fc-question">{card.front}</p>
          <span className="fc-hint">{t("Click to see the answer")}</span>
        </div>
        <div className="fc-face fc-back" aria-hidden={!flipped}>
          <p className="fc-text">{card.back}</p>
          <div className="fc-back-foot" onClick={stop} onKeyDown={stop}>
            {renderSource(card)}
            <span className="fc-marks">
              <button className={`fc-mark fc-mark--knew${mark === "knew" ? " fc-mark--on" : ""}`} tabIndex={flipped ? 0 : -1}
                      onClick={() => onMark(mark === "knew" ? null : "knew")} aria-pressed={mark === "knew"}>
                <Check size={12} /> {t("Knew it")}
              </button>
              <button className={`fc-mark fc-mark--review${mark === "review" ? " fc-mark--on" : ""}`} tabIndex={flipped ? 0 : -1}
                      onClick={() => onMark(mark === "review" ? null : "review")} aria-pressed={mark === "review"}>
                <Undo2 size={12} /> {t("Review again")}
              </button>
            </span>
          </div>
        </div>
      </div>
    </div>
  );
}

// marks: the student's marks kept on the server ({"0": "knew"}); onMark(card, mark | null) sends one
export default function Flashcards({ cards, renderSource, name = "flashcards", marks: kept = null, onMark = null }) {
  const t = useT();
  const all = useMemo(() => cards.map((_, i) => i), [cards]);
  const [deck, setDeck] = useState(all);          // indices of the cards gone through
  const [page, setPage] = useState(0);
  const [flipped, setFlipped] = useState({});
  const [marks, setMarks] = useState(() => Object.fromEntries(Object.entries(kept || {}).map(([i, m]) => [Number(i), m])));

  const pages = Math.max(1, Math.ceil(deck.length / PER_PAGE));
  const shown = deck.slice(page * PER_PAGE, page * PER_PAGE + PER_PAGE);
  const marked = deck.filter(i => marks[i]).length;
  const toReview = deck.filter(i => marks[i] === "review");
  const knew = deck.filter(i => marks[i] === "knew").length;

  const restart = (indices) => {
    setDeck(indices);
    setPage(0);
    setFlipped({});
    setMarks(m => Object.fromEntries(Object.entries(m).filter(([i]) => !indices.includes(Number(i)))));
  };
  const go = (step) => { setPage(p => p + step); setFlipped({}); };

  return (
    <div className="fc">
      <div className="fc-grid">
        {shown.map(i => (
          <Card key={i} card={cards[i]} n={i + 1} flipped={Boolean(flipped[i])} mark={marks[i]}
                onFlip={() => setFlipped(f => ({ ...f, [i]: !f[i] }))}
                onMark={(value) => { setMarks(m => ({ ...m, [i]: value || undefined })); onMark?.(i, value || null); }}
                renderSource={renderSource} />
        ))}
      </div>

      <div className="fc-bar">
        <span className="fc-pager">
          <button className="fc-nav" onClick={() => go(-1)} disabled={page === 0} title={t("Previous cards")}><ChevronLeft size={14} className="flip-rtl" /></button>
          <span>{deck.length < cards.length
            ? t("Cards {from}–{to} of {n} to review", { from: page * PER_PAGE + 1, to: page * PER_PAGE + shown.length, n: deck.length })
            : t("Cards {from}–{to} of {n}", { from: page * PER_PAGE + 1, to: page * PER_PAGE + shown.length, n: deck.length })}</span>
          <button className="fc-nav" onClick={() => go(1)} disabled={page >= pages - 1} title={t("Next cards")}><ChevronRight size={14} className="flip-rtl" /></button>
        </span>
        <span className="fc-tally">
          {marked > 0 && t("{knew} known · {review} to review", { knew, review: toReview.length })}
        </span>
      </div>

      <div className="fc-actions">
        {toReview.length > 0 && marked === deck.length && (
          <button className="edit-btn edit-btn--primary" onClick={() => restart(toReview)}>
            <Undo2 size={11} /> {t("Review the {n} again", { n: toReview.length })}
          </button>
        )}
        {(marked > 0 || deck.length < cards.length) && (
          <button className="edit-btn" onClick={() => { setMarks({}); restart(all); }}><RotateCcw size={11} /> {t("Start again")}</button>
        )}
        <button className="edit-btn" onClick={() => downloadText(`${name}.csv`, ankiCsv(cards), "text/csv")} title={t("A CSV file Anki imports (File > Import)")}>
          <Download size={11} /> {t("Export for Anki")}
        </button>
      </div>

      <style>{`
        .fc { display: flex; flex-direction: column; gap: 10px; }
        .fc-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
        @media (max-width: 640px) { .fc-grid { grid-template-columns: 1fr; } }
        .fc-card { perspective: 1000px; height: 190px; cursor: pointer; border-radius: 12px; outline: none; }
        .fc-card:focus-visible .fc-face { box-shadow: 0 0 0 3px var(--accent-glow); border-color: var(--accent); }
        .fc-inner {
          position: relative; width: 100%; height: 100%;
          transition: transform 0.55s cubic-bezier(0.3, 0.7, 0.3, 1); transform-style: preserve-3d;
        }
        .fc-card--flipped .fc-inner { transform: rotateY(180deg); }
        @media (prefers-reduced-motion: reduce) { .fc-inner { transition: none; } }
        .fc-face {
          position: absolute; inset: 0; backface-visibility: hidden; -webkit-backface-visibility: hidden;
          border: 1px solid var(--border-hi); border-radius: 12px; padding: 14px 14px 10px;
          display: flex; flex-direction: column; gap: 8px; overflow: hidden;
        }
        .fc-front { background: var(--surface); }
        .fc-card:hover .fc-front { border-color: var(--accent); }
        .fc-back { background: var(--surface-2); transform: rotateY(180deg); cursor: pointer; }
        .fc-card--knew .fc-face { border-color: var(--green); }
        .fc-card--review .fc-face { border-color: var(--amber); }
        .fc-n {
          align-self: flex-start; min-width: 20px; height: 20px; border-radius: 10px; background: var(--teal-soft); color: var(--teal-strong); font-family: var(--font-mono); font-weight: 600;
          font-size: 11px; display: inline-flex; align-items: center; justify-content: center; padding: 0 6px;
        }
        .fc-text { flex: 1; overflow-y: auto; font-size: 14px; line-height: 1.5; color: var(--text); white-space: pre-wrap; }
        .fc-question { font-weight: 600; display: flex; align-items: center; }
        .fc-hint { font-size: 11px; color: var(--text-3); }
        .fc-back-foot { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 6px; cursor: default; }
        .fc-marks { display: inline-flex; gap: 4px; }
        .fc-mark {
          display: inline-flex; align-items: center; gap: 3px; font: inherit; font-size: 11.5px; padding: 3px 8px;
          border-radius: 6px; border: 1px solid var(--border-hi); background: var(--surface); color: var(--text-2); cursor: pointer;
        }
        .fc-mark--knew:hover, .fc-mark--knew.fc-mark--on { border-color: var(--green); color: var(--green); }
        .fc-mark--review:hover, .fc-mark--review.fc-mark--on { border-color: var(--amber); color: var(--amber); }
        .fc-mark--on { background: var(--surface-3); font-weight: 600; }
        .fc-bar { display: flex; align-items: center; justify-content: space-between; gap: 10px; font-size: 13px; color: var(--text-2); }
        .fc-pager { display: inline-flex; align-items: center; gap: 6px; }
        .fc-nav {
          display: inline-flex; align-items: center; justify-content: center; width: 24px; height: 24px; border-radius: 6px;
          border: 1px solid var(--border-hi); background: var(--surface); color: var(--text-2); cursor: pointer;
        }
        .fc-nav:disabled { opacity: 0.35; cursor: default; }
        .fc-nav:hover:not(:disabled) { border-color: var(--accent); color: var(--accent-2); }
        .fc-tally { font-weight: 600; }
        .fc-actions { display: flex; flex-wrap: wrap; gap: 8px; }
        .fc-actions .edit-btn { display: inline-flex; align-items: center; gap: 4px; padding: 3px 10px; }
      `}</style>
    </div>
  );
}
