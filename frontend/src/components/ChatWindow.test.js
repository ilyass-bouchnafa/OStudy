import { suggestionsFrom } from "./ChatWindow";

jest.mock("react-markdown", () => ({ children }) => children);
jest.mock("remark-gfm", () => () => {});

const course = (name) => ({ name, status: "indexed" });

test("a conversation about one course suggests several questions on it", () => {
  const cards = suggestionsFrom([course("Chap3_Les processus_Partie I_Pr_X.pdf")], true);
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

test("the chapter number leaves the title whole, not a lone \"Ch\"", () => {
  const cards = suggestionsFrom([course("Operating Systems - Ch. 5.pdf")], true);
  expect(cards[0].title).toBe("Operating Systems");
});

describe("the quick-reply buttons", () => {
  const React = require("react");
  const { act } = React;
  const { createRoot } = require("react-dom/client");
  const ChatWindow = require("./ChatWindow").default;
  globalThis.IS_REACT_ACT_ENVIRONMENT = true;

  test("go under the last answer only", () => {
    Element.prototype.scrollIntoView = () => {};
    const container = document.createElement("div");
    document.body.appendChild(container);
    const root = createRoot(container);
    const answer = (id) => ({ id, role: "assistant", mode: "tutor", content: "", tutor_state: { language: "fr" },
                              segments: [{ kind: "course", text: "Réponse" }] });
    const messages = [{ id: "q1", role: "user", content: "Q1" }, answer("a1"),
                      { id: "q2", role: "user", content: "Q2" }, answer("a2")];
    act(() => root.render(<ChatWindow messages={messages} files={[]} onMove={jest.fn()} />));
    const rows = [...container.querySelectorAll(".msg-row--ai")];
    expect(rows.map(r => r.querySelectorAll(".move-btn").length)).toEqual([0, 3]);
    act(() => root.unmount());
    container.remove();
  });
});
