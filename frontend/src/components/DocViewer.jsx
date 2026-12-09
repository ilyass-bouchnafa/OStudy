import React, { memo, useCallback, useEffect, useMemo, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { ChevronLeft, ChevronRight, CircleAlert, ExternalLink, Highlighter, Loader2, X, ZoomIn, ZoomOut } from "lucide-react";
import { api, driveUrl } from "../api";
import { highlightPassages } from "../highlight";
import { t, useT } from "../i18n";
import { VIEWER_CSS } from "./viewerStyles";
import { PAPER } from "../styles/paper";

// Built-in viewer for the formats that are not PDF: a Word document as HTML,
// a PowerPoint deck as its slides (text, tables, pictures, speaker notes), a
// text or Markdown file as text. The cited passage is highlighted and
// scrolled into view; for a deck, it is searched on the cited slide first.

const MIN_SCALE = 0.7;
const MAX_SCALE = 2;

// Styles of the Word document, inside its frame
const DOC_CSS = `
  html { font-size: 100%; }
  body { margin: 0; padding: 28px 36px 48px; background: ${PAPER.page}; color: ${PAPER.ink};
         font: 0.95rem/1.6 -apple-system, "Segoe UI", Roboto, Helvetica, Arial, sans-serif; overflow-wrap: break-word; }
  h1, h2, h3, h4, h5, h6 { line-height: 1.3; margin: 1.3em 0 0.5em; }
  h1 { font-size: 1.6em; } h2 { font-size: 1.35em; } h3 { font-size: 1.15em; } h4, h5, h6 { font-size: 1em; }
  p { margin: 0 0 0.7em; }
  ul, ol { padding-left: 1.6em; margin: 0 0 0.7em; }
  table { border-collapse: collapse; margin: 0.8em 0; max-width: 100%; }
  td, th { border: 1px solid ${PAPER.line}; padding: 0.35em 0.6em; vertical-align: top; }
  td p, th p { margin: 0; }
  img { max-width: 100%; height: auto; }
  a { color: ${PAPER.link}; }
  mark.dv-mark { background: ${PAPER.mark}; color: inherit; border-radius: 2px; }
`;

// The document runs no script and loads nothing from outside (the backend
// already keeps only an allow-list of tags and inline raster pictures)
const CSP = "default-src 'none'; img-src data:; style-src 'unsafe-inline'";

const HtmlContent = memo(function HtmlContent({ html, title, excerpts, onMarks, onFrame }) {
  const srcDoc = useMemo(() => `<!doctype html><html><head><meta charset="utf-8">`
    + `<meta http-equiv="Content-Security-Policy" content="${CSP}"><style>${DOC_CSS}</style></head>`
    + `<body>${html}</body></html>`, [html]);
  const onLoad = (e) => {
    const doc = e.target.contentDocument;
    if (!doc) return;
    onFrame(doc);
    onMarks(highlightPassages(doc.body, excerpts));
  };
  return (
    <iframe className="dv-frame" title={title} srcDoc={srcDoc} onLoad={onLoad}
            sandbox="allow-same-origin allow-popups allow-popups-to-escape-sandbox" />
  );
});

const mdComponents = {
  // No picture is fetched from outside: only its description is shown
  img: ({ alt }) => <span className="dv-img-alt">[{alt || t("image")}]</span>,
  a: ({ href, children }) => <a href={href} target="_blank" rel="noopener noreferrer">{children}</a>,
};

function Slide({ slide }) {
  return (
    <section className="dv-slide" data-slide={slide.number}>
      <div className="dv-slide-num">{t("Slide {n}", { n: slide.number })}</div>
      {slide.title && <h2 className="dv-slide-title">{slide.title}</h2>}
      {slide.blocks.map((block, i) => {
        if (block.type === "text") {
          return (
            <div key={i} className="dv-block">
              {block.paragraphs.map((p, j) => (
                <p key={j} className={p.level ? "dv-sub" : undefined} style={{ marginLeft: `${p.level * 1.4}em` }}>{p.text}</p>
              ))}
            </div>
          );
        }
        if (block.type === "table") {
          return (
            <table key={i} className="dv-table">
              <tbody>{block.rows.map((row, r) => <tr key={r}>{row.map((cell, c) => <td key={c}>{cell}</td>)}</tr>)}</tbody>
            </table>
          );
        }
        return <img key={i} className="dv-img" src={block.src} alt={block.alt || ""} />;
      })}
      {slide.notes && (
        <div className="dv-notes">
          <div className="dv-notes-label">{t("Speaker notes")}</div>
          <p>{slide.notes}</p>
        </div>
      )}
    </section>
  );
}

// Rendered once per document: the highlighting changes its DOM afterwards
const TextContent = memo(function TextContent({ view, excerpts, citedSlide, onMarks }) {
  const ref = useRef(null);
  useEffect(() => {
    const root = ref.current;
    let marks = [];
    if (view.kind === "slides") marks = highlightPassages(root.querySelector(`[data-slide="${citedSlide}"]`), excerpts);
    if (!marks.length) marks = highlightPassages(root, excerpts);
    onMarks(marks);
  }, [view, excerpts, citedSlide, onMarks]);

  return (
    <div ref={ref} className={`dv-doc dv-${view.kind}`}>
      {view.kind === "slides" && view.slides.map(s => <Slide key={s.number} slide={s} />)}
      {view.kind === "text" && (view.markdown
        ? <div className="dv-md"><ReactMarkdown remarkPlugins={[remarkGfm]} components={mdComponents}>{view.text}</ReactMarkdown></div>
        : <pre className="dv-pre">{view.text}</pre>)}
    </div>
  );
});

export default function DocViewer({ source, onClose }) {
  const t = useT();
  const [view, setView] = useState(null);
  const [error, setError] = useState(null);
  const [scale, setScale] = useState(1);
  const [found, setFound] = useState(null);             // passage highlighted?
  const citedSlide = Number(source.page) || 1;
  const [slide, setSlide] = useState(citedSlide);
  const bodyRef = useRef(null);
  const marksRef = useRef([]);
  const frameDocRef = useRef(null);
  const excerpts = useMemo(() => source.excerpts || [], [source.excerpts]);
  const slideCount = view?.kind === "slides" ? view.slides.length : 0;

  useEffect(() => {
    let cancelled = false;
    api.getFileView(source.drive_id)
      .then(v => { if (!cancelled) setView(v); })
      .catch(err => { if (!cancelled) setError(err.message); });
    return () => { cancelled = true; };
  }, [source.drive_id]);

  const scrollToSlide = useCallback((n, behavior = "smooth") => {
    const el = bodyRef.current?.querySelector(`[data-slide="${n}"]`);
    if (el?.scrollIntoView) el.scrollIntoView({ block: "start", behavior });
  }, []);

  const showPassage = useCallback((behavior = "smooth") => {
    const first = marksRef.current[0];
    if (first?.scrollIntoView) first.scrollIntoView({ block: "center", behavior });
  }, []);

  const onMarks = useCallback((marks) => {
    marksRef.current = marks;
    // Answers saved before passages were sent have none: open the document, nothing to report
    setFound(excerpts.length ? marks.length > 0 : null);
    if (marks.length) showPassage("auto");
    else scrollToSlide(citedSlide, "auto");
  }, [excerpts, citedSlide, showPassage, scrollToSlide]);

  // Zoom: the Word document scales inside its frame, the other views through their font size
  const scaleRef = useRef(scale);
  const onFrame = useCallback((doc) => {
    frameDocRef.current = doc;
    doc.documentElement.style.fontSize = `${scaleRef.current * 100}%`;
  }, []);
  useEffect(() => {
    scaleRef.current = scale;
    if (frameDocRef.current) frameDocRef.current.documentElement.style.fontSize = `${scale * 100}%`;
  }, [scale]);

  const go = useCallback((delta) => {
    if (!slideCount) return;
    setSlide(s => {
      const next = Math.min(Math.max(1, s + delta), slideCount);
      scrollToSlide(next);
      return next;
    });
  }, [slideCount, scrollToSlide]);

  // The slide counter follows the scrolling
  const onScroll = useCallback(() => {
    const body = bodyRef.current;
    if (!slideCount || !body) return;
    const top = body.getBoundingClientRect().top + 80;
    let current = 1;
    for (const el of body.querySelectorAll("[data-slide]")) {
      if (el.getBoundingClientRect().top <= top) current = Number(el.dataset.slide);
      else break;
    }
    setSlide(current);
  }, [slideCount]);

  useEffect(() => {
    const onKey = (e) => {
      if (e.key === "Escape") onClose();
      if (!slideCount || e.target.tagName === "INPUT") return;
      if (e.key === "ArrowRight" || e.key === "PageDown") { e.preventDefault(); go(1); }
      if (e.key === "ArrowLeft" || e.key === "PageUp") { e.preventDefault(); go(-1); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [go, onClose, slideCount]);

  const zoom = (delta) => setScale(s => Math.round(Math.min(MAX_SCALE, Math.max(MIN_SCALE, s + delta)) * 100) / 100);
  const isHtml = view?.kind === "html";

  return (
    <div className="pv-backdrop" onClick={onClose}>
      <div className="pv-panel" role="dialog" aria-modal="true" aria-label={source.file} onClick={(e) => e.stopPropagation()}>
        <div className="pv-header">
          <div className="pv-title" title={source.path || source.file}>{source.file}</div>
          <div className="pv-tools">
            {slideCount > 0 && (
              <>
                <button className="pv-btn" onClick={() => go(-1)} disabled={slide <= 1} title={t("Previous slide")}><ChevronLeft size={16} className="flip-rtl" /></button>
                <span className="pv-page">
                  {slide} / {slideCount}
                  {slide !== citedSlide && (
                    <button className="pv-back" onClick={() => { setSlide(citedSlide); scrollToSlide(citedSlide); }}
                            title={t("Back to the cited slide")}>{t("slide")} {citedSlide}</button>
                  )}
                </span>
                <button className="pv-btn" onClick={() => go(1)} disabled={slide >= slideCount} title={t("Next slide")}><ChevronRight size={16} className="flip-rtl" /></button>
              </>
            )}
            {found && (
              <button className="pv-btn" onClick={() => showPassage()} title={t("Back to the cited passage")}><Highlighter size={15} /></button>
            )}
            <button className="pv-btn" onClick={() => zoom(-0.15)} disabled={!view || scale <= MIN_SCALE} title={t("Zoom out")}><ZoomOut size={15} /></button>
            <button className="pv-btn" onClick={() => zoom(0.15)} disabled={!view || scale >= MAX_SCALE} title={t("Zoom in")}><ZoomIn size={15} /></button>
            <a className="pv-btn" href={driveUrl(source.drive_id)} target="_blank" rel="noopener noreferrer" title={t("Open in Google Drive")}>
              <ExternalLink size={14} />
            </a>
            <button className="pv-btn" onClick={onClose} title={t("Close")}><X size={16} /></button>
          </div>
        </div>

        {found === false && <p className="pv-note">{t("The cited passage could not be located precisely in this document.")}</p>}
        {view?.omitted_images > 0 && (
          <p className="pv-info">
            {t("{n} pictures not shown (format not displayable or too large); open the file in Drive to see them.", { n: view.omitted_images })}
          </p>
        )}
        {view?.truncated && <p className="pv-info">{t("Only the beginning of this file is shown.")}</p>}

        <div className={`pv-body${isHtml ? " dv-frame-body" : ""}`} ref={bodyRef} onScroll={onScroll}>
          {error ? (
            <p className="pv-error"><CircleAlert size={14} /> {error}</p>
          ) : !view ? (
            <div className="pv-loading"><Loader2 size={20} className="pv-spin" /></div>
          ) : view.kind === "pdf" ? (
            <p className="pv-error"><CircleAlert size={14} /> {t("This file opens as a PDF.")}</p>
          ) : isHtml ? (
            <HtmlContent html={view.html} title={source.file} excerpts={excerpts} onMarks={onMarks} onFrame={onFrame} />
          ) : (
            <div className="dv-zoom" style={{ fontSize: `${15 * scale}px` }}>
              <TextContent view={view} excerpts={excerpts} citedSlide={citedSlide} onMarks={onMarks} />
            </div>
          )}
        </div>
      </div>

      <style>{VIEWER_CSS + `
        .pv-info { font-size: 12px; color: var(--text-2); padding: 6px 14px; background: var(--surface); border-bottom: 1px solid var(--border); }
        .dv-frame-body { padding: 0; overflow: hidden; display: flex; }
        .dv-frame { flex: 1; width: 100%; border: none; background: var(--paper); }
        .dv-zoom { max-width: 760px; margin: 0 auto; }
        .dv-doc { color: var(--paper-ink); line-height: 1.6; overflow-wrap: break-word; }
        .dv-doc mark.dv-mark { background: var(--mark); color: inherit; border-radius: 2px; }
        .dv-text { background: var(--paper); padding: 24px 28px; box-shadow: 0 2px 12px var(--shadow-tint); }
        .dv-pre { margin: 0; white-space: pre-wrap; font: 0.9em/1.55 ui-monospace, "Cascadia Mono", Consolas, monospace; }
        .dv-md h1 { font-size: 1.6em; } .dv-md h2 { font-size: 1.35em; } .dv-md h3 { font-size: 1.15em; }
        .dv-md h1, .dv-md h2, .dv-md h3, .dv-md h4 { line-height: 1.3; margin: 1.2em 0 0.5em; }
        .dv-md p, .dv-md ul, .dv-md ol { margin: 0 0 0.7em; }
        .dv-md pre { background: var(--surface-2); padding: 10px 12px; border-radius: 6px; overflow: auto; }
        .dv-md code { font-family: ui-monospace, Consolas, monospace; font-size: 0.9em; }
        .dv-md table { border-collapse: collapse; } .dv-md td, .dv-md th { border: 1px solid var(--paper-line); padding: 0.3em 0.6em; }
        .dv-img-alt { color: var(--text-2); font-style: italic; }
        .dv-slides { display: flex; flex-direction: column; gap: 16px; }
        .dv-slide {
          background: var(--paper); padding: 18px 26px 20px; border-radius: 6px;
          box-shadow: 0 2px 12px var(--shadow-tint); scroll-margin-top: 12px;
        }
        .dv-slide-num { font-size: 0.75em; color: var(--text-3); text-transform: uppercase; letter-spacing: 0.04em; }
        .dv-slide-title { font-size: 1.3em; line-height: 1.3; margin: 0.2em 0 0.6em; }
        .dv-block { margin-bottom: 0.6em; }
        .dv-block p { margin: 0 0 0.3em; white-space: pre-wrap; }
        .dv-block p.dv-sub { font-size: 0.93em; color: var(--paper-ink-2); }
        .dv-table { border-collapse: collapse; margin: 0.4em 0 0.8em; font-size: 0.92em; }
        .dv-table td { border: 1px solid var(--paper-line); padding: 0.3em 0.6em; vertical-align: top; white-space: pre-wrap; }
        .dv-img { display: block; max-width: 100%; max-height: 420px; margin: 0.4em 0 0.8em; }
        .dv-notes { margin-top: 0.8em; padding: 0.6em 0.8em; background: var(--surface-2); border-radius: 6px; font-size: 0.9em; }
        .dv-notes-label { font-size: 0.8em; font-weight: 600; color: var(--text-2); margin-bottom: 0.2em; }
        .dv-notes p { margin: 0; white-space: pre-wrap; }
      `}</style>
    </div>
  );
}
