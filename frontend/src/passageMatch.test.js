import { passageMatches } from "./passageMatch";

const PASSAGE = "Le filtre médian remplace chaque pixel par la médiane des valeurs de son voisinage. "
  + "Il élimine le bruit impulsionnel sans flouter les contours.";

test("items of the cited passage are highlighted, the rest of the page is not", () => {
  const items = [
    "Chapitre 3 — Filtrage",                                   // titre : hors passage
    "Le filtre médian remplace chaque pixel",                   // dans le passage
    "par la ",                                                  // court, entre deux items du passage
    "médiane des valeurs de son voisinage.",
    "Il élimine le bruit impul-",                               // coupé par une césure : toujours dans le passage
    "sionnel sans flouter les contours.",
    "Exercice 2 : appliquer le filtre moyenneur",              // hors passage
  ];
  expect(passageMatches(items, [PASSAGE])).toEqual([false, true, true, true, true, true, false]);
});

test("accents, case and spacing do not matter", () => {
  expect(passageMatches(["LE FILTRE MEDIAN  remplace chaque pixel"], [PASSAGE])).toEqual([true]);
});

test("a short word alone is not highlighted", () => {
  expect(passageMatches(["pixel", "Sommaire"], [PASSAGE])).toEqual([false, false]);
});

test("no passage means nothing to highlight", () => {
  expect(passageMatches(["Le filtre médian remplace chaque pixel"], [])).toEqual([false]);
});

test("several passages of the same page are all highlighted", () => {
  const other = "Le filtre moyenneur calcule la moyenne des pixels voisins.";
  expect(passageMatches(["Le filtre médian remplace chaque pixel", "calcule la moyenne des pixels voisins"],
    [PASSAGE, other])).toEqual([true, true]);
});
