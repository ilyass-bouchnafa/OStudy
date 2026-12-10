import React, { useEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle, CircleAlert, Loader2 } from "lucide-react";
import { api } from "../api";
import { currentLanguage, formatDate, formatNumber, formatTime, useT } from "../i18n";

// Settings > Usage: the period first, then four figures, then the charts
// (answers per day, calls per provider, quota left, response time), then the
// detailed table. Plain SVG and HTML; colours from the --chart-* tokens.

export const PERIODS = [7, 30, 90];

// The days of the period, oldest first, as YYYY-MM-DD in this browser's time
export function lastDays(n, today = new Date()) {
  return Array.from({ length: n }, (_, i) => {
    const d = new Date(today.getFullYear(), today.getMonth(), today.getDate() - (n - 1 - i));
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  });
}

// The rows of GET /settings/usage summed per day, per provider, and in all
export function summarize(rows, days) {
  const perDay = Object.fromEntries(days.map(d => [d, { day: d, answers: 0, requests: 0, tokens: 0, ms: 0, timed: 0 }]));
  const perProvider = {};
  const total = { answers: 0, requests: 0, tokens: 0, ms: 0, timed: 0, fallbacks: 0 };
  for (const r of rows) {
    const tokens = r.input_tokens + r.output_tokens;
    const day = perDay[r.day];
    if (day) {
      day.answers += r.answers || 0;
      day.requests += r.requests;
      day.tokens += tokens;
      day.ms += r.answer_ms || 0;
      day.timed += r.answers_timed || 0;
    }
    const p = (perProvider[r.provider] ||= { provider: r.provider, requests: 0, tokens: 0 });
    p.requests += r.requests;
    p.tokens += tokens;
    total.answers += r.answers || 0;
    total.requests += r.requests;
    total.tokens += tokens;
    total.ms += r.answer_ms || 0;
    total.timed += r.answers_timed || 0;
    total.fallbacks += r.fallbacks;
  }
  return {
    days: days.map(d => perDay[d]),
    providers: Object.values(perProvider).sort((a, b) => b.requests - a.requests),
    total,
  };
}

const compact = (n) => new Intl.NumberFormat(currentLanguage(), { notation: "compact", maximumFractionDigits: 1 }).format(n);
const seconds = (ms) => new Intl.NumberFormat(currentLanguage(), { maximumFractionDigits: 1, minimumFractionDigits: 1 }).format(ms / 1000);
const dayLabel = (iso) => formatDate(`${iso}T12:00:00`);

// Clean ticks from 0 to at least `max`: 0, step, 2·step… with step 1, 2 or 5 × 10^k
export function ticksFor(max, count = 4) {
  if (!(max > 0)) return [0, 1];
  const raw = max / count;
  const power = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 5, 10].map(m => m * power).find(s => s >= raw);
  const top = Math.ceil(max / step) * step;
  return Array.from({ length: Math.round(top / step) + 1 }, (_, i) => +(i * step).toFixed(6));
}

// The chart's width follows its card
function useWidth(fallback = 560) {
  const ref = useRef(null);
  const [width, setWidth] = useState(fallback);
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === "undefined") return undefined;
    const observer = new ResizeObserver(([entry]) => setWidth(Math.max(240, Math.round(entry.contentRect.width))));
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  return [ref, width];
}

function Tooltip({ tip }) {
  if (!tip) return null;
  return (
    <div className="uc-tip" role="status" style={{ "--x": `${tip.x}px`, "--y": `${tip.y}px` }}>
      <strong className="uc-tip-value">{tip.value}</strong>
      <span className="uc-tip-label">{tip.label}</span>
    </div>
  );
}

const HEIGHT = 180;
const PAD = { top: 12, right: 12, bottom: 26, left: 40 };

function Axes({ ticks, y, width, format }) {
  return ticks.map(v => (
    <g key={v} className="uc-tick">
      <line x1={PAD.left} x2={width - PAD.right} y1={y(v)} y2={y(v)} className={v === 0 ? "uc-baseline" : "uc-grid"} />
      <text x={PAD.left - 8} y={y(v)} dy="0.32em" textAnchor="end">{format(v)}</text>
    </g>
  ));
}

// Which days get a date under the plot: about six, evenly spaced, always the last one
export function labelledDays(count, most = 6) {
  const every = Math.max(1, Math.ceil(count / most));
  const shown = [];
  for (let i = 0; i < count; i += every) shown.push(i);
  const last = count - 1;
  if (shown[shown.length - 1] !== last) {
    if (last - shown[shown.length - 1] < every / 2) shown.pop();
    shown.push(last);
  }
  return shown;
}

function DayLabels({ days, x }) {
  return labelledDays(days.length).map(i => (
    <text key={days[i].day} className="uc-xlabel" x={x(i)} y={HEIGHT - 6} textAnchor="middle">{dayLabel(days[i].day)}</text>
  ));
}

// Answers per day: one column per day, from one baseline
export function DayColumns({ days, valueOf, describe, label }) {
  const [ref, width] = useWidth();
  const [tip, setTip] = useState(null);
  const ticks = ticksFor(Math.max(...days.map(valueOf), 0));
  const top = ticks[ticks.length - 1];
  const plotW = width - PAD.left - PAD.right;
  const band = plotW / days.length;
  const barW = Math.min(24, Math.max(2, band - 2));
  const x = (i) => PAD.left + band * i + band / 2;
  const y = (v) => PAD.top + (HEIGHT - PAD.top - PAD.bottom) * (1 - v / top);
  const show = (d, i) => setTip({ x: x(i), y: y(valueOf(d)), value: describe(d), label: dayLabel(d.day) });

  return (
    <div className="uc-plot" ref={ref} onMouseLeave={() => setTip(null)}>
      <svg width={width} height={HEIGHT} role="img" aria-label={label}>
        <Axes ticks={ticks} y={y} width={width} format={compact} />
        {days.map((d, i) => {
          const v = valueOf(d);
          const h = y(0) - y(v);
          const r = Math.min(4, h, barW / 2);
          const x0 = x(i) - barW / 2;
          return (
            <g key={d.day} className="uc-col" tabIndex={0} aria-label={`${dayLabel(d.day)}: ${describe(d)}`}
               onMouseEnter={() => show(d, i)} onFocus={() => show(d, i)} onBlur={() => setTip(null)}>
              <rect className="uc-hit" x={PAD.left + band * i} y={PAD.top} width={band} height={y(0) - PAD.top} />
              {v > 0 && (
                <path className="uc-bar" d={`M${x0},${y(0)} V${y(v) + r} Q${x0},${y(v)} ${x0 + r},${y(v)} H${x0 + barW - r}
                  Q${x0 + barW},${y(v)} ${x0 + barW},${y(v) + r} V${y(0)} Z`} />
              )}
            </g>
          );
        })}
        <DayLabels days={days} x={x} />
      </svg>
      <Tooltip tip={tip} />
    </div>
  );
}

// Average response time per day: a line, broken on days without a measured answer
export function DayLine({ days, label }) {
  const t = useT();
  const [ref, width] = useWidth();
  const [tip, setTip] = useState(null);
  const values = days.map(d => (d.timed ? d.ms / d.timed : null));
  const ticks = ticksFor(Math.max(...values.filter(v => v !== null), 0) / 1000).map(s => s * 1000);
  const top = ticks[ticks.length - 1] || 1000;
  const plotW = width - PAD.left - PAD.right;
  const step = days.length > 1 ? plotW / (days.length - 1) : 0;
  const x = (i) => PAD.left + (days.length > 1 ? step * i : plotW / 2);
  const y = (v) => PAD.top + (HEIGHT - PAD.top - PAD.bottom) * (1 - v / top);
  const segments = [];
  values.forEach((v, i) => {
    if (v === null) return;
    const point = `${x(i)},${y(v)}`;
    if (i > 0 && values[i - 1] !== null) segments[segments.length - 1].push(point); else segments.push([point]);
  });
  const lastIndex = values.map((v, i) => (v === null ? -1 : i)).filter(i => i >= 0).pop();
  const nearest = (px) => {
    let best = null;
    values.forEach((v, i) => { if (v !== null && (best === null || Math.abs(x(i) - px) < Math.abs(x(best) - px))) best = i; });
    return best;
  };
  const show = (i) => i !== null && i !== undefined && setTip({
    x: x(i), y: y(values[i]), value: t("{s} s", { s: seconds(values[i]) }), label: dayLabel(days[i].day), i });
  const move = (e) => {
    const box = e.currentTarget.getBoundingClientRect();
    show(nearest(e.clientX - box.left));
  };

  return (
    <div className="uc-plot" ref={ref} onMouseLeave={() => setTip(null)}>
      <svg width={width} height={HEIGHT} role="img" aria-label={label} onMouseMove={move} tabIndex={0}
           onFocus={() => show(lastIndex)} onBlur={() => setTip(null)}
           onKeyDown={(e) => {
             if (!tip || (e.key !== "ArrowLeft" && e.key !== "ArrowRight")) return;
             const dir = e.key === "ArrowLeft" ? -1 : 1;
             for (let i = tip.i + dir; i >= 0 && i < values.length; i += dir) if (values[i] !== null) { show(i); break; }
           }}>
        <Axes ticks={ticks} y={y} width={width} format={(ms) => t("{s} s", { s: compact(ms / 1000) })} />
        {tip && <line className="uc-crosshair" x1={tip.x} x2={tip.x} y1={PAD.top} y2={y(0)} />}
        {segments.map((points, k) => (points.length > 1
          ? <polyline key={k} className="uc-line" points={points.join(" ")} />
          : null))}
        {values.map((v, i) => (v !== null && (i === lastIndex || tip?.i === i || (values[i - 1] == null && values[i + 1] == null)) ? (
          <circle key={i} className="uc-dot" cx={x(i)} cy={y(v)} r={4} />
        ) : null))}
        {lastIndex !== undefined && (
          <text className="uc-endlabel" x={Math.min(x(lastIndex), width - PAD.right)} y={y(values[lastIndex]) - 10} textAnchor="end">
            {t("{s} s", { s: seconds(values[lastIndex]) })}
          </text>
        )}
        <DayLabels days={days} x={x} />
      </svg>
      <Tooltip tip={tip} />
    </div>
  );
}

// Calls per provider: ranked bars, one hue, the value at the tip
export function ProviderBars({ providers, labels }) {
  const t = useT();
  const max = Math.max(...providers.map(p => p.requests), 1);
  return (
    <ul className="uc-bars">
      {providers.map(p => (
        <li key={p.provider} className="uc-bar-row" tabIndex={0}
            title={t("{n} tokens", { n: formatNumber(p.tokens) })}
            aria-label={`${labels[p.provider] || p.provider}: ${t("{n} calls", { n: p.requests })}, ${t("{n} tokens", { n: formatNumber(p.tokens) })}`}>
          <span className="uc-bar-name">{labels[p.provider] || p.provider}</span>
          <span className="uc-bar-track">
            <span className="uc-bar-fill" style={{ "--w": `${(p.requests / max) * 100}%` }} />
            <span className="uc-bar-value">{formatNumber(p.requests)}</span>
          </span>
        </li>
      ))}
    </ul>
  );
}

// Quota left, as announced by the providers that send it: a meter per model
export function QuotaMeters({ limits, labels }) {
  const t = useT();
  const rows = limits.filter(r => r.limit_requests);
  if (!rows.length) return <p className="st-note">{t("No provider announced its quota yet: Groq does, with each answer.")}</p>;
  return (
    <ul className="uc-meters">
      {rows.map(r => {
        const left = Math.max(0, Math.min(r.remaining_requests ?? r.limit_requests, r.limit_requests));
        const share = left / r.limit_requests;
        const level = share < 0.2 ? "danger" : share < 0.5 ? "warning" : "ok";
        return (
          <li key={`${r.provider}:${r.model}`} className={`uc-meter uc-meter--${level}`}>
            <span className="uc-meter-name">{labels[r.provider] || r.provider} · {r.model}</span>
            <span className="uc-meter-track" role="meter" aria-valuemin={0} aria-valuemax={r.limit_requests} aria-valuenow={left}
                  aria-label={t("Requests left today")}>
              <span className="uc-meter-fill" style={{ "--w": `${share * 100}%` }} />
            </span>
            <span className="uc-meter-figure">
              {level !== "ok" && <AlertTriangle size={12} aria-hidden="true" />}
              {t("{left} of {limit} left today", { left: formatNumber(left), limit: formatNumber(r.limit_requests) })}
            </span>
            <span className="st-note uc-meter-note">{t("As announced by the provider at {time}.", { time: formatTime(r.observed_at) })}</span>
          </li>
        );
      })}
    </ul>
  );
}

// The server's keys (.env), shared by the accounts: this account's calls of today
export function SharedKeysMeter({ shared }) {
  const t = useT();
  const left = Math.max(0, shared.limit - shared.used);
  const share = left / shared.limit;
  const level = share < 0.2 ? "danger" : share < 0.5 ? "warning" : "ok";
  return (
    <ul className="uc-meters">
      <li className={`uc-meter uc-meter--${level}`}>
        <span className="uc-meter-name">{t("Keys of this server")}</span>
        <span className="uc-meter-track" role="meter" aria-valuemin={0} aria-valuemax={shared.limit} aria-valuenow={left}
              aria-label={t("Requests left today")}>
          <span className="uc-meter-fill" style={{ "--w": `${share * 100}%` }} />
        </span>
        <span className="uc-meter-figure">
          {level !== "ok" && <AlertTriangle size={12} aria-hidden="true" />}
          {t("{left} of {limit} left today", { left: formatNumber(left), limit: formatNumber(shared.limit) })}
        </span>
        <span className="st-note uc-meter-note">{t("Your share of the keys this server provides. Your own keys in Models have no limit here.")}</span>
      </li>
    </ul>
  );
}

function Tile({ label, value, note }) {
  return (
    <div className="uc-tile">
      <span className="uc-tile-label">{label}</span>
      <span className="uc-tile-value">{value}</span>
      {note && <span className="uc-tile-note">{note}</span>}
    </div>
  );
}

export default function UsageCharts({ providers }) {
  const t = useT();
  const [period, setPeriod] = useState(7);
  const [usage, setUsage] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const labels = useMemo(() => Object.fromEntries(providers.map(p => [p.name, p.label])), [providers]);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    api.getUsage(period)
      .then(u => { if (alive) { setUsage(u); setError(null); } })
      .catch(err => alive && setError(err.message))
      .finally(() => alive && setLoading(false));
    return () => { alive = false; };
  }, [period]);

  const data = useMemo(() => (usage ? summarize(usage.days, lastDays(period)) : null), [usage, period]);

  return (
    <div className="uc">
      <div className="uc-filters" role="radiogroup" aria-label={t("Period")}>
        {PERIODS.map(n => (
          <button key={n} role="radio" aria-checked={period === n} className={`uc-period${period === n ? " uc-period--on" : ""}`}
                  onClick={() => setPeriod(n)}>{t("Last {n} days", { n })}</button>
        ))}
        {loading && usage && <Loader2 size={14} className="st-spin" aria-label={t("Loading…")} />}
      </div>

      {error && <p className="st-result st-result--error"><CircleAlert size={12} /> {error}</p>}
      {!usage && !error && <p className="st-note"><Loader2 size={13} className="st-spin" /> {t("Loading…")}</p>}

      {data && (
        <div className={`uc-body${loading ? " uc-body--refreshing" : ""}`}>
          <div className="uc-tiles">
            <Tile label={t("Answers")} value={formatNumber(data.total.answers)} />
            <Tile label={t("Tokens")} value={compact(data.total.tokens)} note={t("{n} calls in all", { n: formatNumber(data.total.requests) })} />
            <Tile label={t("Average response time")}
                  value={data.total.timed ? t("{s} s", { s: seconds(data.total.ms / data.total.timed) }) : "–"}
                  note={data.total.timed ? null : t("Measured from now on")} />
            <Tile label={t("Answered by a backup")} value={formatNumber(data.total.fallbacks)}
                  note={t("when a provider's quota ran out")} />
          </div>

          {data.total.requests === 0 ? (
            <p className="st-note">{t("No calls recorded in this period.")}</p>
          ) : (
            <>
              <figure className="st-card uc-card">
                <figcaption className="uc-title">{t("Answers per day")}</figcaption>
                <DayColumns days={data.days} valueOf={d => d.answers} label={t("Answers per day")}
                            describe={d => t("{n} answers", { n: d.answers })} />
              </figure>
              <figure className="st-card uc-card">
                <figcaption className="uc-title">{t("Average response time per day")}</figcaption>
                <p className="st-note">{t("From the question sent to the last word of the answer.")}</p>
                <DayLine days={data.days} label={t("Average response time per day")} />
              </figure>
              <figure className="st-card uc-card">
                <figcaption className="uc-title">{t("Calls per provider")}</figcaption>
                <p className="st-note">{t("Every call: answers, preparing the search, checking the passages.")}</p>
                <ProviderBars providers={data.providers} labels={labels} />
              </figure>
            </>
          )}

          <figure className="st-card uc-card">
            <figcaption className="uc-title">{t("Quota left")}</figcaption>
            {usage.shared_keys && <SharedKeysMeter shared={usage.shared_keys} />}
            <QuotaMeters limits={usage.rate_limits} labels={labels} />
          </figure>

          {usage.days.length > 0 && (
            <details className="uc-table">
              <summary>{t("Show the table")}</summary>
              <table className="st-table st-table--usage">
                <thead>
                  <tr>
                    <th>{t("Day")}</th><th>{t("Model")}</th><th>{t("Answers")}</th><th>{t("Average response time")}</th>
                    <th>{t("Requests")}</th><th>{t("Tokens")}</th>
                  </tr>
                </thead>
                <tbody>
                  {usage.days.map(d => (
                    <tr key={`${d.day}:${d.provider}:${d.model}`}
                        title={d.fallbacks ? t("{n} answers served here because another provider's quota was used up", { n: d.fallbacks }) : undefined}>
                      <td>{dayLabel(d.day)}</td>
                      <td>{labels[d.provider] || d.provider} · {d.model}{d.fallbacks ? " ↺" : ""}</td>
                      <td>{formatNumber(d.answers || 0)}</td>
                      <td>{d.answers_timed ? t("{s} s", { s: seconds(d.answer_ms / d.answers_timed) }) : "–"}</td>
                      <td>{formatNumber(d.requests)}</td>
                      <td>{formatNumber(d.input_tokens + d.output_tokens)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </details>
          )}
        </div>
      )}
    </div>
  );
}
