import { AlignLeft, BookOpen, Columns2, GraduationCap, Layers, ListChecks, Wand2 } from "lucide-react";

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
];

const ICONS = { quiz: ListChecks, sheet: BookOpen, summary: AlignLeft, flashcards: Layers, compare: Columns2, exam: GraduationCap };
export const iconOf = (skill) => ICONS[skill?.id] || Wand2;

// Accents and case ignored: "résumé" finds "resume"
export const plain = (text) => text.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();

const wordsOf = (skill) => [
  skill.handle, ...(skill.keywords || []), ...plain(skill.name).split(/[^a-z0-9]+/).filter(Boolean),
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
