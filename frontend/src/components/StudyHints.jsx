import React, { useState } from "react";
import { Lightbulb } from "lucide-react";
import { useT } from "../i18n";

// The hints asked on a question of a quiz or of an exam: each one stays under the question
export function HintNotes({ hints = [] }) {
  return hints.map((hint, i) => (
    <div key={i} className="hn" role="note">
      <Lightbulb aria-hidden="true" />
      <span>{hint}</span>
      <style>{`
        .hn {
          display: flex; align-items: flex-start; gap: var(--space-2); padding: 8px var(--space-3); border-radius: var(--radius-md);
          background: var(--teal-tint); border: 1px solid var(--teal-line); font-size: 13.5px; line-height: 1.55; color: var(--ink);
          animation: os-rise var(--dur-3) var(--ease-out) both;
        }
        .hn svg { flex-shrink: 0; width: 15px; height: 15px; margin-top: 3px; color: var(--teal-strong); }
        .hn span { min-width: 0; overflow-wrap: anywhere; }
      `}</style>
    </div>
  ));
}

// onHint: asks the next hint (a promise); most: how many there are for this kind of question
export function HintButton({ count = 0, most, onHint, disabled }) {
  const t = useT();
  const [asking, setAsking] = useState(false);
  if (!onHint || count >= most) return null;
  const ask = () => { setAsking(true); Promise.resolve(onHint()).catch(() => {}).finally(() => setAsking(false)); };
  return (
    <button type="button" className="os-btn os-btn--quiet hn-btn" onClick={ask} disabled={asking || disabled}>
      <Lightbulb size={13} /> {asking ? t("Looking for a hint…") : count ? t("Another hint") : t("A hint")}
      <style>{`
        .hn-btn { height: 32px; font-size: 12.5px; }
        .hn-btn svg { width: 14px; height: 14px; color: var(--teal-strong); }
        .hn-btn:disabled { opacity: 0.6; cursor: default; }
      `}</style>
    </button>
  );
}
