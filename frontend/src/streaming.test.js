import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { TextDecoder, TextEncoder } from "util";
import { api } from "./api";
import ChatWindow, { STAGE_LABELS } from "./components/ChatWindow";
import InputBar from "./components/InputBar";
import MessageBubble from "./components/MessageBubble";

jest.mock("react-markdown", () => ({ children }) => <div className="md-stub">{children}</div>);
jest.mock("remark-gfm", () => () => {});

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
globalThis.TextDecoder = globalThis.TextDecoder || TextDecoder;
if (!Element.prototype.scrollIntoView) Element.prototype.scrollIntoView = () => {};

// A server answer cut into pieces at arbitrary places, as the network does
const streamOf = (text, cuts) => {
  const bytes = new TextEncoder().encode(text);
  const pieces = [];
  let start = 0;
  for (const cut of [...cuts, bytes.length]) { pieces.push(bytes.slice(start, cut)); start = cut; }
  return {
    ok: true,
    body: { getReader: () => ({ read: async () => (pieces.length ? { value: pieces.shift(), done: false } : { value: undefined, done: true }) }) },
  };
};
const ndjson = (...events) => events.map(e => JSON.stringify(e)).join("\n") + "\n";

afterEach(() => { delete global.fetch; });

test("the stream gives each stage and text in order and returns the final answer", async () => {
  const body = ndjson({ type: "stage", stage: "searching" }, { type: "text", text: "Un filtre", sources: [] },
                      { type: "done", answer: "Un filtre [C1].", message_ids: [1, 2] });
  global.fetch = jest.fn().mockResolvedValue(streamOf(body, [7, 40, 41]));
  const events = [];
  const result = await api.chatStream({ message: "Q" }, (e) => events.push(e));
  expect(events.map(e => e.stage || e.text)).toEqual(["searching", "Un filtre"]);
  expect(result.answer).toBe("Un filtre [C1].");
  expect(global.fetch.mock.calls[0][0]).toMatch(/\/chat\/stream$/);
});

test("an error line becomes an error, and a stream cut before the end too", async () => {
  global.fetch = jest.fn().mockResolvedValue(streamOf(ndjson({ type: "error", status: 429, message: "Quota used up." }), []));
  await expect(api.chatStream({}, () => {})).rejects.toThrow("Quota used up.");
  global.fetch = jest.fn().mockResolvedValue(streamOf(ndjson({ type: "text", text: "Un" }), []));
  await expect(api.chatStream({}, () => {})).rejects.toThrow(/cut off/);
});

describe("on screen", () => {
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

  const question = { id: "q", role: "user", content: "Q ?" };

  test("before the first words, the stage is said; after them, the answer shows itself", () => {
    act(() => root.render(<ChatWindow messages={[question]} loading="rag" stage="ranking" files={[]} />));
    expect(container.textContent).toContain(STAGE_LABELS.ranking);
    expect(container.querySelector(".os-skeleton")).not.toBeNull();
    const writing = { id: "a", role: "assistant", content: "Un filtre", streaming: true, mode: "rag" };
    act(() => root.render(<ChatWindow messages={[question, writing]} loading="rag" stage="writing" files={[]} />));
    expect(container.textContent).not.toContain(STAGE_LABELS.writing);
    expect(container.querySelector(".os-skeleton")).toBeNull();
    expect(container.querySelector(".msg-bubble--streaming").getAttribute("aria-busy")).toBe("true");
    expect(container.querySelector(".msg-row--ai .msg-meta").hidden).toBe(true);
  });

  test("a stopped answer says it was not saved", () => {
    const stopped = { id: "a", role: "assistant", content: "Un filtre", stopped: true, mode: "rag" };
    act(() => root.render(<MessageBubble message={stopped} />));
    expect(container.textContent).toContain("Stopped · not saved");
    expect(container.querySelector(".msg-meta").hidden).toBe(false);
  });

  test("while an answer is written, the send button stops it", () => {
    const onStop = jest.fn();
    act(() => root.render(<InputBar mode="rag" fileCount={3} onSend={jest.fn()} disabled onStop={onStop} />));
    const stop = container.querySelector('[aria-label="Stop the answer"]');
    expect(stop.disabled).toBe(false);
    act(() => stop.dispatchEvent(new MouseEvent("click", { bubbles: true })));
    expect(onStop).toHaveBeenCalled();
  });
});
