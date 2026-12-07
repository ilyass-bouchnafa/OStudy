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
  const h = { onSend: jest.fn(), onModeChange: jest.fn(), onClear: jest.fn(), onChooseDocuments: jest.fn(), onImportHere: jest.fn() };
  act(() => root.render(<InputBar mode="rag" fileCount={3} {...h} {...props} />));
  click(container.querySelector(".icon-btn"));
  return h;
};

test("+ chooses the documents of the conversation; syncing is in DOCUMENTS", () => {
  const h = render({});
  expect(menuItem("Sync")).toBeUndefined();
  click(menuItem("Choose from my documents"));
  expect(h.onChooseDocuments).toHaveBeenCalled();
});

test("files imported here are sent to be used in this conversation", () => {
  const h = render({});
  const input = container.querySelector("input[type=file]");
  const chosen = [new File(["x"], "a.pdf"), new File(["y"], "b.pdf")];
  Object.defineProperty(input, "files", { value: chosen, configurable: true });
  act(() => input.dispatchEvent(new Event("change", { bubbles: true })));
  expect(h.onImportHere).toHaveBeenCalledWith(chosen);
  expect(menuItem("Import and use here")).toBeUndefined();      // the menu closed
});

test("in Direct mode the documents cannot be chosen", () => {
  render({ mode: "direct" });
  expect(menuItem("Choose from my documents").disabled).toBe(true);
});
