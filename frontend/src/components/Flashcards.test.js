import React, { act } from "react";
import { createRoot } from "react-dom/client";
import Flashcards, { ankiCsv } from "./Flashcards";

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

const source = (page) => ({ file: "Cours Final.pdf", drive_id: "cf1", page, format: "pdf" });
const CARDS = Array.from({ length: 6 }, (_, i) => ({ front: `Question ${i + 1} ?`, back: `Réponse ${i + 1}`, source: source(i + 1) }));
const render = (cards = CARDS) => act(() => root.render(
  <Flashcards cards={cards} renderSource={(c) => <button className="chip">p. {c.source.page}</button>} name="flashcards-oracle" />));
const cards = () => [...container.querySelectorAll(".fc-card")];
const button = (text) => [...container.querySelectorAll("button")].find(b => b.textContent.trim().startsWith(text));
const click = (el) => act(() => el.click());

test("four cards at a time, question on the front, then the next ones", () => {
  render();
  expect(cards()).toHaveLength(4);
  expect(cards()[0].querySelector(".fc-front").textContent).toContain("Question 1 ?");
  expect(container.textContent).toContain("Cards 1–4 of 6");
  click(container.querySelector("[title='Next cards']"));
  expect(cards()).toHaveLength(2);
  expect(cards()[0].textContent).toContain("Question 5 ?");
  expect(container.querySelector("[title='Next cards']").disabled).toBe(true);
});

test("a click turns the card over to its answer and its page; the source does not turn it back", () => {
  render();
  const card = cards()[1];
  expect(card.classList.contains("fc-card--flipped")).toBe(false);
  click(card);
  expect(card.classList.contains("fc-card--flipped")).toBe(true);
  expect(card.querySelector(".fc-back").textContent).toContain("Réponse 2");
  click(card.querySelector(".chip"));
  expect(card.classList.contains("fc-card--flipped")).toBe(true);
  act(() => card.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true })));
  expect(card.classList.contains("fc-card--flipped")).toBe(false);
});

test("cards to review can be gone through again", () => {
  render(CARDS.slice(0, 3));
  cards().forEach((card, i) => {
    click(card);
    click([...card.querySelectorAll(".fc-mark")][i === 1 ? 1 : 0]);
  });
  expect(container.textContent).toContain("2 known · 1 to review");
  click(button("Review the 1 again"));
  expect(cards()).toHaveLength(1);
  expect(cards()[0].textContent).toContain("Question 2 ?");
  expect(cards()[0].classList.contains("fc-card--flipped")).toBe(false);
  expect(container.textContent).toContain("Cards 1–1 of 1 to review");
  click(button("Start again"));
  expect(cards()).toHaveLength(3);
  expect(container.querySelector(".fc-tally").textContent).toBe("");
});

test("the deck exports for Anki with the page of each answer", () => {
  const csv = ankiCsv([{ front: 'Rôle de "tar" ?', back: "Archiver, sans compresser", source: source(4) }]);
  expect(csv.split("\n")).toEqual(["#separator:Comma", "#html:false", "#columns:Front,Back",
    '"Rôle de ""tar"" ?","Archiver, sans compresser (Cours Final, p. 4)"', ""]);
  URL.createObjectURL = jest.fn(() => "blob:x");
  URL.revokeObjectURL = jest.fn();
  const clicked = jest.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function () {
    expect(this.download).toBe("flashcards-oracle.csv");
  });
  render();
  click(button("Export for Anki"));
  expect(clicked).toHaveBeenCalled();
  clicked.mockRestore();
});

test("marks come back as they were kept, and each new one is sent", () => {
  const onMark = jest.fn();
  act(() => root.render(<Flashcards cards={CARDS} renderSource={() => null} marks={{ 1: "knew" }} onMark={onMark} />));
  expect(cards()[1].classList.contains("fc-card--knew")).toBe(true);
  expect(container.textContent).toContain("1 known · 0 to review");
  click(cards()[0]);
  click(cards()[0].querySelector(".fc-mark--review"));
  expect(onMark).toHaveBeenCalledWith(0, "review");
  click(cards()[1]);
  click(cards()[1].querySelector(".fc-mark--knew"));                // clicked again: the mark is removed
  expect(onMark).toHaveBeenLastCalledWith(1, null);
});
