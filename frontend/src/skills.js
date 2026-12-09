import { AlignLeft, BookA, BookOpen, CheckCheck, Columns2, GraduationCap, Layers, ListChecks, Network, Wand2 } from "lucide-react";
import { t } from "./i18n";

// Built-in skills as the server lists them (GET /skills), used until it answers
export const DEFAULT_SKILLS = [
  { id: "quiz", name: "Quiz", handle: "quiz", description: "Multiple-choice questions", renderer: "quiz",
    builtin: true, active: true, input_mode: "topic", length: "medium", keywords: ["qcm", "mcq"] },
  { id: "sheet", name: "Revision sheet", handle: "sheet", description: "What to know, point by point", renderer: "sheet",
    builtin: true, active: true, input_mode: "topic", length: "medium", keywords: ["revision", "fiche"] },
  { id: "summary", name: "Summary", handle: "summary", description: "The main ideas", renderer: "summary",
    builtin: true, active: true, input_mode: "topic", length: "medium", keywords: ["resume", "synthese"] },
  { id: "flashcards", name: "Flashcards", handle: "flashcards", description: "A question on the front, its answer on the back",
    renderer: "flashcards", builtin: true, active: true, input_mode: "topic", length: "medium", keywords: ["cartes", "cards", "flash"] },
  { id: "compare", name: "Compare", handle: "compare", description: "Two or three notions side by side, in a table",
    renderer: "compare", builtin: true, active: true, input_mode: "notions", length: "medium",
    keywords: ["comparer", "comparaison", "versus", "vs", "difference"] },
  { id: "exam", name: "Exam questions", handle: "exam", description: "Questions likely at the exam, from your past exams and the course",
    renderer: "exam", builtin: true, active: true, input_mode: "topic", length: "medium",
    keywords: ["examen", "annales", "partiel", "probable"] },
  { id: "mindmap", name: "Mind map", handle: "mindmap", description: "The notions and how they fit together, as a tree",
    renderer: "mindmap", builtin: true, active: true, input_mode: "topic", length: "medium",
    keywords: ["carte", "mentale", "mind", "map", "schema"] },
  { id: "glossary", name: "Glossary", handle: "glossary", description: "The terms to know, each with its definition",
    renderer: "text", builtin: true, active: false, input_mode: "topic", length: "long", keywords: ["glossaire", "lexique", "termes"] },
  { id: "correct", name: "Check my answer", handle: "correct", description: "Paste your answer: what is right, wrong or missing",
    renderer: "text", builtin: true, active: false, input_mode: "text", length: "medium",
    keywords: ["corrige", "corriger", "correction", "verifie"] },
];

const ICONS = { quiz: ListChecks, sheet: BookOpen, summary: AlignLeft, flashcards: Layers, compare: Columns2, exam: GraduationCap, mindmap: Network, glossary: BookA, correct: CheckCheck };
export const iconOf = (skill) => ICONS[skill?.id] || Wand2;

// The built-in skills speak the language of the interface; the user's own keep their words
const BUILTIN_TEXT = () => ({
  quiz: [t("Quiz"), t("Multiple-choice questions")],
  sheet: [t("Revision sheet"), t("What to know, point by point")],
  summary: [t("Summary"), t("The main ideas")],
  flashcards: [t("Flashcards"), t("A question on the front, its answer on the back")],
  compare: [t("Compare"), t("Two or three notions side by side, in a table")],
  exam: [t("Exam questions"), t("Questions likely at the exam, from your past exams and the course")],
  mindmap: [t("Mind map"), t("The notions and how they fit together, as a tree")],
  glossary: [t("Glossary"), t("The terms to know, each with its definition")],
  correct: [t("Check my answer"), t("Paste your answer: what is right, wrong or missing")],
});
const builtinText = (skill) => (skill?.id ? BUILTIN_TEXT()[skill.id] : null);   // a user's skill never takes a built-in id
export const skillName = (skill) => builtinText(skill)?.[0] || skill?.name || "";
export const skillDescription = (skill) => builtinText(skill)?.[1] || skill?.description || "";

// Accents and case ignored: "résumé" finds "resume"
export const plain = (text) => text.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();

const wordsOf = (skill) => [
  skill.handle, ...(skill.keywords || []),
  ...plain(`${skill.name} ${skillName(skill)}`).split(/[^\p{L}\p{N}]+/u).filter(Boolean),
];

// Skills whose handle, name or keywords start with what follows "@"
export const matchingSkills = (skills, query) => {
  const q = plain(query);
  return skills.filter(s => wordsOf(s).some(w => w.startsWith(q)));
};

// "@quiz " typed in full: the skill whose handle or keyword is exactly that word
export const skillNamed = (skills, word) => {
  const w = plain(word);
  return skills.find(s => s.handle === w || (s.keywords || []).includes(w));
};
