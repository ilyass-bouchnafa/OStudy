import { suggestionsFrom } from "./ChatWindow";

jest.mock("react-markdown", () => ({ children }) => children);
jest.mock("remark-gfm", () => () => {});

const course = (name) => ({ name, status: "indexed" });

test("a conversation about one course suggests several questions on it", () => {
  const cards = suggestionsFrom([course("Chap3_Les processus_Partie I_Pr_Ouatik.pdf")], true);
  expect(cards).toHaveLength(4);
  expect(new Set(cards.map(c => c.title))).toEqual(new Set(["Les processus Partie I"]));
  expect(new Set(cards.map(c => c.text)).size).toBe(4);
});

test("documents whose names say nothing get questions about their content, not other courses", () => {
  const cards = suggestionsFrom([course("Chap4.pdf")], true);
  expect(cards.map(c => c.text)).toContain("What are the main ideas of these documents?");
  expect(cards.map(c => c.text)).not.toContain("What is an operating system?");
  expect(suggestionsFrom([course("Chap4.pdf")], false).map(c => c.text)).toContain("What is an operating system?");
});
