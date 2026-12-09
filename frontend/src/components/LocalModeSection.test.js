import React, { act } from "react";
import { createRoot } from "react-dom/client";
import LocalModeSection from "./LocalModeSection";
import { api } from "../api";

jest.mock("../api", () => ({ api: { getLocalMode: jest.fn(), setLocalMode: jest.fn(), pullLocalModel: jest.fn() } }));

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const RECOMMENDED = [
  { model: "qwen3:8b", size_gb: 5.2, note: "Good in French and English." },
  { model: "llama3.1:8b", size_gb: 4.9, note: "Fast." },
];
const OFF = {
  enabled: false, model: null, served: null, context_tokens: 16384, pull: null, recommended: RECOMMENDED,
  ollama: { running: true, version: "0.30.10", models: [{ model: "qwen3:8b", size_gb: 5.2 }, { model: "nomic-embed-text:latest", size_gb: 0.3 }] },
};

let container;
let root;
beforeEach(() => {
  jest.clearAllMocks();
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(() => {
  act(() => root.unmount());
  container.remove();
});
const flush = () => act(() => new Promise(resolve => setTimeout(resolve, 0)));
const show = async (props = {}) => { await act(async () => root.render(<LocalModeSection {...props} />)); await flush(); };
const click = async (el) => { await act(async () => el.dispatchEvent(new MouseEvent("click", { bubbles: true }))); await flush(); };
const button = (start) => [...container.querySelectorAll("button")].find(b => b.textContent.trim().startsWith(start));
const models = () => [...container.querySelectorAll(".lm-model-name")].map(n => n.firstChild.textContent.trim());

test("installed models can be chosen, the others downloaded; one click turns it on", async () => {
  api.getLocalMode.mockResolvedValue(OFF);
  api.setLocalMode.mockResolvedValue({ ...OFF, enabled: true, model: "qwen3:8b", served: "ostudy-qwen3-8b" });
  const onChanged = jest.fn();
  await show({ onChanged });
  expect(models()).toEqual(["qwen3:8b", "llama3.1:8b"]);                 // the embedding model is not an answer model
  expect(button("Download")).toBeTruthy();
  await click(button("Use qwen3:8b"));
  expect(api.setLocalMode).toHaveBeenCalledWith(true, "qwen3:8b");
  expect(onChanged).toHaveBeenCalled();
  expect(container.textContent).toContain("every answer is written by qwen3:8b on this computer");
  expect(button("Turn off")).toBeTruthy();
});

test("without Ollama it says how to get it", async () => {
  api.getLocalMode.mockResolvedValue({ ...OFF, ollama: { running: false, version: null, models: [] } });
  await show();
  expect(container.querySelector(".lm-state--off").textContent).toContain("Ollama is not running");
  expect(container.querySelector(".lm-state--off a").getAttribute("href")).toBe("https://ollama.com/download");
  expect(button("Use")).toBeUndefined();
});

test("a download shows its progress, then the model can be used", async () => {
  api.getLocalMode.mockResolvedValue(OFF);
  api.pullLocalModel.mockResolvedValue({ ...OFF, pull: { model: "llama3.1:8b", status: "downloading", completed: 40, total: 100, error: null, done: false } });
  await show();
  await click(button("Download"));
  expect(api.pullLocalModel).toHaveBeenCalledWith("llama3.1:8b");
  const bar = container.querySelector(".lm-pull [role=progressbar]");
  expect(bar.getAttribute("aria-valuenow")).toBe("40");
  expect(container.querySelector(".lm-pull").textContent).toBe("40%");
});

test("a refusal from the server is said", async () => {
  api.getLocalMode.mockResolvedValue(OFF);
  api.setLocalMode.mockRejectedValue(new Error("Ollama could not prepare qwen3:8b. Check that Ollama is up to date."));
  await show();
  await click(button("Use qwen3:8b"));
  expect(container.textContent).toContain("Ollama could not prepare qwen3:8b");
});
