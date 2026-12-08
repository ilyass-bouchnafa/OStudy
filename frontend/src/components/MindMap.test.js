import React, { act } from "react";
import { createRoot } from "react-dom/client";
import MindMap from "./MindMap";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;
HTMLCanvasElement.prototype.getContext = () => null;      // no canvas in jsdom: label widths are estimated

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

const button = (text) => [...container.querySelectorAll("button")].find(b => b.textContent.includes(text));

test("the subject and its main notions first, each part opens from its node", () => {
  render();
  expect(container.querySelector(".mm-title").textContent).toContain("Oracle");
  expect(labels()).toEqual(["Oracle", "Séquence", "Trigger"]);                   // one level at a time
  expect(container.querySelectorAll(".mm-edges path")).toHaveLength(2);
  const open = container.querySelector("[title='Show its parts']");               // Séquence: 1 part
  expect(open.textContent).toBe("1");
  act(() => open.click());
  expect(labels()).toEqual(["Oracle", "Séquence", "Numéros uniques", "Trigger"]);
  act(() => container.querySelector("[title='Hide its parts']:not(.mm-node--d0 *)").click());
  expect(labels()).toEqual(["Oracle", "Séquence", "Trigger"]);
});

test("open all and close all", () => {
  render();
  act(() => button("Open all").click());
  expect(labels()).toHaveLength(5);
  act(() => button("Close all").click());
  expect(labels()).toEqual(["Oracle", "Séquence", "Trigger"]);
});

test("a click on a notion shows where it is and its page", () => {
  render();
  act(() => button("Open all").click());
  act(() => [...container.querySelectorAll(".mm-label")].find(l => l.textContent === "Clé primaire").click());
  const detail = container.querySelector(".mm-detail");
  expect(detail.textContent).toContain("Oracle › Séquence › Numéros uniques ›");
  expect(detail.querySelector(".chip").textContent).toBe("p. 6");
  expect(container.querySelectorAll(".chip")).toHaveLength(1);                   // no page on every node
});

test("zoom and full screen", () => {
  render();
  act(() => container.querySelector("[title='Zoom in']").click());
  expect(container.querySelector(".mm-zoom").textContent).toBe("120%");
  act(() => container.querySelector("[title='Full screen']").click());
  expect(document.querySelector(".mm--full")).not.toBeNull();                    // above everything, on the page
  act(() => document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" })));
  expect(document.querySelector(".mm--full")).toBeNull();
  expect(container.querySelector(".mm")).not.toBeNull();                          // back in the message
});
