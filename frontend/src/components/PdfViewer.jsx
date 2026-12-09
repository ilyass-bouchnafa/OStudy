import React, { useCallback, useEffect, useRef, useState } from "react";
import * as pdfjsLib from "pdfjs-dist/build/pdf";
import { ChevronLeft, ChevronRight, CircleAlert, ExternalLink, Loader2, X, ZoomIn, ZoomOut } from "lucide-react";
import { driveUrl, fileContentUrl } from "../api";
import { passageMatches } from "../passageMatch";
import { useT } from "../i18n";
import { VIEWER_CSS } from "./viewerStyles";

// Built-in viewer: opens a cited PDF at the cited page and highlights the
// passage the answer used. pdf.js runs in a local worker (no CDN), and
// isEvalSupported is off: font code is never compiled with eval
// (CVE-2024-4367 affects pdf.js before 4.2.67).
pdfjsLib.GlobalWorkerOptions.workerSrc = new URL("pdfjs-dist/build/pdf.worker.min.js", import.meta.url).toString();

export default function PdfViewer({ source, onClose }) {
  const t = useT();
  const [doc, setDoc] = useState(null);
  const [page, setPage] = useState(Number(source.page) || 1);
  const [scale, setScale] = useState(1.25);
  const [error, setError] = useState(null);
  const [rendering, setRendering] = useState(true);
  const [found, setFound] = useState(null);           // passage highlighted on the cited page?
  const canvasRef = useRef(null);
  const textRef = useRef(null);
  const bodyRef = useRef(null);
  const citedPage = Number(source.page) || 1;

  // Load the file once
  useEffect(() => {
    let cancelled = false;
    let loaded = null;
    setDoc(null);
    setError(null);
    (async () => {
      try {
        const res = await fetch(fileContentUrl(source.drive_id), { credentials: "include" });
        if (!res.ok) {
          const err = await res.json().catch(() => ({}));
          throw new Error(err.detail || t("The file could not be opened ({status}).", { status: res.status }));
        }
        const data = new Uint8Array(await res.arrayBuffer());
        loaded = await pdfjsLib.getDocument({ data, isEvalSupported: false }).promise;
        if (cancelled) { loaded.destroy(); return; }
        setDoc(loaded);
        setPage(p => Math.min(Math.max(1, p), loaded.numPages));
      } catch (err) {
        if (!cancelled) setError(err.message);
      }
    })();
    return () => { cancelled = true; if (loaded) loaded.destroy(); };
  }, [source.drive_id]);

  // Render the current page: canvas, then the text layer used for highlighting
  useEffect(() => {
    if (!doc) return;
    let cancelled = false;
    let task = null;
    setRendering(true);
    (async () => {
      try {
        const pdfPage = await doc.getPage(page);
        if (cancelled) return;
        const viewport = pdfPage.getViewport({ scale });
        const ratio = window.devicePixelRatio || 1;
        const canvas = canvasRef.current;
        canvas.width = Math.floor(viewport.width * ratio);
        canvas.height = Math.floor(viewport.height * ratio);
        canvas.style.width = `${Math.floor(viewport.width)}px`;
        canvas.style.height = `${Math.floor(viewport.height)}px`;
        task = pdfPage.render({
          canvasContext: canvas.getContext("2d"), viewport,
          transform: ratio !== 1 ? [ratio, 0, 0, ratio, 0, 0] : null,
        });
        await task.promise;
        if (cancelled) return;

        const layer = textRef.current;
        layer.innerHTML = "";
        layer.style.setProperty("--scale-factor", viewport.scale);
        const textDivs = [];
        const textContentItemsStr = [];
        await pdfjsLib.renderTextLayer({
          textContentSource: await pdfPage.getTextContent(), container: layer, viewport, textDivs, textContentItemsStr,
        }).promise;
        if (cancelled) return;

        // Answers saved before passages were sent have none: open the page, nothing to report.
        // A page read by OCR has no text layer: nothing to look for (see the note below)
        if (page === citedPage && !source.ocr && (source.excerpts || []).length) {
          const matches = passageMatches(textContentItemsStr, source.excerpts || []);
          matches.forEach((m, i) => { if (m) textDivs[i].classList.add("pv-mark"); });
          const first = textDivs[matches.indexOf(true)];
          setFound(Boolean(first));
          if (first) first.scrollIntoView({ block: "center" });
        }
      } catch (err) {
        if (!cancelled && err?.name !== "RenderingCancelledException") setError(err.message);
      } finally {
        if (!cancelled) setRendering(false);
      }
    })();
    return () => { cancelled = true; if (task) task.cancel(); };
  }, [doc, page, scale, citedPage, source.excerpts, source.ocr]);

  const go = useCallback((delta) => {
    setPage(p => (doc ? Math.min(Math.max(1, p + delta), doc.numPages) : p));
    if (bodyRef.current) bodyRef.current.scrollTop = 0;
  }, [doc]);

  useEffect(() => {
    const onKey = (e) => {
      if (e.key === "Escape") onClose();
      if (e.target.tagName === "INPUT") return;
      if (e.key === "ArrowRight" || e.key === "PageDown") go(1);
      if (e.key === "ArrowLeft" || e.key === "PageUp") go(-1);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [go, onClose]);

  return (
    <div className="pv-backdrop" onClick={onClose}>
      <div className="pv-panel" role="dialog" aria-modal="true" aria-label={t("{file}, page {page}", { file: source.file, page })}
           onClick={(e) => e.stopPropagation()}>
        <div className="pv-header">
          <div className="pv-title" title={source.path || source.file}>{source.file}</div>
          <div className="pv-tools">
            <button className="pv-btn" onClick={() => go(-1)} disabled={!doc || page <= 1} title={t("Previous page")}><ChevronLeft size={16} className="flip-rtl" /></button>
            <span className="pv-page">
              {page}{doc ? ` / ${doc.numPages}` : ""}
              {page !== citedPage && (
                <button className="pv-back" onClick={() => setPage(citedPage)} title={t("Back to the cited page")}>{t("p.")} {citedPage}</button>
              )}
            </span>
            <button className="pv-btn" onClick={() => go(1)} disabled={!doc || page >= doc.numPages} title={t("Next page")}><ChevronRight size={16} className="flip-rtl" /></button>
            <button className="pv-btn" onClick={() => setScale(s => Math.max(0.6, s - 0.25))} title={t("Zoom out")}><ZoomOut size={15} /></button>
            <button className="pv-btn" onClick={() => setScale(s => Math.min(3, s + 0.25))} title={t("Zoom in")}><ZoomIn size={15} /></button>
            <a className="pv-btn" href={driveUrl(source.drive_id)} target="_blank" rel="noopener noreferrer" title={t("Open in Google Drive")}>
              <ExternalLink size={14} />
            </a>
            <button className="pv-btn" onClick={onClose} title={t("Close")}><X size={16} /></button>
          </div>
        </div>

        {page === citedPage && found === false && !rendering && (
          <p className="pv-note">{t("The cited passage could not be located precisely on this page.")}</p>
        )}
        {page === citedPage && source.ocr && (
          <div className="pv-note pv-note--ocr">
            {t("This page is a scan: its text was read by OCR, so the passage cannot be highlighted on the image.")}
            {(source.excerpts || [])[0] && <blockquote className="pv-ocr-text">{source.excerpts[0]}</blockquote>}
          </div>
        )}

        <div className="pv-body" ref={bodyRef}>
          {error ? (
            <p className="pv-error"><CircleAlert size={14} /> {error}</p>
          ) : (
            <div className="pv-page-wrap">
              {(!doc || rendering) && <div className="pv-loading"><Loader2 size={20} className="pv-spin" /></div>}
              <canvas ref={canvasRef} />
              <div ref={textRef} className="pv-text" />
            </div>
          )}
        </div>
      </div>

      <style>{VIEWER_CSS + `
        .pv-page-wrap {
          position: relative; width: max-content; margin: 0 auto;
          background: var(--paper); box-shadow: 0 2px 12px var(--shadow-tint);
        }
        .pv-page-wrap canvas { display: block; }
        /* Text layer (positions follow pdf.js): transparent text over the canvas, selectable */
        .pv-text {
          position: absolute; inset: 0; overflow: hidden; line-height: 1; text-align: initial;
          -webkit-text-size-adjust: none; text-size-adjust: none; forced-color-adjust: none; transform-origin: 0 0;
        }
        .pv-text span, .pv-text br {
          color: transparent; position: absolute; white-space: pre; cursor: text; transform-origin: 0% 0%;
        }
        .pv-text ::selection { background: var(--teal-line); }
        .pv-text .pv-mark { background: var(--mark); border-radius: 2px; }
        .pv-text .endOfContent { display: block; position: absolute; inset: 100% 0 0; z-index: -1; cursor: default; user-select: none; }

      `}</style>
    </div>
  );
}
