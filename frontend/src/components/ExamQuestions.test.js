import React, { act } from "react";
import { createRoot } from "react-dom/client";
import ExamQuestions from "./ExamQuestions";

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

const src = (file, page) => ({ file, page, drive_id: file, format: "pdf" });
const QUESTIONS = [
  { question: "Vrai ou faux : copier crée un lien physique.", answer: "Faux : deux inodes.", source: src("QCM_VF.pdf", 7),
    from_exam: src("QCM_VF.pdf", 1) },
  { question: "Que contient l'inode ?", answer: "Tout sauf le contenu.", source: src("Chap2.pdf", 14), from_exam: null },
];
const render = (props) => act(() => root.render(
  <ExamQuestions questions={QUESTIONS} renderSource={(s) => <span className="chip">{s.file} p. {s.page}</span>} {...props} />));
const button = (text) => [...container.querySelectorAll("button")].find(b => b.textContent.includes(text));

test("answers stay hidden until asked, each with its page", () => {
  render({ examFiles: ["QCM_VF.pdf"] });
  expect(container.textContent).toContain("past exams: QCM_VF.");
  expect(container.textContent).not.toContain("Faux : deux inodes.");
  act(() => button("Show the answer").click());
  const answer = container.querySelector(".ex-answer");
  expect(answer.textContent).toContain("Faux : deux inodes.");
  expect(answer.querySelector(".chip").textContent).toBe("QCM_VF.pdf p. 7");
  act(() => button("Show all the answers").click());
  expect(container.querySelectorAll(".ex-answer")).toHaveLength(2);
  act(() => button("Hide the answers").click());
  expect(container.querySelectorAll(".ex-answer")).toHaveLength(0);
});

test("a question taken from a past exam says where", () => {
  render({ examFiles: ["QCM_VF.pdf"] });
  const past = container.querySelectorAll(".ex-past");
  expect(past).toHaveLength(1);
  expect(past[0].textContent).toContain("Asked in a past exam");
  expect(past[0].textContent).toContain("QCM_VF.pdf p. 1");
});

test("without a past exam, it says so and how to mark one", () => {
  render({ examFiles: [] });
  expect(container.textContent).toContain("Mark your past exams in DOCUMENTS");
});
