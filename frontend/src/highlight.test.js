import { clearHighlights, findPassageRanges, highlightPassages, normalizeWithMap } from "./highlight";

const marked = (root) => [...root.querySelectorAll("mark")].map(m => m.textContent).join("|");

test("normalized text keeps a map back to the original characters", () => {
  const { norm, map } = normalizeWithMap("  L'Ordonnancement — Équitable !");
  expect(norm).toBe("l ordonnancement equitable");
  expect(map[norm.indexOf("equitable")]).toBe("  L'Ordonnancement — Équitable !".indexOf("Équitable"));
});

test("a passage is found despite case, accents, spacing and punctuation", () => {
  const text = "Intro.\n\nLe  TOURNIQUET attribue un quantum,\nà chaque processus. Fin.";
  const [[s, e]] = findPassageRanges(text, ["le tourniquet attribue un quantum a chaque processus"]);
  expect(text.slice(s, e)).toBe("Le  TOURNIQUET attribue un quantum,\nà chaque processus");
});

test("a passage that differs in places is found window by window", () => {
  const words = "un processus leger partage son espace d adressage avec les autres threads du meme processus " +
    "mais garde sa propre pile et ses registres pour s executer de facon independante";
  // in the middle: a word changed and a hyphenated word, as in an exported document
  const shown = words.replace("autres", "autres (tous les)").replace("registres", "regis- tres");
  const page = `Titre. ${shown}. Suite du cours sans rapport.`;
  const ranges = findPassageRanges(page, [words]);
  expect(ranges).toHaveLength(1);
  const found = page.slice(...ranges[0]);
  expect(found.startsWith("un processus")).toBe(true);
  expect(found.endsWith("independante")).toBe(true);
});

test("an unrelated passage gives nothing", () => {
  expect(findPassageRanges("Le noyau gère les interruptions matérielles.", ["la pagination a la demande"])).toEqual([]);
});

test("passages are wrapped in marks across formatting runs and blocks", () => {
  document.body.innerHTML =
    "<h1>Threads</h1><p>Un thread <b>par</b>tage la mémoire</p><ul><li>du processus.</li></ul><p>Autre chose.</p>";
  const marks = highlightPassages(document.body, ["un thread partage la memoire du processus"]);
  expect(marks.length).toBeGreaterThan(1);
  expect(marked(document.body)).toBe("Un thread |par|tage la mémoire|du processus");
  expect(document.body.textContent).toBe("ThreadsUn thread partage la mémoiredu processus.Autre chose.");
});

test("no excerpt or no match leaves the page untouched", () => {
  document.body.innerHTML = "<p>Le noyau gère les interruptions.</p>";
  expect(highlightPassages(document.body, [])).toEqual([]);
  expect(highlightPassages(document.body, ["la pagination a la demande des pages"])).toEqual([]);
  expect(document.body.innerHTML).toBe("<p>Le noyau gère les interruptions.</p>");
});

test("highlighting twice gives the same marks, and they can be removed", () => {
  document.body.innerHTML = "<p>Un thread <b>par</b>tage la mémoire du processus.</p>";
  highlightPassages(document.body, ["thread partage la memoire"]);
  const once = document.body.innerHTML;
  highlightPassages(document.body, ["thread partage la memoire"]);
  expect(document.body.innerHTML).toBe(once);
  clearHighlights(document.body);
  expect(document.body.innerHTML).toBe("<p>Un thread <b>par</b>tage la mémoire du processus.</p>");
});
