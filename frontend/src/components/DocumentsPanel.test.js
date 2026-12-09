import React, { act } from "react";
import { createRoot } from "react-dom/client";
import DocumentsPanel from "./DocumentsPanel";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const files = [
  { drive_id: "ia1", name: "Intro.pdf", path: "IA/Intro.pdf", format: "pdf", status: "indexed", n_chunks: 4 },
  { drive_id: "ia2", name: "Recherche.pdf", path: "IA/Recherche.pdf", format: "pdf", status: "indexing", n_chunks: 0 },
  { drive_id: "bd1", name: "SQL.pdf", path: "BD/SQL.pdf", format: "pdf", status: "excluded", n_chunks: 0 },
  { drive_id: "td", name: "TD3.pdf", path: "TD3.pdf", format: "pdf", status: "indexed", n_chunks: 2 },
];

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

const handlers = () => ({
  onImport: jest.fn(), onSync: jest.fn(), onOpen: jest.fn(), onChatAbout: jest.fn(), onExclude: jest.fn(), onRestore: jest.fn(),
});
const render = (props) => act(() => root.render(<DocumentsPanel files={files} {...handlers()} {...props} />));
const click = (el) => act(() => el.dispatchEvent(new MouseEvent("click", { bubbles: true })));
const byTitle = (start) => [...container.querySelectorAll("button")].filter(b => (b.title || "").startsWith(start));
const names = () => [...container.querySelectorAll(".file-name")].map(n => n.textContent);

test("documents are grouped by folder, and a folder can be folded", () => {
  render({});
  expect(names()).toEqual(["IA", "Intro.pdf", "Recherche.pdf", "BD", "SQL.pdf", "TD3.pdf"]);
  click(container.querySelector(".doc-folder-name"));
  expect(names()).toEqual(["IA", "BD", "SQL.pdf", "TD3.pdf"]);
});

test("a document or a folder starts a conversation limited to it", () => {
  const h = handlers();
  render(h);
  const chat = byTitle("Chat about");
  // IA (1 indexed file), Intro.pdf, TD3.pdf; not BD (nothing searchable) nor the file being indexed
  expect(chat.map(b => b.closest(".list-row").querySelector(".file-name").textContent)).toEqual(["IA", "Intro.pdf", "TD3.pdf"]);
  click(chat[0]);
  expect(h.onChatAbout).toHaveBeenCalledWith({ type: "folder", id: "IA", name: "IA" });
  click(chat[1]);
  expect(h.onChatAbout).toHaveBeenLastCalledWith({ type: "file", id: "ia1", name: "Intro.pdf" });
});

test("a document opens, a removed one can be restored", () => {
  const h = handlers();
  render(h);
  click([...container.querySelectorAll(".file-item")].find(b => b.textContent === "Intro.pdf"));
  expect(h.onOpen).toHaveBeenCalledWith(files[0]);
  click(byTitle("Restore")[0]);
  expect(h.onRestore).toHaveBeenCalledWith(files[2]);
});

test("+ adds documents: import several files, sync every source, add a folder", () => {
  const h = { ...handlers(), onAddSource: jest.fn() };
  render(h);
  click(container.querySelector(".doc-add"));
  const items = [...container.querySelectorAll(".doc-menu-item")];
  expect(items.map(i => i.textContent)).toEqual([expect.stringContaining("Import files"), expect.stringContaining("every source"),
                                                 expect.stringContaining("Add a folder")]);
  click(items[2]);
  expect(h.onAddSource).toHaveBeenCalled();
  expect(container.querySelector(".doc-menu")).toBeNull();

  const input = container.querySelector("[data-testid=library-file-input]");
  expect(input.multiple).toBe(true);
  const chosen = [new File(["x"], "a.pdf"), new File(["y"], "b.md")];
  Object.defineProperty(input, "files", { value: chosen, configurable: true });
  act(() => input.dispatchEvent(new Event("change", { bubbles: true })));
  expect(h.onImport).toHaveBeenCalledWith(chosen);

  click(container.querySelector(".doc-add"));
  click([...container.querySelectorAll(".doc-menu-item")][1]);
  expect(h.onSync).toHaveBeenCalled();
});

test("while a sync runs it cannot be started again", () => {
  render({ syncing: true });
  click(container.querySelector(".doc-add"));
  const sync = [...container.querySelectorAll(".doc-menu-item")][1];
  expect(sync.disabled).toBe(true);
  expect(sync.textContent).toContain("Syncing");
});

test("the filter lists matching documents without folders", () => {
  const many = [...files, ...Array.from({ length: 4 }, (_, i) => (
    { drive_id: `x${i}`, name: `Cours${i}.pdf`, path: `Autre/Cours${i}.pdf`, format: "pdf", status: "indexed", n_chunks: 1 }))];
  render({ files: many });
  const input = container.querySelector(".file-search input");
  const setValue = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
  act(() => { setValue.call(input, "sql"); input.dispatchEvent(new Event("input", { bubbles: true })); });
  expect(names()).toEqual(["SQL.pdf"]);
});

test("a document is marked as a past exam, or not, from its exam settings, closed by default", () => {
  const onMarkExam = jest.fn();
  const withExam = files.map(f => (f.drive_id === "td" ? { ...f, exam: true, exam_for: null } : f));
  render({ files: withExam, onMarkExam, onExamCourse: () => {} });
  const row = (name) => [...container.querySelectorAll(".list-row")].find(r => r.textContent.includes(name));
  expect(row("TD3.pdf").querySelector(".file-exam").textContent).toBe("Exam");
  expect(row("TD3.pdf").querySelector(".file-exam--unlinked")).not.toBeNull();     // no course yet
  expect(container.querySelector(".exs")).toBeNull();                              // nothing open
  click(row("TD3.pdf").querySelector("[title='Past exam settings']"));
  click(container.querySelector(".exs [role=switch]"));
  expect(onMarkExam).toHaveBeenLastCalledWith(expect.objectContaining({ drive_id: "td" }), false);
  click(row("TD3.pdf").querySelector("[title='Past exam settings']"));             // closes it
  expect(container.querySelector(".exs")).toBeNull();
  expect(byTitle("Past exam settings")).toHaveLength(files.filter(f => f.status === "indexed").length);  // indexed only
});

test("the folder of an added source shows where it comes from", () => {
  render({ files: [
    ...files,
    { drive_id: "local-1", name: "tcp.txt", path: "Cours S2/tcp.txt", format: "txt", status: "indexed", n_chunks: 1,
      source_id: "local-ab12" },
    { drive_id: "x1", name: "TP.pdf", path: "Big Data/TP.pdf", format: "pdf", status: "indexed", n_chunks: 1,
      source_id: "drive-cd34" },
  ] });
  const icon = (name) => [...container.querySelectorAll(".doc-folder-name")]
    .find(b => b.textContent.startsWith(name)).querySelector("svg:nth-of-type(2)").getAttribute("class");
  expect(icon("Cours S2")).toContain("lucide-hard-drive");
  expect(icon("Big Data")).toContain("lucide-cloud");
  expect(icon("IA")).toContain("lucide-folder");
});
