import { t } from "./i18n";

// What the pages about the student say (profile, memory, progress): read when shown, in the
// language of the moment.

// The welcome questionnaire (src/learner_store.py): six closed choices, each can be skipped.
// Labels are read when shown, in the language of the moment.
export const QUESTIONS = {
  age: { title: () => t("Your age"), choices: [
    ["under_15", () => t("Under 15")], ["15_17", () => t("15 to 17")], ["18_plus", () => t("18 or older")]] },
  level: { title: () => t("You study in…"), choices: [
    ["middle_school", () => t("Middle school")], ["high_school", () => t("High school")],
    ["undergraduate", () => t("University, years 1 to 3")],
    ["graduate_or_vocational", () => t("Master's and beyond, or vocational training")]] },
  goal: { title: () => t("Your goal"), choices: [
    ["exam_soon", () => t("An exam soon")], ["follow_course", () => t("Follow the course")],
    ["catch_up", () => t("Catch up on the basics")]] },
  stuck: { title: () => t("Stuck on an exercise, you prefer"), choices: [
    ["hint", () => t("A hint")], ["method", () => t("The method")], ["worked_example", () => t("A similar worked example")]] },
  length: { title: () => t("Length of answers"), choices: [
    ["short", () => t("Short")], ["balanced", () => t("Balanced")], ["detailed", () => t("Detailed, with examples")]] },
  language: { title: () => t("Course and question in two languages"), choices: [
    ["mine", () => t("My language")], ["course", () => t("The course's language")],
    ["mine_with_course_terms", () => t("My language, with the course's terms")]] },
};
export const QUESTION_IDS = Object.keys(QUESTIONS);

export const answerLabel = (question, value) =>
  (QUESTIONS[question]?.choices.find(([v]) => v === value)?.[1] || (() => value))();

export const day = (seconds, lang) => new Date(seconds * 1000).toLocaleDateString(lang, { day: "numeric", month: "long", year: "numeric" });

// The state of a notion, from the student's answers (components/LearnerProfile.jsx, notionState)
export const STATE_LABELS = {
  mastered: () => t("Mastered"), working: () => t("In progress"), weak: () => t("To work on"), untried: () => t("Not tested yet"),
};

// What a trace of the student's work is (src/student_memory.py)
export const TRACE_KINDS = {
  quiz: () => t("Quiz"), flashcard: () => t("Flashcards"), question: () => t("Question"), exercise: () => t("Exercise"),
  hint: () => t("Hint"), check: () => t("Your attempt"), simpler: () => t("Explained again"),
  lookup: () => t("In my course?"), study: () => t("Study tool"), exam: () => t("Exam question"),
};

export function traceResult(trace) {
  if (trace.kind === "flashcard") return trace.correct === null ? t("Mark removed") : trace.correct ? t("Knew it") : t("To review");
  if (trace.kind === "quiz") return trace.correct ? t("Right") : t("Wrong");
  if (trace.kind === "check") return trace.correct ? t("Right") : t("Not yet");
  if (trace.kind === "exam") {
    const result = trace.correct === null || trace.correct === undefined ? t("Partly right") : trace.correct ? t("Right") : t("Not yet");
    return trace.detail?.marks ? `${result} (${trace.detail.marks})` : result;
  }
  if (trace.kind === "study") return trace.detail?.skill || "";
  return "";
}

export const NOTE_CATEGORIES = {
  level: () => t("Level"), difficulty: () => t("Recurring difficulty"), explanation: () => t("What works for you"),
  format: () => t("Form you prefer"), about: () => t("Good to know"),
};
