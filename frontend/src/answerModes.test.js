import { DEFAULT_MODE, lastAnswerMode } from "./answerModes";

test("the tutor is the default mode", () => {
  expect(DEFAULT_MODE).toBe("tutor");
});

test("a conversation reopens in the mode of its last answer, study tools aside", () => {
  const history = [
    { role: "user", content: "Q1" }, { role: "assistant", mode: "rag" },
    { role: "user", content: "Q2" }, { role: "assistant", mode: "direct" },
    { role: "user", content: "quiz" }, { role: "assistant", mode: "study" },
  ];
  expect(lastAnswerMode(history)).toBe("direct");
  expect(lastAnswerMode([...history, { role: "user" }, { role: "assistant", mode: "tutor" }])).toBe("tutor");
  expect(lastAnswerMode([{ role: "user", content: "Q" }])).toBeNull();
  expect(lastAnswerMode([])).toBeNull();
});
