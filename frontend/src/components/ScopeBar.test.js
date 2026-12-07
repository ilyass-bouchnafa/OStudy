import React, { act } from "react";
import { createRoot } from "react-dom/client";
import ScopeBar from "./ScopeBar";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const files = [
  { drive_id: "ia1", name: "Intro.pdf", path: "S1/IA/Intro.pdf", status: "indexed" },
  { drive_id: "ia2", name: "Recherche.pdf", path: "S1/IA/Recherche.pdf", status: "indexed" },
  { drive_id: "bd1", name: "SQL.pdf", path: "S1/BD/SQL.pdf", status: "indexed" },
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

const render = (props) => act(() => root.render(<ScopeBar files={files} mode="rag" onChange={() => {}} {...props} />));
const click = (el) => act(() => el.dispatchEvent(new MouseEvent("click", { bubbles: true })));
const button = (text) => [...container.querySelectorAll("button")].find(b => b.textContent.includes(text));

test("without a choice the conversation searches all documents", () => {
  render({ view: { items: [], file_count: 3, searched_all: true } });
  expect(container.textContent).toContain("Searching inAll documents");
});

test("chosen documents are shown, and one can be removed", () => {
  const onChange = jest.fn();
  render({ onChange, view: { searched_all: false, file_count: 3, items: [
    { type: "folder", id: "S1/IA", name: "IA", status: "ready", file_count: 2 },
    { type: "file", id: "bd1", name: "SQL.pdf", status: "ready", file_count: 1 }] } });
  expect([...container.querySelectorAll(".sb-chip-name")].map(c => c.textContent)).toEqual(["IA", "SQL.pdf"]);
  expect(container.textContent).toContain("3 documents");
  click(container.querySelector(".sb-chip-x"));
  expect(onChange).toHaveBeenCalledWith([{ type: "file", id: "bd1" }]);
});

test("choosing a folder in the picker saves it, and covers its files", () => {
  const onChange = jest.fn();
  render({ onChange, view: { items: [], file_count: 3, searched_all: true } });
  click(button("All documents"));
  const row = (name) => [...container.querySelectorAll(".sp-row")].find(r => r.textContent.startsWith(name));
  click(row("IA").querySelector("input"));
  expect(row("Intro.pdf").querySelector("input").disabled).toBe(true);
  expect(row("Intro.pdf").querySelector("input").checked).toBe(true);
  click(button("Search only these (1)"));
  expect(onChange).toHaveBeenCalledWith([{ type: "folder", id: "S1/IA" }]);
});

test("in Direct mode the scope cannot be changed", () => {
  render({ mode: "direct", view: { items: [], file_count: 3, searched_all: true } });
  expect(button("All documents").disabled).toBe(true);
});

test("the picker can be opened from the conversation's + menu", () => {
  const onPickingChange = jest.fn();
  render({ picking: true, onPickingChange, view: { items: [], file_count: 3, searched_all: true } });
  expect(container.querySelector(".sp-panel")).not.toBeNull();
  click(button("Cancel"));
  expect(onPickingChange).toHaveBeenCalledWith(false);
});
