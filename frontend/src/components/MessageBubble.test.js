import React, { act } from "react";
import { createRoot } from "react-dom/client";
import MessageBubble, { withCitationMarkers } from "./MessageBubble";
import { ViewerContext } from "../viewerContext";

jest.mock("react-markdown", () => ({ children }) => <div className="md-stub">{children}</div>);
jest.mock("remark-gfm", () => () => {});

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let container;
let root;
beforeEach(() => {
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(() => {
  act(() => root.unmount());
  container.remove();
});

const refusal = {
  id: "a1", role: "assistant", mode: "rag", refused: true, question: "les algorithmes de parcours ?",
  content: "Je ne trouve pas cette information dans les documents choisis pour cette conversation.",
  scope: { items: [{ type: "folder", id: "IA", name: "IA" }], file_count: 4, searched_all: false },
  suggestions: [{ title: "Stratégies d'exploration non informées", file: "IA_Exploration.pdf", drive_id: "d1",
                  page: 18, format: "pdf", excerpt: "Stratégies d'exploration..." }],
};

test("a close refusal shows the closest passages, which open in the viewer", () => {
  const openViewer = jest.fn();
  const onSearchAll = jest.fn();
  act(() => root.render(
    <ViewerContext.Provider value={openViewer}>
      <MessageBubble message={refusal} onSearchAll={onSearchAll} onAskDirect={() => {}} />
    </ViewerContext.Provider>));

  const item = container.querySelector(".near-item");
  expect(item.textContent).toContain("Stratégies d'exploration non informées");
  expect(item.textContent).toContain("IA_Exploration · p. 18");
  act(() => item.dispatchEvent(new MouseEvent("click", { bubbles: true })));
  expect(openViewer).toHaveBeenCalledWith(expect.objectContaining({ page: 18, excerpts: ["Stratégies d'exploration..."] }));

  const searchAll = [...container.querySelectorAll("button")].find(b => b.textContent.includes("Search all my documents"));
  act(() => searchAll.dispatchEvent(new MouseEvent("click", { bubbles: true })));
  expect(onSearchAll).toHaveBeenCalledWith(refusal);
  expect(container.querySelector(".msg-badge--scope").textContent).toContain("4 documents");
});

test("a refusal without close passages shows none", () => {
  act(() => root.render(<MessageBubble message={{ ...refusal, suggestions: [], scope: null }} />));
  expect(container.querySelector(".near")).toBeNull();
  expect(container.textContent).not.toContain("Search all my documents");
});

test("a source read by OCR says so, and opens in the viewer", () => {
  const openViewer = jest.fn();
  const source = { file: "Cours Final.pdf", drive_id: "cf1", page: 5, format: "pdf", excerpt: "SEQUENCE", ocr: true };
  const answer = { id: "a2", role: "assistant", mode: "rag", content: "Une séquence génère des numéros uniques.",
                   sources: [source, { ...source, page: 2, ocr: false }] };
  act(() => root.render(
    <ViewerContext.Provider value={openViewer}><MessageBubble message={answer} /></ViewerContext.Provider>));
  act(() => container.querySelector(".sources-toggle").dispatchEvent(new MouseEvent("click", { bubbles: true })));
  const chips = [...container.querySelectorAll(".source-chip")];
  expect(chips.map(c => Boolean(c.querySelector(".source-ocr")))).toEqual([true, false]);
  act(() => chips[0].dispatchEvent(new MouseEvent("click", { bubbles: true })));
  expect(openViewer).toHaveBeenCalledWith(expect.objectContaining({ ocr: true, page: 5 }));
});

describe("rating an answer", () => {
  const answer = { id: "a2", dbId: 42, role: "assistant", mode: "rag", content: "Une séquence génère des numéros.", sources: [] };
  const render = (message, onRate) => act(() => root.render(<MessageBubble message={message} onRate={onRate} />));
  const thumb = (title) => container.querySelector(`button[title="${title}"]`);

  it("sends a thumbs up, and a second click removes it", () => {
    const onRate = jest.fn();
    render(answer, onRate);
    act(() => thumb("Good answer").click());
    expect(onRate).toHaveBeenCalledWith(answer, "up", null);
    render({ ...answer, feedback: { rating: "up", comment: null } }, onRate);
    act(() => thumb("Remove your rating").click());
    expect(onRate).toHaveBeenLastCalledWith(expect.objectContaining({ id: "a2" }), null, null);
  });

  it("asks for an optional comment after a thumbs down", () => {
    const onRate = jest.fn();
    render(answer, onRate);
    act(() => thumb("Bad answer").click());
    expect(onRate).toHaveBeenCalledWith(answer, "down", "");
    const box = container.querySelector(".rate-text");
    expect(box).not.toBeNull();
    const setValue = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set;
    act(() => { setValue.call(box, "la réponse est page 5"); box.dispatchEvent(new Event("input", { bubbles: true })); });
    act(() => [...container.querySelectorAll("button")].find(b => b.textContent === "Send").click());
    expect(onRate).toHaveBeenLastCalledWith(answer, "down", "la réponse est page 5");
    expect(container.querySelector(".rate-text")).toBeNull();
  });

  it("is not offered on a message the server has not saved", () => {
    render({ ...answer, dbId: undefined }, jest.fn());
    expect(thumb("Good answer")).toBeNull();
  });
});

describe("a quiz", () => {
  const source = { file: "Cours Final.pdf", drive_id: "cf1", page: 5, format: "pdf", excerpt: "Une séquence..." };
  const quiz = {
    id: "q1", dbId: 7, role: "assistant", mode: "study", content: "**1. ...**", sources: [source],
    study: {
      kind: "quiz", passages_used: 2, passages_total: 2,
      questions: [
        { question: "À quoi sert une séquence ?", choices: ["Stocker une image", "Générer des numéros"], answer: 1,
          explanation: "Elle génère des numéros uniques.", source },
        { question: "Que stocke un BLOB ?", choices: ["Des binaires", "Des dates"], answer: 0, explanation: "", source },
      ],
    },
  };
  const choice = (text) => [...container.querySelectorAll(".quiz-choice")].find(b => b.textContent.includes(text));

  it("shows the right answer, why, and its page once a choice is picked", () => {
    act(() => root.render(<MessageBubble message={quiz} />));
    expect(container.querySelector(".quiz-feedback")).toBeNull();
    act(() => choice("Stocker une image").click());
    expect(container.querySelector(".quiz-feedback").textContent).toContain("the answer is B");
    expect(container.querySelector(".quiz-feedback .source-page").textContent).toBe("p. 5");
    expect(choice("Générer des numéros").className).toContain("quiz-choice--right");
    act(() => choice("Des binaires").click());
    expect(container.querySelector(".quiz-score").textContent).toContain("Score: 1 / 2");
    expect(container.querySelector(".msg-badge--study").textContent).toBe("Quiz");
  });

  it("says when long documents were only partly read", () => {
    const sheet = { ...quiz, content: "## Oracle", study: { kind: "sheet", passages_used: 15, passages_total: 120, questions: [] } };
    act(() => root.render(<MessageBubble message={sheet} />));
    expect(container.querySelector(".study-coverage").textContent).toContain("15 of 120 passages");
  });
});

const studied = (coverage, extra = {}) => ({
  id: "s1", role: "assistant", mode: "study", content: "**1. Que décrit l'inode ?**", sources: [],
  study: { kind: "summary", topic: null, skill: { id: "summary", name: "Summary" }, coverage, passages_used: 9,
           passages_total: 60, ...extra },
});

test("a long course says which part was read and asks for the next one", () => {
  const onStudy = jest.fn();
  act(() => root.render(<MessageBubble onStudy={onStudy} message={studied(
    { part: 2, parts: 4, pages_read: 15, pages_total: 60, spread: false }, { count: 8 })} />));
  const line = container.querySelector(".study-coverage");
  expect(line.textContent).toContain("Part 2 of 4 · 15 of 60 pages.");
  act(() => line.querySelector(".study-next").click());
  expect(onStudy).toHaveBeenCalledWith({ id: "summary", name: "Summary" }, null, { part: 3, count: 8 });
});

test("the last part says every page has been read, and an exam part says it is spread", () => {
  act(() => root.render(<MessageBubble onStudy={() => {}} message={studied(
    { part: 3, parts: 3, pages_read: 20, pages_total: 60, spread: true })} />));
  const line = container.querySelector(".study-coverage");
  expect(line.textContent).toContain("taken across the whole course");
  expect(line.textContent).toContain("Last part: every page has been read.");
  expect(line.querySelector(".study-next")).toBeNull();
});

test("a quick summary offers the full one; a full one says every page was read", () => {
  const onStudy = jest.fn();
  act(() => root.render(<MessageBubble onStudy={onStudy} message={studied(
    { part: 1, parts: 1, pages_read: 24, pages_total: 114, spread: true, depth: "quick" })} />));
  const line = container.querySelector(".study-coverage");
  expect(line.textContent).toContain("Quick summary from 24 of 114 pages, taken across the whole course.");
  expect(line.textContent).not.toContain("Part");
  act(() => line.querySelector(".study-next").click());
  expect(onStudy).toHaveBeenCalledWith({ id: "summary", name: "Summary" }, null, { depth: "full" });
  act(() => root.render(<MessageBubble onStudy={onStudy} message={studied(
    { part: 1, parts: 1, pages_read: 114, pages_total: 114, spread: false, depth: "full" })} />));
  expect(container.querySelector(".study-coverage").textContent).toBe("Full summary: every page read (114).");
  expect(container.querySelector(".study-next")).toBeNull();
});

test("practice sets say how many pages they use and offer more from other pages", () => {
  const onStudy = jest.fn();
  act(() => root.render(<MessageBubble onStudy={onStudy} message={studied(
    { part: 1, parts: 13, pages_read: 9, pages_total: 114, spread: true }, { kind: "flashcards", count: 12 })} />));
  const line = container.querySelector(".study-coverage");
  expect(line.textContent).toContain("These cards use 9 of 114 pages, taken across the whole course.");
  expect(line.textContent).not.toContain("Part");
  act(() => line.querySelector(".study-next").click());
  expect(onStudy).toHaveBeenCalledWith({ id: "summary", name: "Summary" }, null, { part: 2, count: 12 });
  expect(line.querySelector(".study-next").textContent).toBe("More cards ");
});

test("an answer cut at its length limit says so, once it is complete", () => {
  const cut = { id: "a1", role: "assistant", mode: "direct", content: "Un thread est un fil", truncated: true };
  act(() => root.render(<MessageBubble message={{ ...cut, streaming: true }} />));
  expect(container.textContent).not.toContain("Answer cut short");
  act(() => root.render(<MessageBubble message={cut} />));
  expect(container.querySelector(".msg-notice").textContent).toContain("Answer cut short");
  act(() => root.render(<MessageBubble message={{ ...cut, truncated: false }} />));
  expect(container.querySelector(".msg-notice")).toBeNull();
});

describe("a tutor answer", () => {
  const click = (el) => act(() => el.dispatchEvent(new MouseEvent("click", { bubbles: true })));
  const sources = [{ file: "graphes.pdf", page: 4, drive_id: "d1", chunk_id: "c1" }];
  const answer = (fields) => ({
    id: "t1", role: "assistant", mode: "tutor", question: "c'est quoi un graphe biparti ?", content: "", ...fields,
  });
  const show = (message, props = {}) => act(() => root.render(<MessageBubble message={message} {...props} />));

  test("the verdict comes first, then the course block, then the general one in its own labelled box", () => {
    show(answer({
      verdict: "partial", sources,
      segments: [{ kind: "course", text: "Un graphe biparti… [graphes.pdf, p. 4]" }, { kind: "general", text: "En général, on le colore en deux couleurs." }],
    }));
    const verdict = container.querySelector("[data-testid=verdict]");
    expect(verdict.textContent).toBe("Partly in your course · page 4");
    expect(verdict.className).toContain("verdict--course");
    const parts = [...container.querySelectorAll(".tutor-answer > .md-dir, .tutor-answer > .general-box")];
    expect(parts.map(p => p.className)).toEqual(["md-dir", "general-box"]);
    expect(parts[0].textContent).toContain("Un graphe biparti");
    expect(parts[0].textContent).not.toContain("deux couleurs");
    expect(parts[1].textContent).toContain("General explanation, not in your course");
    expect(parts[1].textContent).toContain("deux couleurs");
  });

  test("outside the course: the general explanation can be taken further in Direct mode", () => {
    const onAskDirect = jest.fn();
    show(answer({ verdict: "not_in_course", segments: [{ kind: "general", text: "Explication générale." }] }), { onAskDirect });
    expect(container.querySelector("[data-testid=verdict]").textContent).toBe("Not in your course");
    expect(container.querySelector("[data-testid=verdict]").className).toContain("verdict--general");
    const deeper = [...container.querySelectorAll(".ask-direct-btn")].find(b => b.textContent.includes("Go deeper"));
    click(deeper);
    expect(onAskDirect).toHaveBeenCalledWith("c'est quoi un graphe biparti ?");
  });

  test("in the course: nothing to take further", () => {
    show(answer({ verdict: "in_course", sources, segments: [{ kind: "course", text: "Cours [graphes.pdf, p. 4]" }] }), { onAskDirect: jest.fn() });
    expect(container.querySelector("[data-testid=verdict]").textContent).toBe("In your course · page 4");
    expect(container.querySelector(".general-box")).toBeNull();
    expect(container.textContent).not.toContain("Go deeper");
  });

  test("not in the chosen documents: explain anyway, or search all of them", () => {
    const onExplainAnyway = jest.fn();
    const onSearchAll = jest.fn();
    const message = answer({
      verdict: "not_in_selection", refused: true, content: "Je ne trouve pas cette information dans les documents choisis pour cette conversation.",
      scope: { searched_all: false, file_count: 1, items: [{ name: "graphes.pdf" }] },
    });
    show(message, { onExplainAnyway, onSearchAll });
    const button = (text) => [...container.querySelectorAll(".ask-direct-btn")].find(b => b.textContent.includes(text));
    click(button("Explain anyway"));
    expect(onExplainAnyway).toHaveBeenCalledWith(message);
    click(button("Search all my documents"));
    expect(onSearchAll).toHaveBeenCalledWith(message);
  });

  test("while it is written, the blocks already show apart", () => {
    show(answer({ streaming: true, segments: [{ kind: "course", text: "Début du cours" }, { kind: "general", text: "Puis général" }] }));
    expect(container.querySelector(".general-box").textContent).toContain("Puis général");
    expect(container.querySelector("[data-testid=verdict]")).toBeNull();
  });
});

describe("a pedagogical move of the tutor", () => {
  const click = (el) => act(() => el.dispatchEvent(new MouseEvent("click", { bubbles: true })));
  const hint = (fields) => ({
    id: "h1", role: "assistant", mode: "tutor", policy: "hint", question: "Code OUI avec d=10.", content: "",
    segments: [{ kind: "general", text: "Décale chaque lettre." }, { kind: "ask", text: "Qu'as-tu déjà essayé ?" }],
    tutor_state: { exercise_id: "e1", rung: 2, attempts: 0, awaiting_answer: true, solved: false }, ...fields,
  });
  const show = (message, props = {}) => act(() => root.render(<MessageBubble message={message} {...props} />));
  const buttons = () => [...container.querySelectorAll(".move-btn")].map(b => b.textContent.trim());

  test("shows the rung, no verdict, and the question to the student as a note apart", () => {
    show(hint());
    expect(container.querySelector("[data-testid=move-line]").textContent).toBe("Hint 2 of 5");
    expect(container.querySelector("[data-testid=verdict]")).toBeNull();
    expect(container.querySelector(".ask-note").textContent).toBe("Qu'as-tu déjà essayé ?");
    expect(container.querySelector(".general-box").textContent).not.toContain("Qu'as-tu");
  });

  test("the last rung is the solution; a checked answer says the attempt or that it is solved", () => {
    show(hint({ tutor_state: { exercise_id: "e1", rung: 5, attempts: 1 } }));
    expect(container.querySelector("[data-testid=move-line]").textContent).toBe("Solution");
    show(hint({ policy: "check", tutor_state: { exercise_id: "e1", rung: 2, attempts: 2, solved: false } }));
    expect(container.querySelector("[data-testid=move-line]").textContent).toBe("Attempt 2");
    show(hint({ policy: "check", tutor_state: { exercise_id: "e1", rung: 2, attempts: 2, solved: true } }));
    expect(container.querySelector("[data-testid=move-line]").textContent).toBe("Exercise solved");
  });

  test("the buttons send the move with its label; next hint only while the exercise is in progress", () => {
    const onMove = jest.fn();
    show(hint(), { onMove });
    expect(buttons()).toEqual(["Simpler", "An example", "Next hint", "Test me"]);
    click([...container.querySelectorAll(".move-btn")][2]);
    expect(onMove).toHaveBeenCalledWith("next_hint", "Next hint");
    show(hint({ tutor_state: { exercise_id: "e1", rung: 2, attempts: 1, solved: true } }), { onMove });
    expect(buttons()).toEqual(["Simpler", "An example", "Test me"]);
    show(hint({ policy: "course", tutor_state: { language: "fr" } }), { onMove });
    expect(buttons()).toEqual(["Simpler", "An example", "Test me"]);
  });

  test("no buttons while the answer is written, or without the handler (not the last answer)", () => {
    show(hint({ streaming: true }), { onMove: jest.fn() });
    expect(buttons()).toEqual([]);
    show(hint());
    expect(buttons()).toEqual([]);
  });
});

describe("the tutor's test me", () => {
  const graded = (questions) => ({
    id: "q1", dbId: 7, role: "assistant", mode: "tutor", policy: "quiz", content: "1. César ?",
    study: { kind: "quiz", graded: true, questions, passages_used: 1, passages_total: 1 },
  });
  const source = { file: "Crypto.pdf", page: 12 };
  const open = { question: "César décale de ?", choices: ["d lettres", "1 lettre"], source };

  test("a choice is sent to the server; the answer shows only once it comes back, with no starting again", async () => {
    let reply;
    const onQuizAnswer = jest.fn(() => new Promise(resolve => { reply = resolve; }));
    const message = graded([open]);
    act(() => root.render(<MessageBubble message={message} onQuizAnswer={onQuizAnswer} />));
    const choices = () => [...container.querySelectorAll(".quiz-choice")];
    act(() => choices()[1].dispatchEvent(new MouseEvent("click", { bubbles: true })));
    expect(onQuizAnswer).toHaveBeenCalledWith(message, 0, 1);
    expect(choices().every(b => b.disabled)).toBe(true);           // sent, waiting for the check
    expect(container.querySelector(".quiz-choice--right")).toBeNull();
    await act(async () => reply());

    const checked = graded([{ ...open, picked: 1, correct: false, answer: 0, explanation: "Page 12." }]);
    act(() => root.render(<MessageBubble message={checked} onQuizAnswer={onQuizAnswer} />));
    expect(container.querySelector(".quiz-choice--right").textContent).toContain("d lettres");
    expect(container.querySelector(".quiz-choice--wrong").textContent).toContain("1 lettre");
    expect(container.textContent).toContain("Page 12.");
    expect(container.textContent).not.toContain("Start again");
  });

  test("a hint is asked before choosing, then stays under the question", async () => {
    const onHint = jest.fn(() => Promise.resolve());
    const button = () => container.querySelector(".hn-btn");
    const message = graded([open]);
    act(() => root.render(<MessageBubble message={message} onQuizAnswer={jest.fn()} onHint={onHint} />));
    await act(async () => button().click());
    expect(onHint).toHaveBeenCalledWith(message, 0);
    act(() => root.render(<MessageBubble message={graded([{ ...open, hints: ["Pense à la clé."] }])} onQuizAnswer={jest.fn()} onHint={onHint} />));
    expect(container.querySelector(".hn").textContent).toContain("Pense à la clé.");
    expect(button()).toBeNull();                                      // one hint for a quiz question
  });
});

test("what the tutor just deduced is announced under its answer, only with its actions", () => {
  const message = { id: "a1", dbId: 3, role: "assistant", mode: "tutor", content: "César décale.",
                    segments: [{ kind: "course", text: "César décale." }], learned: { question: "goal", value: "exam_soon" } };
  act(() => root.render(<MessageBubble message={message} />));
  expect(container.querySelector("[data-testid=learned]")).toBeNull();
  const onLearned = jest.fn(() => ({ onConfirm: jest.fn(), onForget: jest.fn(), onChange: jest.fn() }));
  act(() => root.render(<MessageBubble message={message} onLearned={onLearned} />));
  expect(container.querySelector("[data-testid=learned]").textContent).toContain("Your goal: An exam soon");
  expect(onLearned).toHaveBeenCalledWith({ question: "goal", value: "exam_soon" });
});

test("when the server puts it forward, test me comes first, highlighted, with a word why", () => {
  const message = { id: "a1", dbId: 3, role: "assistant", mode: "tutor", content: "César décale.",
                    segments: [{ kind: "course", text: "César décale." }], suggest_test: true };
  act(() => root.render(<MessageBubble message={message} onMove={() => {}} />));
  const buttons = [...container.querySelectorAll(".move-btn")];
  expect(buttons[0].textContent).toContain("Test me");
  expect(buttons[0].classList.contains("move-btn--suggested")).toBe(true);
  expect(container.querySelector("[data-testid=suggest-test]")).not.toBeNull();
  act(() => root.render(<MessageBubble message={{ ...message, suggest_test: false }} onMove={() => {}} />));
  expect(container.querySelector(".move-btn--suggested")).toBeNull();
  expect([...container.querySelectorAll(".move-btn")][0].textContent).toContain("Simpler");
});

test("the full stop stays with its sentence, the citation badges follow it", () => {
  const pages = [{ file: "A.pdf", page: 1 }, { file: "B.pdf", page: 4 }];
  expect(withCitationMarkers("Threads share memory [A.pdf, Page 1][B.pdf, Page 4].\nNext", pages))
    .toBe("Threads share memory. [1](#source-1)[2](#source-2)\nNext");
  expect(withCitationMarkers("Version [A.pdf, Page 1] 2.0", pages)).toBe("Version [1](#source-1) 2.0");
});
