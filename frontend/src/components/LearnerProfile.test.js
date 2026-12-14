import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { LearnedNotice, MemorySection, ProfileCard } from "./LearnerProfile";
import { I18nProvider, applyLanguage } from "../i18n";

jest.mock("../api", () => ({
  api: { learnerProfile: jest.fn(), answerProfile: jest.fn(), forgetAnswer: jest.fn(), confirmAnswer: jest.fn(),
         setDeducing: jest.fn(), exportLearner: jest.fn(), eraseLearner: jest.fn(), skipQuestion: jest.fn(),
         skipAllQuestions: jest.fn() },
}));
const { api } = require("../api");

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
  applyLanguage("en");
  container.remove();
});
const button = (text, within = container) => [...within.querySelectorAll("button")].find(b => b.textContent.trim() === text);
const click = async (el) => act(async () => el.dispatchEvent(new MouseEvent("click", { bubbles: true })));

const AT = 1_765_000_000;
const view = (over = {}) => ({
  items: [
    { question: "age", value: "18_plus", source: "declared", active: true, confirmed: true, evidence: null,
      created_at: AT, updated_at: AT },
    { question: "length", value: "short", source: "inferred", active: true, confirmed: false,
      evidence: { thread_id: "t9", message_id: 4 }, created_at: AT, updated_at: AT },
  ],
  deducing: { allowed: true, locked: false, choice: null },
  ...over,
});

describe("What OStudy knows about you", () => {
  test("each answer shows its source and date; a deduction links to its message and can be kept or forgotten", async () => {
    api.learnerProfile.mockResolvedValue(view());
    api.forgetAnswer.mockResolvedValue(view({ items: view().items.slice(0, 1) }));
    api.confirmAnswer.mockResolvedValue(view());
    const onOpenThread = jest.fn();
    await act(async () => root.render(<MemorySection onOpenThread={onOpenThread} />));

    const age = container.querySelector("[data-testid=memory-age]");
    expect(age.querySelector("select").value).toBe("18_plus");
    expect(age.textContent).toContain("Your answer");
    expect(button("See the message", age)).toBeUndefined();
    const length = container.querySelector("[data-testid=memory-length]");
    expect(length.textContent).toContain("Deduced");
    await click(button("See the message", length));
    expect(onOpenThread).toHaveBeenCalledWith("t9");
    await click(button("OK", length));
    expect(api.confirmAnswer).toHaveBeenCalledWith("length");
    await click(button("Forget", container.querySelector("[data-testid=memory-length]")));
    await click(button("Forget only this", container.querySelector("[data-testid=memory-length]")));
    expect(api.forgetAnswer).toHaveBeenCalledWith("length");
    expect(container.querySelector("[data-testid=memory-length] select").value).toBe("");
    expect(container.querySelector("[data-testid=memory-length]").textContent).toContain("Not answered");
  });

  test("an answer is changed from its list, the switch is locked under 15, erasing asks first", async () => {
    api.learnerProfile.mockResolvedValue(view({ deducing: { allowed: false, locked: true, choice: null } }));
    api.answerProfile.mockResolvedValue({});
    api.eraseLearner.mockResolvedValue(view({ items: [] }));
    await act(async () => root.render(<MemorySection />));
    const select = container.querySelector("[data-testid=memory-goal] select");
    await act(async () => {
      select.value = "exam_soon";
      select.dispatchEvent(new Event("change", { bubbles: true }));
    });
    expect(api.answerProfile).toHaveBeenCalledWith("goal", "exam_soon");
    expect(container.querySelector("input[type=checkbox]").disabled).toBe(true);
    expect(container.textContent).toContain("Off under 15, or while your age is not given.");

    await click(button("Erase everything"));
    expect(api.eraseLearner).not.toHaveBeenCalled();
    await click(button("Yes, erase"));
    expect(api.eraseLearner).toHaveBeenCalled();
  });

  test("the page reads right to left in Arabic", async () => {
    api.learnerProfile.mockResolvedValue(view());
    await act(async () => root.render(<I18nProvider initial="ar"><MemorySection /></I18nProvider>));
    expect(document.documentElement.dir).toBe("rtl");
    expect(container.textContent).toContain("عمرك");
  });
});

test("the chat card asks the questions left and closes for good", async () => {
  api.skipQuestion.mockResolvedValue({});
  const onClose = jest.fn();
  await act(async () => root.render(<ProfileCard pending={["goal"]} onClose={onClose} />));
  expect(container.querySelector("[role=radiogroup]").textContent).toContain("An exam soon");
  await click(button("Skip"));
  expect(api.skipQuestion).toHaveBeenCalledWith("goal");
  expect(onClose).toHaveBeenCalled();
});

test("a deduction is announced under its answer: kept, or forgotten and gone", async () => {
  const actions = { onConfirm: jest.fn(() => Promise.resolve()), onForget: jest.fn(() => Promise.resolve()),
                    onChange: jest.fn() };
  await act(async () => root.render(<LearnedNotice learned={{ question: "length", value: "short" }} {...actions} />));
  expect(container.textContent).toContain("Noted. Length of answers: Short");
  await click(button("Change"));
  expect(actions.onChange).toHaveBeenCalled();
  await click(button("OK"));
  expect(container.textContent).toContain("Kept");
  await act(async () => root.render(<LearnedNotice key="2" learned={{ question: "goal", value: "exam_soon" }} {...actions} />));
  await click(button("Forget"));
  expect(actions.onForget).toHaveBeenCalled();
  expect(container.querySelector("[data-testid=learned]")).toBeNull();
});

const notion = (name, more = {}) => ({ notion: name, mastery: null, answers: 0, correct: 0, cards_known: 0,
                                        cards_to_review: 0, ...more });

test("my progress: notions get a state from the answers", () => {
  const { notionState } = require("./LearnerProfile");
  expect(notionState(notion("a", { mastery: 0.81, answers: 2 }))).toBe("mastered");
  expect(notionState(notion("a", { mastery: 0.3, answers: 2 }))).toBe("weak");
  expect(notionState(notion("a", { mastery: 0.6, answers: 3 }))).toBe("working");
  expect(notionState(notion("a", { answers: 1 }))).toBe("working");         // one answer: tried, no mastery yet
  expect(notionState(notion("a", { cards_to_review: 1 }))).toBe("working");
  expect(notionState(notion("a"))).toBe("untried");
});

test("my progress: documents by folder, a folder with only one folder is joined to it", () => {
  const { progressTree } = require("./LearnerProfile");
  const tree = progressTree([
    { drive_id: "c1", name: "Cours1.pdf", path: "S7/MOD 7.1 - EFI/01. Cours/Cours1.pdf",
      notions: [notion("Maillage", { mastery: 0.9, answers: 3 }), notion("Rigidité")] },
    { drive_id: "c2", name: "TD1.pdf", path: "S7/MOD 7.1 - EFI/03. Exercices/TD1.pdf", notions: [notion("Poutre")] },
    { drive_id: "c3", name: "Notes.pdf", path: "Notes.pdf", notions: [notion("Divers", { answers: 1 })] },
  ]);
  expect(tree.files.map(f => f.name)).toEqual(["Notes.pdf"]);
  expect(tree.folders.map(f => f.name)).toEqual(["S7 / MOD 7.1 - EFI"]);
  const course = tree.folders[0];
  expect(course.folders.map(f => f.name)).toEqual(["01. Cours", "03. Exercices"]);
  expect(course.counts).toEqual({ mastered: 1, working: 0, weak: 0, untried: 2 });
  expect(tree.counts).toEqual({ mastered: 1, working: 1, weak: 0, untried: 2 });
});

test("my progress: a ring for all the courses, then each course, its files and their notions", async () => {
  const { ProgressSection } = require("./LearnerProfile");
  api.learnerProgress = jest.fn(() => Promise.resolve({ documents: [
    { drive_id: "algo", name: "Algo.pdf", path: "Info/Algo.pdf", notions: [
      notion("Tri rapide", { mastery: 0.81, answers: 2, correct: 2, cards_known: 1 }), notion("Graphes")] },
    { drive_id: "crypto", name: "Crypto.pdf", path: "Info/Crypto.pdf", notions: [notion("César")] }] }));
  await act(async () => root.render(<ProgressSection />));
  const overview = container.querySelector("[data-testid=progress-overview]");
  expect(overview.querySelector("[role=img]").getAttribute("aria-label")).toBe("1 of 3 notions mastered");
  expect(overview.textContent).toContain("Mastered1");
  expect(overview.textContent).toContain("Not tested yet2");
  expect(container.querySelector(".lp-folder-name").textContent).toBe("Info");
  const algo = container.querySelector("[data-testid=progress-algo]");
  expect(algo.open).toBe(true);
  const chip = [...algo.querySelectorAll(".lp-chip")].find(c => c.textContent.includes("Tri rapide"));
  expect(chip.className).toContain("lp-chip--mastered");
  expect(chip.title).toBe("Mastered · Mastery 81% · 2 right out of 2 · 1 known · 0 to review");
  expect(container.querySelector("[data-testid=progress-crypto]").open).toBe(false);
});

test("my progress: a notion clicked offers to test it, revise it or have it explained", async () => {
  const { ProgressSection } = require("./LearnerProfile");
  const doc = { drive_id: "crypto", name: "Crypto.pdf", path: "Crypto.pdf", notions: [notion("César"), notion("Vigenère")] };
  api.learnerProgress = jest.fn(() => Promise.resolve({ documents: [doc] }));
  const onNotionAction = jest.fn();
  await act(async () => root.render(<ProgressSection onNotionAction={onNotionAction} />));
  const chip = () => [...container.querySelectorAll(".lp-chip-btn")].find(b => b.textContent.includes("Vigenère"));
  expect(container.querySelector(".lp-actions-bar")).toBeNull();
  act(() => chip().click());
  expect(chip().getAttribute("aria-pressed")).toBe("true");
  const bar = container.querySelector(".lp-actions-bar");
  expect([...bar.querySelectorAll("button")].map(b => b.textContent)).toEqual(["Test me", "Revision sheet", "Explain"]);
  act(() => [...bar.querySelectorAll("button")][0].click());
  expect(onNotionAction).toHaveBeenCalledWith(expect.objectContaining({ drive_id: "crypto" }), "Vigenère", "quiz");
  act(() => chip().click());
  expect(container.querySelector(".lp-actions-bar")).toBeNull();
});

test("my progress without a chat to open: the notions are not buttons", async () => {
  const { ProgressSection } = require("./LearnerProfile");
  api.learnerProgress = jest.fn(() => Promise.resolve({ documents: [
    { drive_id: "c", name: "C.pdf", path: "C.pdf", notions: [notion("César")] }] }));
  await act(async () => root.render(<ProgressSection />));
  expect(container.querySelector(".lp-chip-btn")).toBeNull();
});

test("the memory in three layers: traces, the facts they show, the profile", async () => {
  const MemoryLayers = require("./MemoryLayers").default;
  api.learnerMemory = jest.fn(() => Promise.resolve({
    counts: { traces: 3, facts: 1, profile: 2 },
    traces: [
      { ref: "E3", kind: "flashcard", correct: false, detail: {}, notion: "César", drive_id: "c", document: "Crypto.pdf", page: 12,
        thread_id: "t1", message_id: 4, created_at: 1765000000 },
      { ref: "E2", kind: "quiz", correct: true, detail: {}, notion: "César", drive_id: "c", document: "Crypto.pdf", page: 12,
        thread_id: "t1", message_id: 4, created_at: 1765000000 }],
    facts: [{ notion: "César", drive_id: "c", document: "Crypto.pdf", state: "mastered", mastery: 0.85, answers: 2,
              correct: 2, traces: 3, updated_at: 1765000000 }],
    notes: [], profile: [], recent: [], knowledge: { familiar: [], practicing: [], unsure: [], met: [] } }));
  const onOpenThread = jest.fn();
  await act(async () => root.render(<MemoryLayers onOpenThread={onOpenThread} />));
  const card = (id) => container.querySelector(`[data-testid=layer-${id}]`);
  expect(["traces", "facts", "profile"].map(id => card(id).textContent.slice(0, 3))).toEqual(["L13", "L21", "L32"]);
  act(() => card("facts").click());
  const facts = container.querySelector("[data-testid=layer-facts-body]");
  expect(facts.textContent).toContain("César");
  expect(facts.textContent).toContain("Mastered · Crypto.pdf · 2 right out of 2 · 3 traces");
  act(() => card("traces").click());
  expect(container.querySelector("[data-testid=layer-facts-body]")).toBeNull();
  const traces = container.querySelector("[data-testid=layer-traces-body]");
  expect([...traces.querySelectorAll(".lp-trace-result")].map(r => r.textContent)).toEqual(["To review", "Right"]);
  expect(traces.textContent).toContain("The 2 newest of 3.");
  act(() => [...traces.querySelectorAll("button")][0].click());
  expect(onOpenThread).toHaveBeenCalledWith("t1");
});

describe("the notes the AI wrote", () => {
  const written = { id: 7, category: "difficulty", text: "Tu confonds la clé et le décalage.", edited: false, confirmed: false,
                    created_at: 1765000000, updated_at: 1765000000,
                    evidence: [{ ref: "T1", thread_id: "a", message_id: 1 }, { ref: "T2", thread_id: "a", message_id: 3 },
                               { ref: "T3", thread_id: "b", message_id: 2 }] };
  const memory = (notes) => ({ counts: { traces: 3, facts: notes.length, profile: 0 }, facts: [], notes, profile: [], traces: [
    { ref: "T3", kind: "check", correct: false, notion: null, detail: {}, thread_id: "b", message_id: 2, created_at: 1765000000 }] });
  const note = () => container.querySelector("[data-testid=note-7]");
  const button = (label) => [...note().querySelectorAll("button")].find(b => b.textContent === label);
  const show = async (onOpenThread) => {
    const MemoryLayers = require("./MemoryLayers").default;
    api.learnerMemory = jest.fn(() => Promise.resolve(memory([written])));
    await act(async () => root.render(<MemoryLayers onOpenThread={onOpenThread} />));
    act(() => container.querySelector("[data-testid=layer-facts]").click());
  };

  test("each says who wrote it and opens the conversations it rests on", async () => {
    const onOpenThread = jest.fn();
    await show(onOpenThread);
    expect(note().textContent).toContain("Recurring difficultyDeduced, to confirm");
    expect(note().textContent).toContain("3 traces");
    act(() => button("Evidence 2").click());
    expect(onOpenThread).toHaveBeenCalledWith("b");
  });

  test("the student confirms it, writes it again or forgets it", async () => {
    await show(jest.fn());
    api.confirmNote = jest.fn(() => Promise.resolve(memory([{ ...written, confirmed: true }])));
    await act(async () => button("That's right").click());
    expect(api.confirmNote).toHaveBeenCalledWith(7);
    expect(button("That's right")).toBeUndefined();
    expect(note().textContent).toContain("Deduced, confirmed by you");
    act(() => button("Edit").click());
    const box = note().querySelector("textarea");
    act(() => {
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(box, "C'est compris");
      box.dispatchEvent(new Event("input", { bubbles: true }));
    });
    api.editNote = jest.fn(() => Promise.resolve(memory([{ ...written, text: "C'est compris", edited: true, confirmed: true }])));
    await act(async () => button("Save").click());
    expect(api.editNote).toHaveBeenCalledWith(7, "C'est compris");
    expect(note().textContent).toContain("Your words");
    api.forgetNote = jest.fn(() => Promise.reject(new Error("offline")));
    await act(async () => button("Forget").click());
    expect(container.textContent).toContain("offline");
    api.forgetNote = jest.fn(() => Promise.resolve(memory([])));
    await act(async () => button("Forget").click());
    expect(note()).toBeNull();
    expect(container.textContent).toContain("Nothing noted yet");
  });

  test("a trace says what was done, even outside the course", async () => {
    await show(jest.fn());
    act(() => container.querySelector("[data-testid=layer-traces]").click());
    expect(container.querySelector(".lp-trace").textContent).toContain("Your attemptOutside your courseNot yet");
  });
});

test("the memory page still shows the profile when the layers cannot be read", async () => {
  const { MemorySection } = require("./LearnerProfile");
  api.learnerProfile = jest.fn(() => Promise.resolve({ items: [], deducing: { allowed: true, locked: false, choice: true } }));
  api.learnerMemory = jest.fn(() => Promise.reject(new Error("down")));
  await act(async () => root.render(<MemorySection />));
  expect(container.querySelector(".lp-layers")).toBeNull();
  expect(container.querySelector("#memory-profile")).not.toBeNull();
});

test("what do you know about me: what is kept now, and the way to the page", async () => {
  const { MemoryRecap } = require("./LearnerProfile");
  api.learnerProfile = jest.fn(() => Promise.resolve({ items: [
    { question: "goal", value: "exam_soon", source: "inferred", evidence: null },
    { question: "length", value: "short", source: "declared", evidence: null }] }));
  api.learnerMemory = jest.fn(() => Promise.resolve({ notes: [
    { id: 4, category: "explanation", text: "Tu préfères des exemples.", edited: false, confirmed: false, evidence: [] }] }));
  const onOpen = jest.fn();
  await act(async () => root.render(<MemoryRecap onOpen={onOpen} />));
  const recap = container.querySelector("[data-testid=memory-recap]");
  expect(recap.querySelectorAll("li")).toHaveLength(3);
  expect(recap.textContent).toContain("Tu préfères des exemples.Deduced, to confirm");
  expect(recap.textContent).toContain("Deduced");
  expect(recap.textContent).toContain("Your answer");
  act(() => [...recap.querySelectorAll("button")].pop().click());
  expect(onOpen).toHaveBeenCalled();
});

test("forgetting a deduction offers to delete the message it came from", async () => {
  const { MemorySection } = require("./LearnerProfile");
  const view = { items: [{ question: "goal", value: "exam_soon", source: "inferred", confirmed: false, active: true,
                           updated_at: 1765000000, evidence: { thread_id: "t", message_id: 4 } }],
                 deducing: { allowed: true, locked: false, choice: true } };
  api.learnerProfile = jest.fn(() => Promise.resolve(view));
  api.forgetAnswer = jest.fn(() => Promise.resolve({ ...view, items: [] }));
  await act(async () => root.render(<MemorySection />));
  const row = () => container.querySelector("[data-testid=memory-goal]");
  const press = async (label) => act(async () =>
    [...row().querySelectorAll("button")].find(b => b.textContent.trim() === label).click());
  await press("Forget");
  expect(api.forgetAnswer).not.toHaveBeenCalled();
  await press("Also delete the message");
  expect(api.forgetAnswer).toHaveBeenCalledWith("goal", true);
});
