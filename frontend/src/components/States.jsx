import React from "react";
import { AlertTriangle, Info, OctagonAlert } from "lucide-react";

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
export function Notice({ tone = "info", icon, title, children, action, className = "" }) {
  const Icon = icon || TONE_ICONS[tone];
  return (
    <div className={`os-notice os-notice--${tone} ${className}`} role={tone === "danger" ? "alert" : "status"}>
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
