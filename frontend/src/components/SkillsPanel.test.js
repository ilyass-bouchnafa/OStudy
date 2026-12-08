import React, { act } from "react";
import { createRoot } from "react-dom/client";
import SkillsPanel from "./SkillsPanel";
import { api } from "../api";

jest.mock("../api", () => ({ api: {
  setSkillActive: jest.fn(), deleteSkill: jest.fn(), createSkill: jest.fn(), updateSkill: jest.fn(), trySkill: jest.fn(),
} }));
jest.mock("react-markdown", () => ({ children }) => <div className="md-stub">{children}</div>);
jest.mock("remark-gfm", () => () => {});

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let container;
let root;
beforeEach(() => {
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
  jest.clearAllMocks();
});
afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

const SKILLS = [
  { id: "quiz", name: "Quiz", handle: "quiz", description: "Multiple-choice questions", builtin: true, active: true },
  { id: "sheet", name: "Revision sheet", handle: "sheet", description: "", builtin: true, active: false },
  { id: "my-1", name: "Oral", handle: "oral", description: "Script", builtin: false, active: true,
    instructions: "Écris un script oral.", input_mode: "topic", length: "short" },
];
const flush = () => act(() => new Promise(r => setTimeout(r, 0)));
const button = (text, scope = container) => [...scope.querySelectorAll("button")].find(b => b.textContent.trim() === text);
const section = (title) => [...container.querySelectorAll("section")].find(s => s.querySelector("h3").textContent === title);
const render = (props = {}) => {
  const h = { onChange: jest.fn(), onReload: jest.fn(), onClose: jest.fn() };
  act(() => root.render(<SkillsPanel skills={SKILLS} threadId="t1" {...h} {...props} />));
  return h;
};
const setField = (el, value) => {
  const proto = el.tagName === "TEXTAREA" ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
  act(() => { Object.getOwnPropertyDescriptor(proto, "value").set.call(el, value); el.dispatchEvent(new Event("input", { bubbles: true })); });
};

test("active and available skills; only the user's own can be edited or deleted", () => {
  render();
  expect(section("Active").textContent).toContain("Quiz");
  expect(section("Available").textContent).toContain("Revision sheet");
  const quizRow = [...container.querySelectorAll(".sk-row")].find(r => r.textContent.includes("Quiz"));
  expect(quizRow.querySelector("[title=Delete]")).toBeNull();
  const mineRow = [...container.querySelectorAll(".sk-row")].find(r => r.textContent.includes("Oral"));
  expect(mineRow.querySelector("[title=Delete]")).not.toBeNull();
});

test("removing a built-in skill sends it to Available", async () => {
  api.setSkillActive.mockResolvedValue({ ...SKILLS[0], active: false });
  const h = render();
  const quizRow = [...container.querySelectorAll(".sk-row")].find(r => r.textContent.includes("Quiz"));
  act(() => button("Remove", quizRow).click());
  await flush();
  expect(api.setSkillActive).toHaveBeenCalledWith("quiz", false);
  expect(h.onChange.mock.calls[0][0].find(s => s.id === "quiz").active).toBe(false);
});

test("deleting the user's skill asks first", async () => {
  window.confirm = jest.fn(() => true);
  api.deleteSkill.mockResolvedValue(SKILLS.slice(0, 2));
  const h = render();
  const mineRow = [...container.querySelectorAll(".sk-row")].find(r => r.textContent.includes("Oral"));
  act(() => mineRow.querySelector("[title=Delete]").click());
  await flush();
  expect(window.confirm).toHaveBeenCalled();
  expect(h.onChange).toHaveBeenCalledWith(SKILLS.slice(0, 2));
});

test("a new skill can be tried before it is saved", async () => {
  api.trySkill.mockResolvedValue({ answer: "Une séquence génère des numéros [Cours.pdf, Page 5]", sources: [],
                                   study: { kind: "text", skill: { id: "draft", name: "Flash" }, passages_used: 1, passages_total: 1 } });
  api.createSkill.mockResolvedValue({ id: "my-2", name: "Flash", handle: "flash", builtin: false, active: true });
  const h = render();
  act(() => button("Create a skill").click());
  setField(container.querySelector(".sk-editor input"), "Flash");
  setField(container.querySelector(".sk-editor textarea"), "Écris des questions courtes et leurs réponses.");
  setField(container.querySelector(".sk-try input"), "les séquences");
  act(() => button("Try").click());
  await flush();
  expect(api.trySkill).toHaveBeenCalledWith(expect.objectContaining({ name: "Flash", input_mode: "topic" }), "t1", "les séquences");
  expect(container.querySelector(".sk-preview").textContent).toContain("Une séquence génère des numéros");
  act(() => button("Save").click());
  await flush();
  expect(h.onChange.mock.calls.at(-1)[0].map(s => s.id)).toEqual(["quiz", "sheet", "my-1", "my-2"]);
  expect(container.querySelector(".sk-editor")).toBeNull();
});
