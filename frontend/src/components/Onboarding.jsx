import React, { useEffect, useRef, useState } from "react";
import { FileText, FolderSync, Loader2, Upload } from "lucide-react";
import { BrandLink } from "./Brand";
import { DriveDisconnected, Notice } from "./States";
import { suggestionsFrom } from "./ChatWindow";
import { ACCEPTED_EXTENSIONS, ACTIVE } from "../imports";

export const ONBOARDED_KEY = "ostudy-onboarded";
const STEPS = ["Your courses", "Reading", "Ready"];
const REFRESH_MS = 2000;

// Shown at the first launch, when the library is empty (once the list of files
// is known), and never again once finished or skipped
export function shouldOnboard({ filesLoaded, files, storage = window.localStorage }) {
  if (!filesLoaded || files.length > 0) return false;
  try {
    return !storage.getItem(ONBOARDED_KEY);
  } catch {
    return false;
  }
}

export function markOnboarded(storage = window.localStorage) {
  try {
    storage.setItem(ONBOARDED_KEY, "1");
  } catch {
    /* private browsing: shown again next time */
  }
}

const STATUS_LABEL = { indexed: "Read", empty: "No text", error: "Error", duplicate: "Already there", waiting: "Waiting",
                       queued: "Waiting", uploading: "Sending", indexing: "Reading" };

// First launch: where the courses are, reading them (real progress), then the
// first questions. Every step runs the app's own flows: sync, import, files.
export default function Onboarding({ files, imports, syncing, syncError, onSync, onImport, onRefresh, onAsk, onDone,
                                     drive = null, onConnectDrive }) {
  const [step, setStep] = useState(0);
  const inputRef = useRef(null);
  const rootRef = useRef(null);

  // A dialog over the whole app: the page behind cannot be reached by Tab or a screen reader
  useEffect(() => {
    const behind = [...(rootRef.current?.parentElement?.children || [])].filter(el => el !== rootRef.current);
    behind.forEach(el => el.setAttribute("inert", ""));
    return () => behind.forEach(el => el.removeAttribute("inert"));
  }, []);
  // Each step starts at its title, read first
  useEffect(() => { rootRef.current?.querySelector("h1")?.focus(); }, [step]);
  const indexed = files.filter(f => f.status === "indexed");
  const importing = imports.some(i => ACTIVE.has(i.status));
  const busy = syncing || importing;

  // While the documents are read, the list of files grows: look again every 2 s
  useEffect(() => {
    if (step !== 1 || !busy) return undefined;
    const timer = setInterval(onRefresh, REFRESH_MS);
    return () => clearInterval(timer);
  }, [step, busy, onRefresh]);

  const finish = () => {
    markOnboarded();
    onDone();
  };
  // Drive never authorized, or refused: Google's page first; the app syncs once it is connected
  const needsAuth = drive?.state === "not_authorized" && Boolean(onConnectDrive);
  const noDrive = drive?.state === "not_configured";
  const [waitingDrive, setWaitingDrive] = useState(false);
  useEffect(() => {
    if (waitingDrive && drive?.state === "connected") {
      setWaitingDrive(false);
      setStep(1);
    }
  }, [waitingDrive, drive?.state]);
  const startSync = () => {
    if (needsAuth) {
      setWaitingDrive(true);
      onConnectDrive();
      return;
    }
    onSync();
    setStep(1);
  };
  const pick = (e) => {
    const chosen = [...e.target.files];
    e.target.value = "";
    if (chosen.length) {
      onImport(chosen);
      setStep(1);
    }
  };

  // The rows of the reading step: the files read so far, then the imports still on their way
  const rows = [
    ...imports.filter(i => i.status !== "indexed").map(i => ({ key: i.key, name: i.name, status: i.status, ocr: i.ocr })),
    ...files.filter(f => f.status !== "excluded").map(f => ({ key: f.drive_id, name: f.name, status: f.status, ocr: f.ocr })),
  ].slice(0, 8);

  return (
    <div className="ob" role="dialog" aria-modal="true" aria-labelledby="ob-title" ref={rootRef}>
      <header className="ob-head">
        <BrandLink className="ob-brand" onClick={() => {}} />
        <ol className="ob-steps" aria-label="Progress">
          {STEPS.map((label, i) => (
            <li key={label} className={i <= step ? "ob-step--on" : ""} aria-current={i === step ? "step" : undefined}
                title={label} />
          ))}
        </ol>
        <button className="os-btn os-btn--quiet" onClick={finish}>Skip for now</button>
      </header>

      <main className="ob-main">
        {step === 0 && (
          <section className="ob-panel os-rise" key="source">
            <span className="ob-count">Step 1 of 3</span>
            <h1 id="ob-title" tabIndex={-1}>Where are your courses?</h1>
            <p className="ob-lead">OStudy only answers from the documents you give it, and cites the page each answer comes from.</p>
            <div className="ob-picks">
              <button className="ob-pick" onClick={startSync} disabled={syncing || noDrive || drive?.state === "connecting"}>
                <span className="ob-pick-icon"><FolderSync /></span>
                <span className="ob-pick-text">
                  <strong>Google Drive</strong>
                  <span>{noDrive ? "Not set up on this server yet"
                    : needsAuth ? "Connect your Google account, then read the folder"
                    : "Sync the Drive folder set up for OStudy"}</span>
                </span>
              </button>
              <button className="ob-pick" onClick={() => inputRef.current?.click()}>
                <span className="ob-pick-icon"><Upload /></span>
                <span className="ob-pick-text">
                  <strong>Upload files</strong>
                  <span>PDF, Word, PowerPoint, text or Markdown</span>
                </span>
              </button>
            </div>
            <input ref={inputRef} type="file" multiple accept={ACCEPTED_EXTENSIONS.join(",")} hidden onChange={pick}
                   data-testid="ob-file-input" />
            {drive?.state === "connecting" && <DriveDisconnected drive={drive} />}
            {waitingDrive && drive?.state === "not_authorized" && drive.message && (
              <Notice tone="danger" title="Google Drive is not connected">{drive.message}</Notice>
            )}
            {syncError && (
              <Notice tone="danger" title="Google Drive could not be synced">{syncError}</Notice>
            )}
          </section>
        )}

        {step === 1 && (
          <section className="ob-panel os-rise" key="reading">
            <span className="ob-count">Step 2 of 3</span>
            <h1 id="ob-title" tabIndex={-1}>{busy ? "Reading your documents…" : indexed.length ? "Your documents are read" : "Nothing read yet"}</h1>
            <p className="ob-lead" role="status" aria-live="polite">
              {indexed.length} file{indexed.length === 1 ? "" : "s"} ready to search
              {busy ? ", more on the way." : "."}
            </p>
            {rows.length > 0 && (
              <ul className="ob-files">
                {rows.map(r => (
                  <li key={r.key} className={`ob-file ob-file--${r.status}`}>
                    {ACTIVE.has(r.status)
                      ? <Loader2 className="ob-spin" aria-hidden="true" /> : <FileText aria-hidden="true" />}
                    <span className="ob-file-name">{r.name}</span>
                    <span className="ob-file-status">
                      {r.status === "indexing" && r.ocr ? `OCR · page ${r.ocr.page} of ${r.ocr.pages}` : STATUS_LABEL[r.status] || r.status}
                    </span>
                  </li>
                ))}
              </ul>
            )}
            {busy && (
              <Notice title="Scanned pages take longer">
                About 7 seconds a page, read on your computer. You can start as soon as one file is ready:
                the others join the search when they are read.
              </Notice>
            )}
            {!busy && syncError && (
              <Notice tone="danger" title="Google Drive could not be synced">{syncError}</Notice>
            )}
            <div className="ob-actions">
              <button className="os-btn os-btn--secondary" onClick={() => setStep(0)}>Back</button>
              <button className="os-btn os-btn--primary" onClick={() => setStep(2)} disabled={!indexed.length}>
                Continue
              </button>
            </div>
          </section>
        )}

        {step === 2 && (
          <section className="ob-panel ob-panel--ready os-rise" key="ready">
            <span className="ob-count">Step 3 of 3</span>
            <h1 id="ob-title" tabIndex={-1}>Your tutor is ready.</h1>
            <p className="ob-lead">Start with one of these, drawn from your courses.</p>
            <div className="os-cards ob-cards">
              {suggestionsFrom(indexed).map((s, i) => (
                <button key={s.text} className="os-card" onClick={() => { finish(); onAsk(s.text); }}>
                  <span className="os-card-num">{String(i + 1).padStart(2, "0")}</span>
                  <strong>{s.title}</strong>
                  <span>{s.text}</span>
                </button>
              ))}
            </div>
            <button className="os-btn os-btn--quiet" onClick={finish}>Or ask your own question</button>
          </section>
        )}
      </main>
    </div>
  );
}
