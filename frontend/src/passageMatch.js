// Lower case, no accents, words separated by single spaces
const normalize = (text) => text
  .normalize("NFD").replace(/[\u0300-\u036f]/g, "")
  .toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();

// Which text items of the page belong to the cited passage. The PDF text and
// the indexed text differ slightly (hyphenation, ligatures, cleaned spaces),
// so items are matched one by one: a long item found in the passage is kept,
// a short one only between two kept items.
export function passageMatches(items, excerpts) {
  const passages = excerpts.map(normalize).filter(Boolean);
  if (!passages.length) return items.map(() => false);
  const inPassage = (s) => passages.some(p => p.includes(s));
  const norm = items.map(normalize);
  const hit = norm.map(s => s.length >= 12 && inPassage(s));
  const near = (i, d) => { for (let j = i + d; j >= 0 && j < norm.length; j += d) { if (norm[j]) return hit[j]; } return false; };
  return norm.map((s, i) => hit[i] || (s.length > 0 && s.length < 12 && near(i, -1) && near(i, 1) && inPassage(s)));
}
