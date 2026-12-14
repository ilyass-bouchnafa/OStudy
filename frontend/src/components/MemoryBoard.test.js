import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { api } from "../api";
import { MemorySection } from "./LearnerProfile";

jest.mock("../api", () => ({ api: {} }));
globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const AT = 1765000000;
const note = (id, category, text, more) => ({ id, category, text, edited: false, confirmed: false, created_at: AT, updated_at: AT,
                                              evidence: [{ ref: "T1", thread_id: "a", message_id: 1 }], ...more });
const own = (id, category, text) => note(id, category, text, { edited: true, confirmed: true, evidence: [] });
const memory = (notes, reader = { provider: "Groq", receives: true }) => ({
  counts: { traces: 1, facts: notes.length, profile: 1 }, traces: [], facts: [], notes, profile: [], recent: [],
  knowledge: { familiar: [], practicing: [], unsure: [], met: [] }, reader });

let container, root;
const part = (id) => container.querySelector(`[data-testid="board-${id}"]`);
const button = (where, label) => [...where.querySelectorAll("button")].find(b => b.textContent.trim() === label);
const write = (box, text) => act(() => {
  Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(box, text);
  box.dispatchEvent(new Event("input", { bubbles: true }));
});
const show = async (view) => {
  api.learnerProfile = jest.fn(() => Promise.resolve({ items: [], deducing: { allowed: true, locked: false, choice: true } }));
  api.learnerMemory = jest.fn(() => Promise.resolve(view));
  await act(async () => root.render(<MemorySection onOpenThread={jest.fn()} />));
};
beforeEach(() => { container = document.createElement("div"); document.body.appendChild(container); root = createRoot(container); });
afterEach(() => { act(() => root.unmount()); container.remove(); });

test("what was deduced is read as soon as the page opens, sorted, before the questionnaire", async () => {
  await show(memory([note(1, "explanation", "Tu préfères des exemples."), note(2, "difficulty", "Tu confonds la clé et le décalage."),
                     own(3, "about", "Mon examen est le 20 janvier.")]));
  expect(part("explanation").textContent).toContain("Deduced, to confirm");
  expect(part("difficulty").textContent).toContain("Tu confonds la clé");
  expect(part("about").textContent).toContain("Your words");
  expect(part("about").textContent).not.toContain("0 traces");
  expect(container.textContent).toContain("2 deductions to check.");
  const board = container.querySelector("[data-testid=memory-board]");
  expect(board.compareDocumentPosition(container.querySelector("#memory-profile")) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(container.querySelector("[data-testid=memory-source]").open).toBe(false);
  expect(api.learnerMemory).toHaveBeenCalledTimes(2);      // the page, then once its answers are read; never one per part
});

test("the student adds a sentence; refused, what they wrote stays", async () => {
  await show(memory([]));
  expect(part("about").textContent).toContain("For example");
  await act(async () => button(part("about"), "Add").click());
  const box = () => part("about").querySelector("textarea");
  expect(button(part("about"), "Save").disabled).toBe(true);
  write(box(), "Mon examen est le 20 janvier.");
  api.addNote = jest.fn(() => Promise.reject(new Error("This is already noted.")));
  await act(async () => button(part("about"), "Save").click());
  expect(container.textContent).toContain("This is already noted.");
  expect(box().value).toBe("Mon examen est le 20 janvier.");
  api.addNote = jest.fn(() => Promise.resolve(memory([own(3, "about", "Mon examen est le 20 janvier.")])));
  await act(async () => button(part("about"), "Save").click());
  expect(api.addNote).toHaveBeenCalledWith("about", "Mon examen est le 20 janvier.");
  expect(box()).toBeNull();
  expect(part("about").querySelectorAll(".lp-note")).toHaveLength(1);
});

test("it says when the model that answers does not receive these sentences", async () => {
  await show(memory([], { provider: "OpenRouter", receives: false }));
  expect(container.textContent).toContain("OpenRouter answers first and does not receive these sentences");
  await act(async () => root.unmount());
  root = createRoot(container);
  await show(memory([]));
  expect(container.textContent).not.toContain("answers first");
});
