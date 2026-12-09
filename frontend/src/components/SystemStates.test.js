import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { DailyLimit, DriveDisconnected, OcrProgress, UsageGauge, timeUntil } from "./States";
import { describe as describeImport } from "../imports";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let container;
let root;
beforeEach(() => {
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(() => {
  act(() => root.unmount());
  container.remove();
});
const show = (ui) => act(() => root.render(ui));
const inMinutes = (m) => new Date(Date.now() + m * 60000).toISOString();

test("time left reads as hours and minutes", () => {
  const now = Date.parse("2026-12-09T10:00:00Z");
  expect(timeUntil("2026-12-09T17:12:00Z", now)).toBe("7 h 12 min");
  expect(timeUntil("2026-12-09T10:12:00Z", now)).toBe("12 min");
  expect(timeUntil("2026-12-09T12:00:00Z", now)).toBe("2 h");
  expect(timeUntil("2026-12-09T09:00:00Z", now)).toBe("less than a minute");
});

test("OCR progress says the page and fills its bar", () => {
  show(<OcrProgress ocr={{ file: "Scan.pdf", page: 23, pages: 37 }} />);
  expect(container.textContent).toBe("Reading with OCR · page 23 of 37");
  const bar = container.querySelector("[role=progressbar]");
  expect(bar.getAttribute("aria-valuenow")).toBe("23");
  expect(container.querySelector(".os-meter-fill").style.width).toBe("62%");
  expect(describeImport({ status: "indexing", ocr: { page: 2, pages: 9 } })).toBe("Reading with OCR · page 2 of 9");
  expect(describeImport({ status: "indexing" })).toBe("Indexing…");
});

test("the usage gauge only shows what the provider announced", () => {
  show(<UsageGauge llm={{ requests_limit: 1000, requests_left: 0, requests_reset_at: inMinutes(432) }} />);
  expect(container.textContent).toContain("1,000 / 1,000");
  expect(container.textContent).toMatch(/resets in 7 h 1[12] min/);
  show(<UsageGauge llm={{ requests_limit: null, requests_left: null }} />);
  expect(container.textContent).toBe("");
});

test("a used-up model with a backup is a warning; without one, an alert pointing to Settings", () => {
  const llm = { exhausted: true, provider: "Groq", back_at: inMinutes(30), backup: "OpenRouter (openai/gpt-oss-20b)" };
  show(<DailyLimit llm={llm} onOpenSettings={jest.fn()} />);
  expect(container.querySelector(".os-notice--warning").textContent).toContain("Main model limit reached for today");
  expect(container.textContent).toContain("OpenRouter (openai/gpt-oss-20b)");
  const open = jest.fn();
  show(<DailyLimit llm={{ ...llm, backup: null }} onOpenSettings={open} />);
  expect(container.querySelector("[role=alert]").textContent).toContain("no other provider has a key");
  act(() => [...container.querySelectorAll("button")].find(b => b.textContent === "Add a key in Settings").click());
  expect(open).toHaveBeenCalled();
  show(<DailyLimit llm={{ ...llm, exhausted: false }} />);
  expect(container.textContent).toBe("");
});

test("a disconnected Drive offers to reconnect; a connected one says nothing", () => {
  const connect = jest.fn();
  show(<DriveDisconnected drive={{ state: "not_authorized", message: "revoked" }} onConnect={connect} />);
  expect(container.textContent).toContain("Your documents are still searchable");
  act(() => container.querySelector("button").click());
  expect(connect).toHaveBeenCalled();
  show(<DriveDisconnected drive={{ state: "connecting" }} onConnect={connect} />);
  expect(container.textContent).toContain("python -m src.ingestion.auth");
  show(<DriveDisconnected drive={{ state: "connected" }} onConnect={connect} />);
  expect(container.textContent).toBe("");
});
