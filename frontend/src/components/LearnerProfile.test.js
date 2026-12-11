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

test("my progress: each document's notions, a bar once two answers rest on one, the cards behind it", async () => {
  const { ProgressSection } = require("./LearnerProfile");
  api.learnerProgress = jest.fn(() => Promise.resolve({ documents: [
    { drive_id: "algo", name: "Algo.pdf", notions: [
      { notion: "Tri rapide", mastery: 0.81, answers: 2, correct: 2, cards_known: 1, cards_to_review: 0 },
      { notion: "Graphes", mastery: null, answers: 0, correct: 0, cards_known: 0, cards_to_review: 0 }] },
    { drive_id: "crypto", name: "Crypto.pdf", notions: [
      { notion: "César", mastery: null, answers: 0, correct: 0, cards_known: 0, cards_to_review: 0 }] }] }));
  await act(async () => root.render(<ProgressSection />));
  const algo = container.querySelector("[data-testid=progress-algo]");
  expect(algo.open).toBe(true);
  expect(algo.querySelector("[role=meter]").getAttribute("aria-valuenow")).toBe("81");
  expect(algo.querySelectorAll("[role=meter]")).toHaveLength(1);
  expect(algo.textContent).toContain("2 right out of 2 · 1 known · 0 to review");
  expect(algo.textContent).toContain("Not tested yet");
  expect(algo.textContent).toContain("1 notion tested");
  expect(container.querySelector("[data-testid=progress-crypto]").open).toBe(false);
});

test("what do you know about me: what is kept now, and the way to the page", async () => {
  const { MemoryRecap } = require("./LearnerProfile");
  api.learnerProfile = jest.fn(() => Promise.resolve({ items: [
    { question: "goal", value: "exam_soon", source: "inferred", evidence: null },
    { question: "length", value: "short", source: "declared", evidence: null }] }));
  const onOpen = jest.fn();
  await act(async () => root.render(<MemoryRecap onOpen={onOpen} />));
  const recap = container.querySelector("[data-testid=memory-recap]");
  expect(recap.querySelectorAll("li")).toHaveLength(2);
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
