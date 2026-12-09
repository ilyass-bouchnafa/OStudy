import React, { useState } from "react";
import { CheckCircle2, ChevronDown, ChevronUp, CircleAlert, Clock, Copy, FileText, Loader2, X } from "lucide-react";
import { ACTIVE, describe, summary } from "../imports";
import { Notice } from "./States";
import { useT } from "../i18n";

// Progress of the files being imported, one line per file
export default function ImportTray({ items, onDismiss, onClearFinished }) {
  const t = useT();
  const [collapsed, setCollapsed] = useState(false);
  if (!items.length) return null;
  const anyFinished = items.some(i => !ACTIVE.has(i.status));
  // A PDF being read may hold scanned pages: OCR takes about 7 s a page
  const readingPdf = items.some(i => i.status === "indexing" && /\.pdf$/i.test(i.name || ""));

  return (
    <div className="it" role="status" aria-live="polite">
      <div className="it-head">
        <span className="it-summary">{summary(items)}</span>
        {anyFinished && <button className="it-link" onClick={onClearFinished}>{t("Clear")}</button>}
        <button className="it-icon" onClick={() => setCollapsed(c => !c)} title={collapsed ? t("Show the files") : t("Hide the files")}>
          {collapsed ? <ChevronUp size={14} /> : <ChevronDown size={14} />}
        </button>
      </div>
      {!collapsed && (
        <ul className="it-list">
          {items.map(item => (
            <li key={item.key} className={`it-row it-row--${item.status}`}>
              <span className="it-state">
                {ACTIVE.has(item.status) ? <Loader2 size={13} className="it-spin" />
                  : item.status === "indexed" ? <CheckCircle2 size={13} />
                  : item.status === "duplicate" ? <Copy size={13} />
                  : item.status === "empty" ? <FileText size={13} />
                  : <CircleAlert size={13} />}
              </span>
              <span className="it-name" title={item.name}>{item.name}</span>
              <span className="it-detail" title={describe(item)}>{describe(item)}</span>
              {!ACTIVE.has(item.status) && (
                <button className="it-icon" onClick={() => onDismiss(item.key)} title={t("Dismiss")}><X size={12} /></button>
              )}
              {item.status === "indexing" && item.ocr && (
                <span className="os-meter it-meter" role="progressbar" aria-label={t("{name}: scanned pages read", { name: item.name })}
                      aria-valuemin={0} aria-valuemax={item.ocr.pages} aria-valuenow={item.ocr.page}>
                  <span className="os-meter-fill" style={{ width: `${Math.round((100 * item.ocr.page) / item.ocr.pages)}%` }} />
                </span>
              )}
            </li>
          ))}
        </ul>
      )}
      {!collapsed && readingPdf && (
        <Notice icon={Clock} title={t("Scanned pages take longer")} className="it-note">
          {t("About 7 seconds a page. You can keep asking meanwhile: each file joins the search as soon as it's read.")}
        </Notice>
      )}

      <style>{`
        .it { border: 1px solid var(--border-hi); border-radius: 10px; background: var(--surface); margin-bottom: 8px; overflow: hidden; }
        .it-head { display: flex; align-items: center; gap: 8px; padding: 6px 10px; font-size: 12.5px; font-weight: 600; color: var(--text-2); }
        .it-summary { flex: 1; }
        .it-note { margin: 0 8px 8px; box-shadow: none; }
        .it-link { border: none; background: none; color: var(--accent-2); font: inherit; font-weight: 500; cursor: pointer; padding: 0 4px; }
        .it-icon { display: inline-flex; border: none; background: none; color: var(--text-3); cursor: pointer; padding: 2px; border-radius: 4px; }
        .it-icon:hover { color: var(--text); background: var(--surface-2); }
        .it-list { list-style: none; margin: 0; padding: 0 0 4px; max-height: 180px; overflow-y: auto; }
        .it-row { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 8px; padding: 3px 10px; font-size: 12.5px; }
        .it-meter { flex-basis: 100%; margin-inline-start: 21px; }
        .it-state { display: inline-flex; flex-shrink: 0; color: var(--text-3); }
        .it-row--indexed .it-state { color: var(--green); }
        .it-row--duplicate .it-state, .it-row--empty .it-state { color: var(--amber); }
        .it-row--error .it-state { color: var(--red); }
        .it-name { font-weight: 500; min-width: 0; max-width: 45%; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
        .it-detail { flex: 1; min-width: 0; color: var(--text-2); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
        .it-row--error .it-detail { color: var(--red); }
        .it-spin { animation: itSpin 0.9s linear infinite; color: var(--accent-2); }
        @keyframes itSpin { to { transform: rotate(360deg); } }
        @media (prefers-reduced-motion: reduce) { .it-spin { animation-duration: 2.4s; } }
      `}</style>
    </div>
  );
}
