// The modes of a question (a study tool's answer is "study"). The tutor is the default.
export const ANSWER_MODE_IDS = ["tutor", "rag", "direct"];
export const DEFAULT_MODE = "tutor";

// A conversation reopens in the mode of its last answer; none yet: null (the current mode stays)
export function lastAnswerMode(history) {
  const last = [...history].reverse().find(m => m.role === "assistant" && ANSWER_MODE_IDS.includes(m.mode));
  return last ? last.mode : null;
}
