import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { api } from "../api";
import MemoryLayers from "./MemoryLayers";

jest.mock("../api", () => ({ api: { learnerMemory: jest.fn() } }));
globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const AT = 1765000000;
const note = { id: 7, category: "difficulty", text: "Tu confonds la clé et le décalage.", edited: false, confirmed: false,
               created_at: AT, updated_at: AT, evidence: [{ ref: "T1", thread_id: "a", message_id: 1 }, { ref: "T2", thread_id: "b", message_id: 3 }] };
const form = { ...note, id: 8, category: "format", text: "Tu préfères les tableaux." };
const trace = (ref, thread, more) => ({ ref, kind: "question", correct: null, notion: "César", drive_id: "c", document: "Crypto.pdf",
                                        detail: {}, thread_id: thread, message_id: 1, created_at: AT, ...more });
const notion = (name) => ({ notion: name, drive_id: "c", document: "Crypto.pdf", traces: 2, answers: 2, correct: 2 });
const MEMORY = {
  counts: { traces: 3, facts: 3, profile: 4 }, notes: [note, form],
  traces: [trace("T1", "a"), trace("T2", "b"), trace("E1", "c", { kind: "quiz", correct: true })],
  facts: [{ ...notion("César"), state: "mastered", mastery: 0.9, updated_at: AT }],
  profile: [{ question: "length", value: "short" }],
  recent: [{ period: "week", traces: 3, days: 1, kinds: { question: 2, quiz: 1 }, notions: [notion("César")] }],
  knowledge: { familiar: [notion("César")], practicing: [], unsure: [], met: Array.from({ length: 14 }, (_, i) => notion(`N${i}`)) },
};
const EMPTY = { counts: { traces: 0, facts: 0, profile: 0 }, notes: [], traces: [], facts: [], profile: [], recent: [],
                knowledge: { familiar: [], practicing: [], unsure: [], met: [] } };

let container, root, onOpenThread;
const find = (id) => container.querySelector(`[data-testid="${id}"]`);
const press = (el) => act(() => { el.dispatchEvent(new MouseEvent("click", { bubbles: true })); });
const show = async (memory) => {
  api.learnerMemory.mockResolvedValue(memory);
  onOpenThread = jest.fn();
  await act(async () => root.render(<MemoryLayers onOpenThread={onOpenThread} />));
};
beforeEach(() => { container = document.createElement("div"); document.body.appendChild(container); root = createRoot(container); });
afterEach(() => { act(() => root.unmount()); container.remove(); });

test("the synthesis has four sheets, each saying where it comes from", async () => {
  await show(MEMORY);
  expect(find("layer-profile").textContent).toContain("4/4");
  press(find("layer-profile"));
  expect(find("sheet-recent").textContent).toContain("Computed");
  expect(find("sheet-recent").textContent).toContain("3 traces · 1 day of work");
  expect(find("sheet-recent").textContent).toContain("Question × 2 · Quiz × 1");
  expect(find("sheet-knowledge").textContent).toContain("FamiliarCésar");
  expect(find("sheet-knowledge").querySelectorAll(".lp-chip--untried")).toHaveLength(12);
  expect(find("sheet-knowledge").textContent).toContain("and 2 more");
  expect(find("sheet-profile").textContent).toContain("Tu confonds la clé");
  expect(find("sheet-preferences").textContent).toContain("Length of answersShort");
  expect(find("sheet-preferences").textContent).toContain("Tu préfères les tableaux");
});

test("an empty memory says what to do and offers no graph", async () => {
  await show(EMPTY);
  expect(container.querySelector(".lp-graph-toggle")).toBeNull();
  press(find("layer-profile"));
  expect(find("sheet-recent").textContent).toContain("Nothing in the last four weeks.");
  expect(find("sheet-profile").textContent).toContain("has not noted");
});

test("in the graph, a note chosen lights its evidence only, and opens its conversations", async () => {
  await show(MEMORY);
  press(container.querySelector(".lp-graph-toggle"));
  const dimmed = (id) => find(`node-${id}`).getAttribute("class").includes("lp-dim");
  expect(dimmed("T1")).toBe(false);
  press(find("node-note-7"));
  expect(["T1", "T2", "profile", "E1", "knowledge"].map(dimmed)).toEqual([false, false, false, true, true]);
  const detail = container.querySelector(".lp-graph-detail");
  expect(detail.textContent).toContain("Recurring difficultyTu confonds la clé");
  press([...detail.querySelectorAll("button")][1]);
  expect(onOpenThread).toHaveBeenCalledWith("b");
  press(find("node-note-7"));
  expect(dimmed("E1")).toBe(false);
});

test("the graph can be read from the keyboard", async () => {
  await show(MEMORY);
  press(container.querySelector(".lp-graph-toggle"));
  const quiz = find("node-E1");
  expect(quiz.getAttribute("aria-label")).toBe("Quiz · César · Right");
  act(() => { quiz.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true })); });
  expect(quiz.getAttribute("aria-pressed")).toBe("true");
  expect(container.querySelector(".lp-graph-detail").textContent).toContain("César · Right");
});
