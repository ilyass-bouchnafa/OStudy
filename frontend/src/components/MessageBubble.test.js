import React, { act } from "react";
import { createRoot } from "react-dom/client";
import MessageBubble from "./MessageBubble";
import { ViewerContext } from "../viewerContext";

jest.mock("react-markdown", () => ({ children }) => <div className="md-stub">{children}</div>);
jest.mock("remark-gfm", () => () => {});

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

const refusal = {
  id: "a1", role: "assistant", mode: "rag", refused: true, question: "les algorithmes de parcours ?",
  content: "Je ne trouve pas cette information dans les documents choisis pour cette conversation.",
  scope: { items: [{ type: "folder", id: "IA", name: "IA" }], file_count: 4, searched_all: false },
  suggestions: [{ title: "Stratégies d'exploration non informées", file: "IA_Exploration.pdf", drive_id: "d1",
                  page: 18, format: "pdf", excerpt: "Stratégies d'exploration..." }],
};

test("a close refusal shows the closest passages, which open in the viewer", () => {
  const openViewer = jest.fn();
  const onSearchAll = jest.fn();
  act(() => root.render(
    <ViewerContext.Provider value={openViewer}>
      <MessageBubble message={refusal} onSearchAll={onSearchAll} onAskDirect={() => {}} />
    </ViewerContext.Provider>));

  const item = container.querySelector(".near-item");
  expect(item.textContent).toContain("Stratégies d'exploration non informées");
  expect(item.textContent).toContain("IA_Exploration · p. 18");
  act(() => item.dispatchEvent(new MouseEvent("click", { bubbles: true })));
  expect(openViewer).toHaveBeenCalledWith(expect.objectContaining({ page: 18, excerpts: ["Stratégies d'exploration..."] }));

  const searchAll = [...container.querySelectorAll("button")].find(b => b.textContent.includes("Search all my documents"));
  act(() => searchAll.dispatchEvent(new MouseEvent("click", { bubbles: true })));
  expect(onSearchAll).toHaveBeenCalledWith(refusal);
  expect(container.querySelector(".msg-badge--scope").textContent).toContain("4 documents");
});

test("a refusal without close passages shows none", () => {
  act(() => root.render(<MessageBubble message={{ ...refusal, suggestions: [], scope: null }} />));
  expect(container.querySelector(".near")).toBeNull();
  expect(container.textContent).not.toContain("Search all my documents");
});

test("a source read by OCR says so, and opens in the viewer", () => {
  const openViewer = jest.fn();
  const source = { file: "Cours Final.pdf", drive_id: "cf1", page: 5, format: "pdf", excerpt: "SEQUENCE", ocr: true };
  const answer = { id: "a2", role: "assistant", mode: "rag", content: "Une séquence génère des numéros uniques.",
                   sources: [source, { ...source, page: 2, ocr: false }] };
  act(() => root.render(
    <ViewerContext.Provider value={openViewer}><MessageBubble message={answer} /></ViewerContext.Provider>));
  act(() => container.querySelector(".sources-toggle").dispatchEvent(new MouseEvent("click", { bubbles: true })));
  const chips = [...container.querySelectorAll(".source-chip")];
  expect(chips.map(c => Boolean(c.querySelector(".source-ocr")))).toEqual([true, false]);
  act(() => chips[0].dispatchEvent(new MouseEvent("click", { bubbles: true })));
  expect(openViewer).toHaveBeenCalledWith(expect.objectContaining({ ocr: true, page: 5 }));
});

describe("rating an answer", () => {
  const answer = { id: "a2", dbId: 42, role: "assistant", mode: "rag", content: "Une séquence génère des numéros.", sources: [] };
  const render = (message, onRate) => act(() => root.render(<MessageBubble message={message} onRate={onRate} />));
  const thumb = (title) => container.querySelector(`button[title="${title}"]`);

  it("sends a thumbs up, and a second click removes it", () => {
    const onRate = jest.fn();
    render(answer, onRate);
    act(() => thumb("Good answer").click());
    expect(onRate).toHaveBeenCalledWith(answer, "up", null);
    render({ ...answer, feedback: { rating: "up", comment: null } }, onRate);
    act(() => thumb("Remove your rating").click());
    expect(onRate).toHaveBeenLastCalledWith(expect.objectContaining({ id: "a2" }), null, null);
  });

  it("asks for an optional comment after a thumbs down", () => {
    const onRate = jest.fn();
    render(answer, onRate);
    act(() => thumb("Bad answer").click());
    expect(onRate).toHaveBeenCalledWith(answer, "down", "");
    const box = container.querySelector(".rate-text");
    expect(box).not.toBeNull();
    const setValue = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set;
    act(() => { setValue.call(box, "la réponse est page 5"); box.dispatchEvent(new Event("input", { bubbles: true })); });
    act(() => [...container.querySelectorAll("button")].find(b => b.textContent === "Send").click());
    expect(onRate).toHaveBeenLastCalledWith(answer, "down", "la réponse est page 5");
    expect(container.querySelector(".rate-text")).toBeNull();
  });

  it("is not offered on a message the server has not saved", () => {
    render({ ...answer, dbId: undefined }, jest.fn());
    expect(thumb("Good answer")).toBeNull();
  });
});
