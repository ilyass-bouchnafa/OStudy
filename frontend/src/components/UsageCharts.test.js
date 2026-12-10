import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { api } from "../api";
import UsageCharts, { labelledDays, lastDays, summarize, ticksFor } from "./UsageCharts";

jest.mock("../api", () => ({ api: { getUsage: jest.fn() } }));

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let container;
let root;
beforeEach(() => { container = document.createElement("div"); document.body.appendChild(container); root = createRoot(container); });
afterEach(() => { act(() => root.unmount()); container.remove(); jest.resetAllMocks(); });

const PROVIDERS = [{ name: "groq", label: "Groq" }, { name: "openrouter", label: "OpenRouter" }];
const [day1, day2] = lastDays(2);
const row = (day, provider, extra = {}) => ({ day, provider, model: "openai/gpt-oss-20b", requests: 4, input_tokens: 900,
  output_tokens: 100, fallbacks: 0, answers: 2, answer_ms: 3000, answers_timed: 2, ...extra });
const USAGE = {
  days: [row(day2, "groq"), row(day2, "openrouter", { requests: 1, answers: 1, answer_ms: 0, answers_timed: 0, fallbacks: 1 }),
         row(day1, "groq", { answer_ms: 5000 })],
  rate_limits: [
    { provider: "groq", model: "openai/gpt-oss-20b", observed_at: "2026-12-10T10:00:00+00:00",
      limit_requests: 1000, remaining_requests: 150, limit_tokens: null, remaining_tokens: null },
    { provider: "groq", model: "llama", observed_at: "2026-12-10T10:00:00+00:00",
      limit_requests: 1000, remaining_requests: 900, limit_tokens: null, remaining_tokens: null },
  ],
};
const flush = () => act(() => new Promise(resolve => setTimeout(resolve, 0)));
const show = async () => { await act(async () => root.render(<UsageCharts providers={PROVIDERS} />)); await flush(); };

test("the days of a period end today, oldest first", () => {
  const days = lastDays(3, new Date(2026, 0, 1));
  expect(days).toEqual(["2025-12-30", "2025-12-31", "2026-01-01"]);
});

test("rows are summed per day, per provider and in all; a day without calls counts zero", () => {
  const data = summarize(USAGE.days, lastDays(3));
  expect(data.days.map(d => d.answers)).toEqual([0, 2, 3]);
  expect(data.providers.map(p => [p.provider, p.requests])).toEqual([["groq", 8], ["openrouter", 1]]);
  expect(data.total).toEqual({ answers: 5, requests: 9, tokens: 3000, ms: 8000, timed: 4, fallbacks: 1 });
});

test("axis ticks are clean numbers from zero", () => {
  expect(ticksFor(7)).toEqual([0, 2, 4, 6, 8]);
  expect(ticksFor(950)).toEqual([0, 500, 1000]);
  expect(ticksFor(0)).toEqual([0, 1]);
});

test("about six dates under a chart, always the last", () => {
  expect(labelledDays(7)).toEqual([0, 2, 4, 6]);
  expect(labelledDays(30)).toEqual([0, 5, 10, 15, 20, 25, 29]);
  expect(labelledDays(90).at(-1)).toBe(89);
  expect(labelledDays(90).length).toBeLessThanOrEqual(7);
});

test("the figures, the charts and the quota of the period", async () => {
  api.getUsage.mockResolvedValue(USAGE);
  await show();
  expect(api.getUsage).toHaveBeenCalledWith(7);
  const tiles = [...container.querySelectorAll(".uc-tile")].map(t => [t.querySelector(".uc-tile-label").textContent,
                                                                     t.querySelector(".uc-tile-value").textContent]);
  expect(tiles).toEqual([["Answers", "5"], ["Tokens", "3K"], ["Average response time", "2.0 s"], ["Answered by a backup", "1"]]);

  const columns = container.querySelectorAll(".uc-col");
  expect(columns.length).toBe(7);
  expect(container.querySelectorAll(".uc-bar").length).toBe(2);              // no column for a day without answers
  await act(async () => columns[6].dispatchEvent(new FocusEvent("focusin", { bubbles: true })));
  expect(container.querySelector(".uc-tip-value").textContent).toBe("3 answers");

  expect(container.querySelector(".uc-endlabel").textContent).toBe("1.5 s");  // 3000 ms over 2 timed answers today
  const bars = [...container.querySelectorAll(".uc-bar-row")];
  expect(bars.map(b => [b.querySelector(".uc-bar-name").textContent, b.querySelector(".uc-bar-value").textContent]))
    .toEqual([["Groq", "8"], ["OpenRouter", "1"]]);

  const meters = [...container.querySelectorAll(".uc-meter")];
  expect(meters.map(m => m.className)).toEqual(["uc-meter uc-meter--danger", "uc-meter uc-meter--ok"]);
  expect(meters[0].textContent).toContain("150 of 1,000 left today");
  expect(meters[0].querySelector('[role="meter"]').getAttribute("aria-valuenow")).toBe("150");
  const table = container.querySelector("details.uc-table");
  expect(table.open).toBe(false);                                            // every value is also in the table
  expect([...table.querySelectorAll("tbody tr")[0].cells].map(c => c.textContent).slice(2)).toEqual(["2", "1.5 s", "4", "1,000"]);
});

test("choosing another period asks for it and keeps the charts while it loads", async () => {
  api.getUsage.mockResolvedValue(USAGE);
  await show();
  let resolve;
  api.getUsage.mockReturnValue(new Promise(r => { resolve = r; }));
  const thirty = [...container.querySelectorAll(".uc-period")].find(b => b.textContent === "Last 30 days");
  await act(async () => thirty.click());
  expect(api.getUsage).toHaveBeenLastCalledWith(30);
  expect(container.querySelector(".uc-body--refreshing")).not.toBe(null);
  await act(async () => resolve(USAGE));
  expect(container.querySelectorAll(".uc-col").length).toBe(30);
  expect(thirty.getAttribute("aria-checked")).toBe("true");
});

test("before durations were measured, and without any call, it says so", async () => {
  api.getUsage.mockResolvedValue({ days: [row(day2, "groq", { answer_ms: 0, answers_timed: 0 })], rate_limits: [] });
  await show();
  const time = [...container.querySelectorAll(".uc-tile")][2];
  expect(time.textContent).toContain("Measured from now on");
  expect(container.textContent).toContain("No provider announced its quota yet");

  api.getUsage.mockResolvedValue({ days: [], rate_limits: [] });
  await act(async () => root.unmount());
  root = createRoot(container);
  await show();
  expect(container.textContent).toContain("No calls recorded in this period.");
  expect(container.querySelector(".uc-col")).toBe(null);
});

test("another account sees what is left of its share of the server's keys", async () => {
  api.getUsage.mockResolvedValue({ ...USAGE, shared_keys: { used: 270, limit: 300 } });
  await show();
  const meter = [...container.querySelectorAll(".uc-meter")].find(m => m.textContent.includes("Keys of this server"));
  expect(meter.className).toContain("uc-meter--danger");
  expect(meter.textContent).toContain("30 of 300 left today");
  expect(meter.querySelector("[role=meter]").getAttribute("aria-valuenow")).toBe("30");

  api.getUsage.mockResolvedValue(USAGE);
  await act(async () => root.unmount());
  root = createRoot(container);
  await show();
  expect(container.textContent).not.toContain("Keys of this server");
});
