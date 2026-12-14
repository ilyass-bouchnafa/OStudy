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
  expect(container.textContent).toContain("Course and past exams: QCM_VF");
  expect(container.textContent).not.toContain("Faux : deux inodes.");
  act(() => button("Show the answer").click());
  const answer = container.querySelector(".ex-answer");
  expect(answer.textContent).toContain("Faux : deux inodes.");
  expect(answer.querySelector(".chip").textContent).toBe("QCM_VF.pdf p. 7");
  act(() => button("Show all answers").click());
  expect(container.querySelectorAll(".ex-answer")).toHaveLength(2);
  act(() => button("Hide all answers").click());
  expect(container.querySelectorAll(".ex-answer")).toHaveLength(0);
});

test("a question modelled on a past exam says so, and which page only with the answer", () => {
  render({ examFiles: ["QCM_VF.pdf"] });
  const past = container.querySelectorAll(".ex-tags");
  expect(past).toHaveLength(1);
  expect(past[0].textContent).toBe("Like a past exam");
  expect(container.textContent).not.toContain("p. 1");          // the page holds the answer key
  act(() => button("Show the answer").click());
  expect(container.querySelector(".ex-model").textContent).toBe("Modelled on QCM_VF.pdf p. 1");
});

test("an exercise is marked as one", () => {
  act(() => root.render(<ExamQuestions renderSource={() => null} questions={[
    { kind: "exercise", question: "Chiffrer « ABC » avec César, clé 3.", answer: "A→D, B→E, C→F : « DEF ».",
      source: src("Crypto.pdf", 4), from_exam: null }]} />));
  expect(container.querySelector(".ex-tags").textContent).toBe("Exercise");
});

test("without a past exam, it says so and how to mark one", () => {
  render({ examFiles: [] });
  expect(container.textContent).toContain("Mark your past exams in DOCUMENTS");
});

test("a same page model is cited once, and an exercise's solution says to check it", () => {
  const page = src("QCM_VF.pdf", 10);
  act(() => root.render(<ExamQuestions renderSource={(s) => <span className="chip">{s.file} p. {s.page}</span>} questions={[
    { kind: "exercise", question: "Octet 3500 ?", answer: "7 blocs.", source: page, from_exam: page }]} />));
  act(() => button("Show the answer").click());
  const answer = container.querySelector(".ex-answer");
  expect(answer.querySelectorAll(".chip")).toHaveLength(1);
  expect(answer.textContent).toContain("Modelled on this past exam page");
  expect(answer.textContent).toContain("Generated solution: check the steps.");
});

test("an exam of the course outside the documents is suggested, added on a click", () => {
  const onAddExam = jest.fn();
  act(() => root.render(<ExamQuestions questions={QUESTIONS} renderSource={() => null} onAddExam={onAddExam}
                                       suggestions={[{ drive_id: "qcm", name: "QCM_VF.pdf" }]} />));
  const line = container.querySelector(".ex-suggest");
  expect(line.textContent).toContain("A past exam of this course is in your library");
  expect(line.textContent).toContain("QCM_VF is not among");
  act(() => line.querySelector("button").click());
  expect(onAddExam).toHaveBeenCalledWith({ drive_id: "qcm", name: "QCM_VF.pdf" });
});

describe("answering", () => {
  const attempt = {
    answer: "Les droits", verdict: "partial", score: 1, out_of: 2, advice: "Ajoute la taille.", counted: false, expected_wrong: false,
    points: [{ text: "Les droits", got: true }, { text: "La taille", got: false }],
    mistakes: [{ quote: "le nom aussi", why: "Il est dans le répertoire." }],
  };
  const write = (text) => {
    const box = container.querySelector("textarea");
    Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set.call(box, text);
    act(() => { box.dispatchEvent(new Event("input", { bubbles: true })); });
  };
  const one = (q = {}) => [{ ...QUESTIONS[1], hints: [], ...q }];

  test("the student writes, the answer is corrected point by point, beside the expected one", async () => {
    const onAnswer = jest.fn(() => Promise.resolve());
    render({ questions: one(), onAnswer, draftKey: "a" });
    expect(button("Correct my answer").disabled).toBe(true);
    write("Les droits");
    await act(async () => button("Correct my answer").click());
    expect(onAnswer).toHaveBeenCalledWith(0, "Les droits", false);
    render({ questions: one({ attempt }), onAnswer, draftKey: "a" });
    expect(container.querySelector(".ex-mark-head").textContent).toContain("Partly right");
    expect(container.querySelector(".ex-mark-score").textContent).toBe("1 / 2 points");
    expect(container.querySelectorAll(".ex-point--got, .ex-point--missing")).toHaveLength(2);
    expect(container.querySelector(".ex-mistake").textContent).toContain("le nom aussi");
    expect(container.querySelector(".ex-both .ex-answer").textContent).toContain("Tout sauf le contenu.");
    expect(container.querySelector("textarea")).toBeNull();
    act(() => button("Write it again").click());
    expect(container.querySelector("textarea").value).toBe("Les droits");
    expect(container.querySelector(".ex-answer")).toBeNull();          // written again without the answer in sight
  });

  test("an answer written after reading the expected one says so", async () => {
    const onAnswer = jest.fn(() => Promise.resolve());
    render({ questions: one(), onAnswer, draftKey: "b" });
    act(() => button("Show the answer").click());
    write("Tout sauf le contenu");
    await act(async () => button("Correct my answer").click());
    expect(onAnswer).toHaveBeenCalledWith(0, "Tout sauf le contenu", true);
  });

  test("a failed correction keeps the text, even after leaving the conversation", async () => {
    const onAnswer = jest.fn(() => Promise.reject(new Error("no model answered")));
    render({ questions: one(), onAnswer, draftKey: "c" });
    write("Ma longue réponse");
    await act(async () => button("Correct my answer").click());
    expect(container.querySelector("[role=alert]").textContent).toContain("no model answered");
    act(() => root.render(<div />));
    render({ questions: one(), onAnswer, draftKey: "c" });
    expect(container.querySelector("textarea").value).toBe("Ma longue réponse");
  });

  test("hints come one at a time, at most two", async () => {
    const onHint = jest.fn(() => Promise.resolve());
    render({ questions: one(), onAnswer: jest.fn(), onHint });
    await act(async () => button("A hint").click());
    expect(onHint).toHaveBeenCalledWith(0);
    render({ questions: one({ hints: ["Pense à ls -l."] }), onAnswer: jest.fn(), onHint });
    expect(container.querySelector(".hn").textContent).toContain("Pense à ls -l.");
    expect(button("Another hint")).toBeTruthy();
    render({ questions: one({ hints: ["a", "b"] }), onAnswer: jest.fn(), onHint });
    expect(button("hint")).toBeUndefined();
  });

  test("a skill being tried has no box and no hint", () => {
    render({});
    expect(container.querySelector("textarea")).toBeNull();
    expect(button("A hint")).toBeUndefined();
  });
});
