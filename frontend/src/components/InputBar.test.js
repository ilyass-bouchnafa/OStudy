import React, { act } from "react";
import { createRoot } from "react-dom/client";
import InputBar from "./InputBar";
import { api } from "../api";
import { chooseModel, chosenModel } from "./ModelChoice";
import { SETTINGS } from "./settingsFixture";

jest.mock("../api", () => ({ api: { transcribe: jest.fn(), getSettings: jest.fn() } }));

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

const click = (el) => act(() => el.dispatchEvent(new MouseEvent("click", { bubbles: true })));
const menuItem = (text) => [...container.querySelectorAll(".menu-item")].find(b => b.textContent.includes(text));
// An item of the side menu opened from "+" (study tools, mode, model)
const sideItem = (text) => [...container.querySelectorAll(".floating-menu--sub .menu-item")].find(b => b.textContent.includes(text));
const openSide = (label) => click(menuItem(label));
const render = (props) => {
  const h = { onSend: jest.fn(), onModeChange: jest.fn(), onClear: jest.fn(), onImportHere: jest.fn() };
  act(() => root.render(<InputBar mode="rag" fileCount={3} {...h} {...props} />));
  click(container.querySelector(".icon-btn"));
  return h;
};

test("+ only adds files to this conversation: syncing is in DOCUMENTS, choosing in the scope bar", () => {
  render({});
  expect(menuItem("Sync")).toBeUndefined();
  expect(menuItem("Choose")).toBeUndefined();
  expect(menuItem("Add files to this conversation").textContent).toContain("Also kept in your documents");
});

test("files imported here are sent to be used in this conversation", () => {
  const h = render({});
  const input = container.querySelector("input[type=file]");
  const chosen = [new File(["x"], "a.pdf"), new File(["y"], "b.pdf")];
  Object.defineProperty(input, "files", { value: chosen, configurable: true });
  act(() => input.dispatchEvent(new Event("change", { bubbles: true })));
  expect(h.onImportHere).toHaveBeenCalledWith(chosen);
  expect(menuItem("Add files to this conversation")).toBeUndefined();      // the menu closed
});

const type = (text) => {
  const textarea = container.querySelector("textarea");
  const setValue = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set;
  act(() => { setValue.call(textarea, text); textarea.dispatchEvent(new Event("input", { bubbles: true })); });
  return textarea;
};
const pressEnter = (el) => act(() => el.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true })));
const tag = () => container.querySelector("[data-testid=study-tag]");

test("a study tool chosen in + waits in the box for its topic", () => {
  const h = render({ onStudy: jest.fn(), scoped: false });
  openSide("Study tools");
  expect(sideItem("Quiz").disabled).toBe(false);
  click(sideItem("Quiz"));
  expect(tag().textContent).toContain("Quiz");
  const textarea = type("les triggers");
  pressEnter(textarea);
  expect(h.onSend).not.toHaveBeenCalled();
  expect(tag()).toBeNull();
  expect(textarea.value).toBe("");
});

test("with the conversation's documents chosen, no topic is needed", () => {
  const onStudy = jest.fn();
  render({ onStudy, scoped: true });
  openSide("Study tools");
  click(sideItem("Summary"));
  pressEnter(container.querySelector("textarea"));
  expect(onStudy).toHaveBeenCalledWith(expect.objectContaining({ id: "summary" }), null);
});

test("without documents chosen nor a topic, the tool says what it needs", () => {
  const onStudy = jest.fn();
  render({ onStudy, scoped: false });
  openSide("Study tools");
  click(sideItem("Revision sheet"));
  pressEnter(container.querySelector("textarea"));
  expect(onStudy).not.toHaveBeenCalled();
  expect(container.textContent).toContain("Type a topic");
  expect(tag()).not.toBeNull();
});

test("@quiz, @fiche or @résumé typed at the start choose the tool; Backspace removes it", () => {
  const onStudy = jest.fn();
  render({ onStudy, scoped: false });
  const textarea = type("@fiche les séquences");
  expect(tag().textContent).toContain("Revision sheet");
  expect(textarea.value).toBe("les séquences");
  pressEnter(textarea);
  expect(onStudy).toHaveBeenCalledWith(expect.objectContaining({ id: "sheet" }), "les séquences");
  type("@quiz ");
  expect(tag().textContent).toContain("Quiz");
  act(() => textarea.dispatchEvent(new KeyboardEvent("keydown", { key: "Backspace", bubbles: true })));
  expect(tag()).toBeNull();
});

test("an e-mail-like @ inside a question is left alone", () => {
  render({ onStudy: jest.fn() });
  const textarea = type("contact@ensa.ma c'est quoi ?");
  expect(tag()).toBeNull();
  expect(textarea.value).toBe("contact@ensa.ma c'est quoi ?");
});

describe("typing @", () => {
  const options = () => [...container.querySelectorAll("[role=option]")].map(o => o.textContent);
  const key = (el, k) => act(() => el.dispatchEvent(new KeyboardEvent("keydown", { key: k, bubbles: true })));

  test("lists the study tools, filtered as you type, in French or English", () => {
    render({ onStudy: jest.fn() });
    type("@");
    expect(options()).toHaveLength(7);
    type("@cartes");
    expect(options()).toEqual([expect.stringContaining("Flashcards")]);
    type("@r");                                        // revision, summary
    expect(options()).toHaveLength(2);
    expect(options()[0]).toContain("Revision sheet");
    expect(options()[1]).toContain("Summary");
    type("@qcm");
    expect(options()[0]).toContain("Quiz");
    type("@xyz");
    expect(container.querySelector(".mention-list")).toBeNull();
  });

  test("the chosen tool becomes a tag, with the keyboard or the mouse", () => {
    render({ onStudy: jest.fn() });
    const textarea = type("@");
    key(textarea, "ArrowDown");
    key(textarea, "Enter");
    expect(tag().textContent).toContain("Revision sheet");
    expect(textarea.value).toBe("");
    expect(container.querySelector(".mention-list")).toBeNull();

    act(() => container.querySelector(".study-tag-x").click());
    type("@su");
    act(() => container.querySelector("[role=option]").dispatchEvent(new MouseEvent("mousedown", { bubbles: true })));
    expect(tag().textContent).toContain("Summary");
  });

  test("Escape closes the list and keeps the text", () => {
    render({ onStudy: jest.fn() });
    const textarea = type("@");
    key(textarea, "Escape");
    expect(container.querySelector(".mention-list")).toBeNull();
    expect(textarea.value).toBe("@");
  });
});

describe("skills from the library", () => {
  const mine = { id: "my-1", name: "Corrige ma réponse", handle: "corrige-ma-reponse", description: "Compare to the course",
                 renderer: "text", builtin: false, active: true, input_mode: "text", length: "medium", keywords: [] };
  const library = (extra = {}) => [
    { id: "quiz", name: "Quiz", handle: "quiz", builtin: true, active: true, input_mode: "topic", keywords: ["qcm"] },
    { id: "sheet", name: "Revision sheet", handle: "sheet", builtin: true, active: false, input_mode: "topic", keywords: ["fiche"] },
    { ...mine, ...extra },
  ];

  test("only active skills are offered, the user's own under My skills", () => {
    render({ onStudy: jest.fn(), skills: library() });
    type("@");
    const labels = [...container.querySelectorAll(".mention-list .menu-section-label--sub")].map(l => l.textContent);
    expect(labels).toEqual(["Study", "My skills"]);
    const options = [...container.querySelectorAll("[role=option]")].map(o => o.textContent);
    expect(options).toHaveLength(2);
    expect(options[1]).toContain("Corrige ma réponse");
    type("@fiche ");                                 // a removed skill is not called by its word either
    expect(tag()).toBeNull();
  });

  test("a skill working on a text asks for it, even with documents chosen", () => {
    const onStudy = jest.fn();
    render({ onStudy, scoped: true, skills: library() });
    const textarea = type("@corr");
    pressEnter(textarea);
    expect(tag().textContent).toContain("Corrige ma réponse");
    expect(textarea.placeholder).toContain("text to work on");
    pressEnter(textarea);
    expect(onStudy).not.toHaveBeenCalled();
    expect(container.textContent).toContain("Type or paste the text for Corrige ma réponse");
    type("Une séquence sert à trier les lignes.");
    pressEnter(textarea);
    expect(onStudy).toHaveBeenCalledWith(expect.objectContaining({ id: "my-1" }), "Une séquence sert à trier les lignes.");
  });

  test("+ offers to manage the skills", () => {
    const onManageSkills = jest.fn();
    render({ onStudy: jest.fn(), onManageSkills, skills: library() });
    openSide("Study tools");
    click(sideItem("Manage skills"));
    expect(onManageSkills).toHaveBeenCalled();
  });
});

test("Compare asks for the notions, even with documents chosen", () => {
  const onStudy = jest.fn();
  render({ onStudy, scoped: true });
  const textarea = type("@vs ");
  expect(tag().textContent).toContain("Compare");
  expect(textarea.placeholder).toContain("trigger vs procedure");
  pressEnter(textarea);
  expect(onStudy).not.toHaveBeenCalled();
  expect(container.textContent).toContain("Type the notions to compare");
  type("HDFS vs MapReduce");
  pressEnter(textarea);
  expect(onStudy).toHaveBeenCalledWith(expect.objectContaining({ id: "compare" }), "HDFS vs MapReduce");
});

test("in local mode the hint says the answers are written on this computer", () => {
  render({ local: true });
  expect(container.querySelector(".inputbar-local").textContent).toBe("on this computer");
  render({ local: false });
  expect(container.querySelector(".inputbar-local")).toBeNull();
});

describe("the model of the conversation", () => {
  beforeEach(() => api.getSettings.mockResolvedValue(SETTINGS));
  const flush = () => act(() => new Promise(resolve => setTimeout(resolve, 0)));

  test("+ offers Automatic and the models that can answer; one chosen is said in the box", async () => {
    const onModelChange = jest.fn();
    render({ onModelChange });
    expect(menuItem("Model").textContent).toContain("Automatic");
    openSide("Model");
    await flush();
    expect(sideItem("Automatic").textContent).toContain("✓");
    expect(sideItem("Big").textContent).toContain("Cerebras");
    expect(sideItem("Mistral")).toBeUndefined();               // no key: cannot answer
    click(sideItem("Big"));
    expect(onModelChange).toHaveBeenCalledWith({ ref: "cerebras:gpt-oss-120b", name: "Big", provider: "Cerebras" });

    act(() => root.render(<InputBar mode="rag" fileCount={3} onSend={jest.fn()} onModeChange={jest.fn()} onClear={jest.fn()}
                                    onImportHere={jest.fn()} onModelChange={onModelChange}
                                    model={{ ref: "cerebras:gpt-oss-120b", name: "Big", provider: "Cerebras" }} />));
    const tag = container.querySelector(".model-tag");
    expect(tag.textContent).toBe("Big");
    click(tag.querySelector("button"));
    expect(onModelChange).toHaveBeenLastCalledWith(null);
  });

  test("in local mode no model is offered", async () => {
    render({ onModelChange: jest.fn(), local: true });
    await flush();
    expect(menuItem("Model")).toBeUndefined();
  });

  test("the choice is kept per conversation in this browser", () => {
    chooseModel("thread-a", { ref: "groq:openai/gpt-oss-20b", name: "gpt-oss-20b", provider: "Groq" });
    chooseModel("thread-b", null);
    expect(chosenModel("thread-a").ref).toBe("groq:openai/gpt-oss-20b");
    expect(chosenModel("thread-b")).toBe(null);
    chooseModel("thread-a", null);
    expect(chosenModel("thread-a")).toBe(null);
  });
});

describe("the answer mode", () => {
  const pill = () => container.querySelector(".mode-pill");
  const open = (props) => {
    const h = { onSend: jest.fn(), onModeChange: jest.fn(), onClear: jest.fn(), onImportHere: jest.fn() };
    act(() => root.render(<InputBar mode="tutor" fileCount={3} {...h} {...props} />));
    click(pill());
    return h;
  };
  const choice = (text) => [...container.querySelectorAll(".mode-menu .menu-item")].find(b => b.textContent.startsWith(text));

  test("three modes, each saying where its answers come from; the current one is checked", () => {
    open({});
    expect(pill().textContent).toContain("Tutor");
    const items = [...container.querySelectorAll(".mode-menu [role=menuitemradio]")];
    expect(items.map(b => b.textContent.replace("✓", ""))).toEqual([
      "TutorYour course first, then a short general explanation, kept apart",
      "Course onlyOnly what your documents say, with the page cited",
      "DirectGeneral knowledge, no documents",
    ]);
    expect(items.map(b => b.getAttribute("aria-checked"))).toEqual(["true", "false", "false"]);
  });

  test("choosing a mode changes it and closes the list", () => {
    const h = open({});
    click(choice("Course only"));
    expect(h.onModeChange).toHaveBeenCalledWith("rag");
    expect(container.querySelector(".mode-menu")).toBeNull();
  });

  test("the hint under the bar follows the mode", () => {
    const hint = () => container.querySelector(".inputbar-hint").textContent;
    open({});
    expect(hint()).toContain("Your course first (3 documents, with the page), then a general explanation if needed, kept apart");
    act(() => root.render(<InputBar mode="rag" fileCount={3} onSend={jest.fn()} onModeChange={jest.fn()} onClear={jest.fn()} />));
    expect(hint()).toContain("Answers from 3 documents, with the page cited");
    act(() => root.render(<InputBar mode="direct" fileCount={3} onSend={jest.fn()} onModeChange={jest.fn()} onClear={jest.fn()} />));
    expect(hint()).toContain("Direct mode: no documents, no sources");
  });
});

describe("is this in my course?", () => {
  const type = (text) => {
    const box = container.querySelector("textarea");
    const setValue = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value").set;
    act(() => { setValue.call(box, text); box.dispatchEvent(new Event("input", { bubbles: true })); });
  };
  const send = () => act(() => container.querySelector("textarea").dispatchEvent(
    new KeyboardEvent("keydown", { key: "Enter", bubbles: true })));

  test("in the + menu of the tutor: the next question asks for a yes or no with the pages, once", () => {
    const h = render({ mode: "tutor" });
    click(menuItem("Is this in my course?"));
    expect(container.querySelector("[data-testid=lookup-tag]").textContent).toContain("Is this in my course?");
    expect(container.querySelector("textarea").placeholder).toBe("The question to look for in your course");
    type("Le chiffre de César ?");
    send();
    expect(h.onSend).toHaveBeenCalledWith("Le chiffre de César ?", null, { inCourse: true });
    expect(container.querySelector("[data-testid=lookup-tag]")).toBeNull();
    type("Et Vigenère ?");
    send();
    expect(h.onSend).toHaveBeenLastCalledWith("Et Vigenère ?");
  });

  test("only in tutor mode", () => {
    render({ mode: "rag" });
    expect(menuItem("Is this in my course?")).toBeUndefined();
  });
});


describe("the side menus of +", () => {
  const main = () => [...container.querySelectorAll(".floating-menu--main > .menu-item")].map(b => b.textContent);
  const key = (el, k) => act(() => el.dispatchEvent(new KeyboardEvent("keydown", { key: k, bubbles: true })));

  test("the menu stays short: the tools, the mode and the model each open their own menu", () => {
    render({ onStudy: jest.fn(), onModelChange: jest.fn(), mode: "tutor" });
    expect(main()).toEqual([
      "Add files to this conversationAlso kept in your documents",
      "Is this in my course?Yes or no, with the pages",
      "Study toolsQuiz, revision sheet, flashcards…",
      "ModeTutor",
      "ModelAutomatic",
      "Clear conversation",
    ]);
    expect(container.querySelector(".floating-menu--sub")).toBeNull();
    expect(sideItem("Quiz")).toBeUndefined();
    openSide("Study tools");
    expect(menuItem("Study tools").getAttribute("aria-expanded")).toBe("true");
    expect(sideItem("Quiz")).toBeDefined();
    openSide("Mode");                                           // another row: its menu replaces the first one
    expect(sideItem("Quiz")).toBeUndefined();
    expect(sideItem("Course only")).toBeDefined();
  });

  test("a mode chosen in its side menu changes it and closes everything", () => {
    const h = render({ mode: "tutor" });
    openSide("Mode");
    click(sideItem("Course only"));
    expect(h.onModeChange).toHaveBeenCalledWith("rag");
    expect(container.querySelector(".floating-menu")).toBeNull();
  });

  test("the chosen tool is said on its row", () => {
    render({ onStudy: jest.fn() });
    openSide("Study tools");
    click(sideItem("Quiz"));
    click(container.querySelector(".icon-btn"));
    expect(menuItem("Study tools").textContent).toContain("Quiz");
  });

  test("from the keyboard: arrows move, right opens a side menu on its first item, Escape comes back", () => {
    render({ onStudy: jest.fn() });
    const rows = () => [...container.querySelectorAll(".floating-menu--main > .menu-item")];
    act(() => rows()[0].focus());
    key(rows()[0], "ArrowDown");
    expect(document.activeElement.textContent).toContain("Study tools");
    key(document.activeElement, "ArrowRight");
    expect(container.querySelector(".floating-menu--sub").contains(document.activeElement)).toBe(true);
    key(document.activeElement, "Escape");
    expect(container.querySelector(".floating-menu--sub")).toBeNull();
    expect(document.activeElement.textContent).toContain("Study tools");
    key(document.activeElement, "Escape");
    expect(container.querySelector(".floating-menu")).toBeNull();
  });
});
