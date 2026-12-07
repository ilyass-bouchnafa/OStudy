import React, { act } from "react";
import { createRoot } from "react-dom/client";
import InputBar from "./InputBar";

jest.mock("../api", () => ({ api: { transcribe: jest.fn() } }));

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
