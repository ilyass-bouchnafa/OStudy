import React, { useEffect, useRef, useState } from "react";
import { FileText, FolderSync, Loader2, Upload } from "lucide-react";
import { BrandLink } from "./Brand";
import { DriveDisconnected, Notice } from "./States";
import { suggestionsFrom } from "./ChatWindow";
import { ACCEPTED_EXTENSIONS, ACTIVE } from "../imports";
import { LANGUAGES, t, useI18n } from "../i18n";
import { api } from "../api";
import { ProfileQuestions } from "./LearnerProfile";

export const ONBOARDED_KEY = "ostudy-onboarded";
const STEPS = () => [t("Language"), t("You"), t("Your courses"), t("Reading"), t("Ready")];
const REFRESH_MS = 2000;

// Kept per account: the computer's owner keeps the key of before accounts, another account has its own
export const onboardedKey = (account) =>
  (!account || account.computer_owner ? ONBOARDED_KEY : `${ONBOARDED_KEY}:${account.email}`);

// Shown at the first launch, when the library is empty (once the list of files
// is known), and never again once finished or skipped
export function shouldOnboard({ filesLoaded, files, storage = window.localStorage, key = ONBOARDED_KEY }) {
  if (!filesLoaded || files.length > 0) return false;
  try {
    return !storage.getItem(key);
  } catch {
    return false;
  }
}

export function markOnboarded(storage = window.localStorage, key = ONBOARDED_KEY) {
  try {
    storage.setItem(key, "1");
  } catch {
    /* private browsing: shown again next time */
  }
}

const STATUS_LABEL = () => ({ indexed: t("Read"), empty: t("No text"), error: t("Error"), duplicate: t("Already there"),
                               waiting: t("Waiting"), queued: t("Waiting"), uploading: t("Sending"), indexing: t("Reading") });

// First launch: the language of the interface, where the courses are, reading
// them (real progress), then the first questions. Every step runs the app's own
// flows: language, sync, import, files.
export default function Onboarding({ files, imports, syncing, syncError, onSync, onImport, onRefresh, onAsk, onDone,
                                     drive = null, onConnectDrive, storageKey = ONBOARDED_KEY }) {
  const { t, lang, setLang } = useI18n();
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
  // The questionnaire: asked here, before any answer, so the age is known first (kept on the server)
  const [pending, setPending] = useState(null);
  useEffect(() => {
    if (step !== 1 || pending !== null) return;
    api.questionnaire().then(q => { setPending(q.pending); api.questionnaireShown().catch(() => {}); })
      .catch(() => setPending([]));
  }, [step, pending]);
  const indexed = files.filter(f => f.status === "indexed");
  const importing = imports.some(i => ACTIVE.has(i.status));
  const busy = syncing || importing;

  // While the documents are read, the list of files grows: look again every 2 s
  useEffect(() => {
    if (step !== 3 || !busy) return undefined;
    const timer = setInterval(onRefresh, REFRESH_MS);
    return () => clearInterval(timer);
  }, [step, busy, onRefresh]);

  const finish = () => {
    markOnboarded(window.localStorage, storageKey);
    onDone();
  };
  // Drive never authorized, or refused: Google's page first; the app syncs once it is connected
  const needsAuth = drive?.state === "not_authorized" && Boolean(onConnectDrive);
  const noDrive = drive?.state === "not_configured";
  const [waitingDrive, setWaitingDrive] = useState(false);
  useEffect(() => {
    if (waitingDrive && drive?.state === "connected") {
      setWaitingDrive(false);
      setStep(3);
    }
  }, [waitingDrive, drive?.state]);
  const startSync = () => {
    if (needsAuth) {
      setWaitingDrive(true);
      onConnectDrive();
      return;
    }
    onSync();
    setStep(3);
  };
  const pick = (e) => {
    const chosen = [...e.target.files];
    e.target.value = "";
    if (chosen.length) {
      onImport(chosen);
      setStep(3);
    }
  };

  // The rows of the reading step: the files read so far, then the imports still on their way
  const rows = [
    ...imports.filter(i => i.status !== "indexed").map(i => ({ key: i.key, name: i.name, status: i.status, ocr: i.ocr })),
    ...files.filter(f => f.status !== "excluded").map(f => ({ key: f.drive_id, name: f.name, status: f.status, ocr: f.ocr })),
  ].slice(0, 8);

  let questions = <p className="ob-lead">{t("Already answered: you can change your answers in Settings.")}</p>;
  if (pending === null) questions = <p className="ob-lead"><Loader2 className="ob-spin" aria-hidden="true" /></p>;
  else if (pending.length) questions = <ProfileQuestions pending={pending} onFinished={() => setStep(2)} />;

  return (
    <div className="ob" role="dialog" aria-modal="true" aria-labelledby="ob-title" ref={rootRef}>
      <header className="ob-head">
        <BrandLink className="ob-brand" onClick={() => {}} />
        <ol className="ob-steps" aria-label={t("Progress")}>
          {STEPS().map((label, i) => (
            <li key={label} className={i <= step ? "ob-step--on" : ""} aria-current={i === step ? "step" : undefined}
                title={label} />
          ))}
        </ol>
        <button className="os-btn os-btn--quiet" onClick={finish}>{t("Skip for now")}</button>
      </header>

      <main className="ob-main">
        {step === 0 && (
          <section className="ob-panel os-rise" key="language">
            <span className="ob-count">{t("Step {n} of {total}", { n: 1, total: 5 })}</span>
            <h1 id="ob-title" tabIndex={-1}>{t("Welcome. Which language do you study in?")}</h1>
            <p className="ob-lead">{t("Pick the language of the interface. Your courses can be in any language, and you can mix them.")}</p>
            <div className="ob-langs" role="radiogroup" aria-label={t("Language of the interface")}>
              {LANGUAGES.map(l => (
                <button key={l.code} className="ob-lang" role="radio" aria-checked={lang === l.code}
                        lang={l.code} dir={l.dir} onClick={() => setLang(l.code)}>
                  <span className="ob-lang-tag" aria-hidden="true">{l.code.toUpperCase()}</span>
                  {l.name}
                </button>
              ))}
            </div>
            <div className="ob-actions">
              <button className="os-btn os-btn--primary" onClick={() => setStep(1)}>{t("Continue")}</button>
            </div>
          </section>
        )}

        {step === 1 && (
          <section className="ob-panel os-rise" key="you">
            <span className="ob-count">{t("Step {n} of {total}", { n: 2, total: 5 })}</span>
            <h1 id="ob-title" tabIndex={-1}>{t("A few questions about you")}</h1>
            <p className="ob-lead">{t("So your tutor answers the way you need. Closed choices only, each can be skipped; change or erase them at any time in Settings.")}</p>
            {questions}
            <div className="ob-actions">
              <button className="os-btn os-btn--secondary" onClick={() => setStep(0)}>{t("Back")}</button>
              <button className="os-btn os-btn--primary" onClick={() => setStep(2)}>{t("Continue")}</button>
            </div>
          </section>
        )}

        {step === 2 && (
          <section className="ob-panel os-rise" key="source">
            <span className="ob-count">{t("Step {n} of {total}", { n: 3, total: 5 })}</span>
            <h1 id="ob-title" tabIndex={-1}>{t("Where are your courses?")}</h1>
            <p className="ob-lead">{t("OStudy answers from the documents you give it first and cites the page; what it adds beyond them is shown apart.")}</p>
            <div className="ob-picks">
              <button className="ob-pick" onClick={startSync} disabled={syncing || noDrive || drive?.state === "connecting"}>
                <span className="ob-pick-icon"><FolderSync /></span>
                <span className="ob-pick-text">
                  <strong>Google Drive</strong>
                  <span>{noDrive ? t("Not set up on this server yet")
                    : needsAuth ? t("Connect your Google account, then read the folder")
                    : t("Sync the Drive folder set up for OStudy")}</span>
                </span>
              </button>
              <button className="ob-pick" onClick={() => inputRef.current?.click()}>
                <span className="ob-pick-icon"><Upload /></span>
                <span className="ob-pick-text">
                  <strong>{t("Upload files")}</strong>
                  <span>{t("PDF, Word, PowerPoint, text or Markdown")}</span>
                </span>
              </button>
            </div>
            <input ref={inputRef} type="file" multiple accept={ACCEPTED_EXTENSIONS.join(",")} hidden onChange={pick}
                   data-testid="ob-file-input" />
            {drive?.state === "connecting" && <DriveDisconnected drive={drive} />}
            {waitingDrive && drive?.state === "not_authorized" && drive.message && (
              <Notice tone="danger" title={t("Google Drive is not connected")}>{drive.message}</Notice>
            )}
            {syncError && (
              <Notice tone="danger" title={t("Google Drive could not be synced")}>{syncError}</Notice>
            )}
            <div className="ob-actions">
              <button className="os-btn os-btn--secondary" onClick={() => setStep(1)}>{t("Back")}</button>
            </div>
          </section>
        )}

        {step === 3 && (
          <section className="ob-panel os-rise" key="reading">
            <span className="ob-count">{t("Step {n} of {total}", { n: 4, total: 5 })}</span>
            <h1 id="ob-title" tabIndex={-1}>{busy ? t("Reading your documents…") : indexed.length ? t("Your documents are read") : t("Nothing read yet")}</h1>
            <p className="ob-lead" role="status" aria-live="polite">
              {busy ? t("{n} files ready to search, more on the way.", { n: indexed.length })
                : t("{n} files ready to search.", { n: indexed.length })}
            </p>
            {rows.length > 0 && (
              <ul className="ob-files">
                {rows.map(r => (
                  <li key={r.key} className={`ob-file ob-file--${r.status}`}>
                    {ACTIVE.has(r.status)
                      ? <Loader2 className="ob-spin" aria-hidden="true" /> : <FileText aria-hidden="true" />}
                    <span className="ob-file-name">{r.name}</span>
                    <span className="ob-file-status">
                      {r.status === "indexing" && r.ocr ? `OCR · ${t("page {page} of {pages}", r.ocr)}` : STATUS_LABEL()[r.status] || r.status}
                    </span>
                  </li>
                ))}
              </ul>
            )}
            {busy && (
              <Notice title={t("Scanned pages take longer")}>
                {t("About 7 seconds a page, read on your computer. You can start as soon as one file is ready: the others join the search when they are read.")}
              </Notice>
            )}
            {!busy && syncError && (
              <Notice tone="danger" title={t("Google Drive could not be synced")}>{syncError}</Notice>
            )}
            <div className="ob-actions">
              <button className="os-btn os-btn--secondary" onClick={() => setStep(2)}>{t("Back")}</button>
              <button className="os-btn os-btn--primary" onClick={() => setStep(4)} disabled={!indexed.length}>
                {t("Continue")}
              </button>
            </div>
          </section>
        )}

        {step === 4 && (
          <section className="ob-panel ob-panel--ready os-rise" key="ready">
            <span className="ob-count">{t("Step {n} of {total}", { n: 5, total: 5 })}</span>
            <h1 id="ob-title" tabIndex={-1}>{t("Your tutor is ready.")}</h1>
            <p className="ob-lead">{t("Start with one of these, drawn from your courses.")}</p>
            <div className="os-cards ob-cards">
              {suggestionsFrom(indexed).map((s, i) => (
                <button key={s.text} className="os-card" onClick={() => { finish(); onAsk(s.text); }}>
                  <span className="os-card-num">{String(i + 1).padStart(2, "0")}</span>
                  <strong>{s.title}</strong>
                  <span>{s.text}</span>
                </button>
              ))}
            </div>
            <button className="os-btn os-btn--quiet" onClick={finish}>{t("Or ask your own question")}</button>
          </section>
        )}
      </main>
    </div>
  );
}
