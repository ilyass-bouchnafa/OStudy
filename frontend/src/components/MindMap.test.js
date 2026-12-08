import React, { act } from "react";
import { createRoot } from "react-dom/client";
import MindMap from "./MindMap";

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

const src = (page) => ({ file: "Cours.pdf", page, drive_id: "c", format: "pdf" });
const MAP = { title: "Oracle", branches: [
  { label: "Séquence", source: src(5), children: [
    { label: "Numéros uniques", source: src(5), children: [{ label: "Clé primaire", source: src(6), children: [] }] },
  ] },
  { label: "Trigger", source: src(8), children: [] },
] };
const render = () => act(() => root.render(<MindMap map={MAP} renderSource={(s) => <span className="chip">p. {s.page}</span>} />));
const labels = () => [...container.querySelectorAll(".mm-label")].map(l => l.textContent);

test("one card per main notion, every node with its page", () => {
  render();
  expect(container.querySelector(".mm-title").textContent).toContain("Oracle");
  expect(container.querySelectorAll(".mm-branch")).toHaveLength(2);
  expect(labels()).toEqual(["Séquence", "Numéros uniques", "Clé primaire", "Trigger"]);
  expect([...container.querySelectorAll(".chip")].map(c => c.textContent)).toEqual(["p. 5", "p. 5", "p. 6", "p. 8"]);
});

test("parts open and close, one by one or all at once", () => {
  render();
  act(() => container.querySelector("[title='Hide its parts']").click());
  expect(labels()).toEqual(["Séquence", "Trigger"]);
  act(() => [...container.querySelectorAll("button")].find(b => b.textContent === "Open all").click());
  expect(labels()).toHaveLength(4);
  act(() => [...container.querySelectorAll("button")].find(b => b.textContent === "Close all").click());
  expect(labels()).toEqual(["Séquence", "Trigger"]);
});
