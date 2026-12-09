import React, { useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { Download, FileDown, FileText, Loader2, Printer } from "lucide-react";
import { api } from "../api";
import { PAPER } from "../styles/paper";
import { downloadBlob, downloadText, fileNameOf } from "../download";
import { currentLanguage, directionOf, t, useT } from "../i18n";

const escape = (text) => String(text).replace(/[&<>"]/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
const unit = (s) => (s.format === "pptx" || s.format === "gslides" ? t("Slide") : t("Page"));

export function sourceLines(sources = []) {
  return [...new Set(sources.map(s => `${s.file}, ${unit(s)} ${s.page}`))];
}

// The result as Markdown: its title, the text, then the pages cited
export function exportMarkdown(title, content, sources) {
  const lines = sourceLines(sources);
  return `# ${title}\n\n${content.trim()}\n` + (lines.length ? `\n## ${t("Sources")}\n\n${lines.map(l => `- ${l}`).join("\n")}\n` : "");
}

// A whole conversation: each question as a heading, its answer, then the pages
// that answer cited. Errors and an answer still being written are left out.
export function conversationMarkdown(messages = []) {
  const parts = [];
  for (const m of messages) {
    if (m.error || m.streaming || !m.content?.trim()) continue;
    if (m.role === "user") {
      parts.push(`## ${m.content.trim().replace(/\s+/g, " ")}`);
      continue;
    }
    const lines = sourceLines(m.sources);
    parts.push(m.content.trim() + (lines.length ? `\n\n*${t("Sources")}: ${lines.join(" · ")}*` : ""));
  }
  return parts.join("\n\n");
}

// A printable page: the browser's "Save as PDF" makes the PDF. The renderer
// to HTML is loaded only when asked (it would add ~27 kB to every page load).
export async function printableHtml(title, content, sources) {
  const { renderToStaticMarkup } = await import("react-dom/server");
  const body = renderToStaticMarkup(<ReactMarkdown remarkPlugins={[remarkGfm]}>{content}</ReactMarkdown>);
  const lines = sourceLines(sources);
  return `<!doctype html><html lang="${currentLanguage()}" dir="${directionOf(currentLanguage())}"><head><meta charset="utf-8"><title>${escape(title)}</title><style>
    body { font-family: Georgia, "Times New Roman", serif; max-width: 760px; margin: 32px auto; padding: 0 24px; line-height: 1.55; color: ${PAPER.ink}; background: ${PAPER.page}; }
    h1 { font-size: 22px; margin-bottom: 2px; } .date { color: ${PAPER.muted}; font-size: 12px; margin-bottom: 20px; }
    table { border-collapse: collapse; width: 100%; margin: 12px 0; } th, td { border: 1px solid ${PAPER.line}; padding: 6px 8px; vertical-align: top; text-align: start; }
    th { background: ${PAPER.tint}; } code { font-family: Consolas, monospace; background: ${PAPER.tint}; padding: 0 3px; }
    li { margin: 2px 0; } .sources { margin-top: 24px; font-size: 13px; color: ${PAPER.muted}; }
    @media print { body { margin: 0 auto; } }
  </style></head><body><h1>${escape(title)}</h1><div class="date">OStudy · ${new Date().toLocaleDateString(currentLanguage())}</div>${body}${
    lines.length ? `<div class="sources"><h2>${t("Sources")}</h2><ul>${lines.map(l => `<li>${escape(l)}</li>`).join("")}</ul></div>` : ""
  }</body></html>`;
}

// Export of one result: Word (made by the backend), PDF (printed by the browser), Markdown
export default function ExportMenu({ title, content, sources = [], buttonClassName = "copy-btn", below = false,
                                     label, iconSize = 12 }) {
  const t = useT();
  label = label || t("Export: Word, PDF or Markdown");
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);
  const ref = useRef(null);

  useEffect(() => {
    if (!open) return undefined;
    const outside = (e) => { if (ref.current && !ref.current.contains(e.target)) setOpen(false); };
    document.addEventListener("mousedown", outside);
    return () => document.removeEventListener("mousedown", outside);
  }, [open]);

  const name = fileNameOf(title);
  const word = async () => {
    setBusy(true);
    setError(null);
    try {
      downloadBlob(`${name}.docx`, await api.exportDocx({ title, content, sources }));
      setOpen(false);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy(false);
    }
  };
  const pdf = async () => {
    // Opened at the click, before anything is awaited: otherwise the browser blocks it
    const page = window.open("", "_blank");
    if (!page) { setError(t("The browser blocked the print window: allow pop-ups for this site.")); return; }
    setOpen(false);
    page.document.write(await printableHtml(title, content, sources));
    page.document.close();
    page.focus();
    setTimeout(() => page.print(), 250);
  };
  const markdown = () => { downloadText(`${name}.md`, exportMarkdown(title, content, sources), "text/markdown"); setOpen(false); };

  return (
    <span className="export" ref={ref}>
      <button className={`${buttonClassName}${open ? " copy-btn--on" : ""}`} onClick={() => { setOpen(v => !v); setError(null); }}
              title={label} aria-label={label} aria-expanded={open}>
        {busy ? <Loader2 size={iconSize} className="export-spin" /> : <Download size={iconSize} />}
      </button>
      {open && (
        <div className={`export-menu${below ? " export-menu--below" : ""}`} role="menu">
          <button role="menuitem" onClick={word} disabled={busy}><FileText size={13} /> Word (.docx)</button>
          <button role="menuitem" onClick={pdf}><Printer size={13} /> {t("PDF (print)")}</button>
          <button role="menuitem" onClick={markdown}><FileDown size={13} /> Markdown (.md)</button>
          {error && <p className="export-error">{error}</p>}
        </div>
      )}
      <style>{`
        .export { position: relative; display: inline-flex; }
        .copy-btn--on { color: var(--accent-2); border-color: var(--accent); }
        .export-menu {
          position: absolute; bottom: calc(100% + 6px); inset-inline-end: 0; z-index: 20; min-width: 170px;
          background: var(--surface); border: 1px solid var(--border-hi); border-radius: 9px; padding: 4px;
          box-shadow: 0 8px 24px var(--shadow-tint); display: flex; flex-direction: column;
        }
        .export-menu--below { bottom: auto; top: calc(100% + 6px); }
        .export-menu button {
          display: flex; align-items: center; gap: 8px; padding: 6px 10px; border: none; background: none; border-radius: 6px;
          font: inherit; font-size: 12.5px; color: var(--text); cursor: pointer; text-align: start;
        }
        .export-menu button:hover:not(:disabled) { background: var(--surface-2); color: var(--accent-2); }
        .export-error { font-size: 11.5px; color: var(--red); padding: 4px 10px; max-width: 220px; }
        .export-spin { animation: exportSpin 0.9s linear infinite; }
        @keyframes exportSpin { to { transform: rotate(360deg); } }
      `}</style>
    </span>
  );
}
