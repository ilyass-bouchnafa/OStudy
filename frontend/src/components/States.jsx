import React from "react";
import { AlertTriangle, Info, OctagonAlert, Unlink } from "lucide-react";
import { formatNumber, rich, t } from "../i18n";

// An empty place says what is missing and gives the next step: a teal icon,
// a short title, one sentence, then the actions. "dashed" frames it as a
// place that will fill up (the conversations list).
export function EmptyState({ icon: Icon, title, children, actions, variant = "plain", compact = false, className = "" }) {
  return (
    <div className={`os-empty os-empty--${variant}${compact ? " os-empty--compact" : ""} ${className}`}>
      {Icon && <span className="os-empty-icon" aria-hidden="true"><Icon /></span>}
      <strong className="os-empty-title">{title}</strong>
      {children && <span className="os-empty-text">{children}</span>}
      {actions && <div className="os-empty-actions">{actions}</div>}
    </div>
  );
}

const TONE_ICONS = { info: Info, warning: AlertTriangle, danger: OctagonAlert };

// A message from the app itself. "info" in teal (the tutor's voice); "warning"
// and "danger" only for problems of the system, always with an icon and a
// sentence. A danger interrupts screen readers, the others wait their turn.
// compact: for a narrow place (the sidebar): the text and the action take the whole width under the title
export function Notice({ tone = "info", icon, title, children, action, compact = false, className = "" }) {
  const Icon = icon || TONE_ICONS[tone];
  return (
    <div className={`os-notice os-notice--${tone}${compact ? " os-notice--compact" : ""} ${className}`}
         role={tone === "danger" ? "alert" : "status"}>
      <span className="os-notice-icon" aria-hidden="true"><Icon /></span>
      <div className="os-notice-body">
        {title && <strong className="os-notice-title">{title}</strong>}
        {children && <span className="os-notice-text">{children}</span>}
        {action && <div className="os-notice-action">{action}</div>}
      </div>
    </div>
  );
}

// The shape of the answer on its way: three lines and two sources
export function AnswerSkeleton() {
  return (
    <div className="os-skeleton" aria-hidden="true">
      <span className="os-sk os-sk--line" style={{ width: "92%" }} />
      <span className="os-sk os-sk--line" style={{ width: "84%" }} />
      <span className="os-sk os-sk--line" style={{ width: "58%" }} />
      <div className="os-skeleton-chips">
        <span className="os-sk os-sk--chip" />
        <span className="os-sk os-sk--chip" />
      </div>
    </div>
  );
}

// "7 h 12 min", "12 min", "less than a minute" until this moment (ISO time)
export function timeUntil(iso, now = Date.now()) {
  const minutes = Math.ceil((new Date(iso).getTime() - now) / 60000);
  if (!(minutes > 0)) return t("less than a minute");
  const h = Math.floor(minutes / 60);
  const m = minutes % 60;
  return h ? (m ? t("{h} h {m} min", { h, m }) : t("{h} h", { h })) : t("{m} min", { m });
}

// Scanned pages being read: the slowest step of indexing, shown page by page
export function OcrProgress({ ocr, className = "" }) {
  if (!ocr || !ocr.pages) return null;
  return (
    <div className={`os-ocr ${className}`}>
      <span className="os-ocr-text">{t("Reading with OCR · page {page} of {pages}", ocr)}</span>
      <span className="os-meter" role="progressbar" aria-label={t("Scanned pages read")} aria-valuemin={0}
            aria-valuemax={ocr.pages} aria-valuenow={ocr.page}>
        <span className="os-meter-fill" style={{ width: `${Math.round((100 * ocr.page) / ocr.pages)}%` }} />
      </span>
    </div>
  );
}

// Requests of the day, when the provider announces them (Groq)
export function UsageGauge({ llm, children }) {
  if (!llm?.requests_limit || llm.requests_left == null) return children ? <span className="os-gauge">{children}</span> : null;
  const used = llm.requests_limit - llm.requests_left;
  // A used-up model says when it is back (in the sentence): the reset of the requests would repeat it
  const resetAt = llm.exhausted ? null : llm.requests_reset_at;
  return (
    <span className="os-gauge">
      <span className="os-gauge-label">{t("Requests today")}</span>
      <span className="os-meter os-meter--warning" role="meter" aria-label={t("Requests used today")} aria-valuemin={0}
            aria-valuemax={llm.requests_limit} aria-valuenow={used}>
        <span className="os-meter-fill" style={{ width: `${Math.min(100, Math.round((100 * used) / llm.requests_limit))}%` }} />
      </span>
      <span className="os-gauge-count">{formatNumber(used)} / {formatNumber(llm.requests_limit)}</span>
      {resetAt && <span className="os-gauge-foot">· {t("resets in {time}", { time: timeUntil(resetAt) })}</span>}
      {children}
    </span>
  );
}

// The answer model used up its daily quota: who answers meanwhile, and when it is back
export function DailyLimit({ llm, onOpenSettings }) {
  if (!llm?.exhausted) return null;
  const back = llm.back_at ? ` ${t("{provider} is back in {time}.", { provider: llm.provider, time: timeUntil(llm.back_at) })}` : "";
  const settings = onOpenSettings && (
    <button className="os-notice-link" onClick={onOpenSettings}>{llm.backup ? t("See usage in Settings") : t("Add a key in Settings")}</button>
  );
  return llm.backup ? (
    <Notice tone="warning" title={t("Main model limit reached for today")} className="os-daily">
      {t("Answers now come from {backup}; quality may vary slightly.", { backup: llm.backup })}{back}
      <UsageGauge llm={llm}>{settings}</UsageGauge>
    </Notice>
  ) : (
    <Notice tone="danger" title={t("Daily limit reached")} className="os-daily">
      {t("{provider} has used up today's quota and no other provider has a key.", { provider: llm.provider })}{back}
      <UsageGauge llm={llm}>{settings}</UsageGauge>
    </Notice>
  );
}

// Google refused the Drive token, or it was never given: the documents stay searchable
export function DriveDisconnected({ drive, onConnect, compact = false }) {
  if (!drive || !["not_authorized", "connecting"].includes(drive.state)) return null;
  if (drive.state === "connecting") {
    return (
      <Notice title={t("Finish on Google's page")} className="os-drive" compact={compact}>
        {rich(t("A Google page opened in your browser: allow access, then come back here. If no page opened, run {command} in the project folder."),
              { command: <code>python -m src.ingestion.auth</code> })}
      </Notice>
    );
  }
  return (
    <Notice tone="danger" icon={Unlink} title={t("Google Drive is disconnected")} className="os-drive" compact={compact}
            action={<button className="os-btn os-btn--primary os-btn--sm" onClick={onConnect}>{t("Reconnect Google Drive")}</button>}>
      <span title={drive.message || undefined}>
        {t("Your documents are still searchable, but new files won't be added until you reconnect.")}
      </span>
    </Notice>
  );
}
