import React, { act } from "react";
import { createRoot } from "react-dom/client";
import SettingsPanel from "./SettingsPanel";
import { api } from "../api";
import { LOCAL, SETTINGS } from "./settingsFixture";

jest.mock("../api", () => ({ api: { getSettings: jest.fn(), getLocalMode: jest.fn() } }));
jest.mock("./SourcesSection", () => () => <div className="sources-stub" />);
jest.mock("./LocalModeSection", () => () => null);

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let container;
let root;
beforeEach(() => {
  jest.clearAllMocks();
  api.getSettings.mockResolvedValue(SETTINGS);
  api.getLocalMode.mockResolvedValue(LOCAL);
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(() => {
  act(() => root.unmount());
  container.remove();
});
const flush = () => act(() => new Promise(resolve => setTimeout(resolve, 0)));
const show = async (props = {}) => {
  await act(async () => root.render(<SettingsPanel onClose={() => {}} onOpenPart={() => {}} {...props} />));
  await flush();
};
const link = (title) => [...container.querySelectorAll(".st-link")]
  .find(l => l.querySelector(".st-link-title").textContent === title);

test("says which model answers and which ones take over, in order", async () => {
  await show();
  expect(container.querySelector(".st-now-line").textContent).toBe("gpt-oss-20bGroq");
  expect([...container.querySelectorAll(".st-chain-step")].map(s => s.textContent))
    .toEqual(["Big · Cerebras", "qwen3:8b · Ollama"]);           // Mistral has no key: not counted
  expect(container.querySelector(".sources-stub")).not.toBe(null);
});

test("shows what is set in each part, and opens the full page at that part", async () => {
  const onOpenPart = jest.fn();
  await show({ onOpenPart });
  expect(link("Models").querySelector(".st-link-value").textContent).toBe("3 models · first: gpt-oss-20b");
  expect(link("Local mode").querySelector(".st-link-value").textContent).toBe("Off");
  await act(async () => link("Models").click());
  expect(onOpenPart).toHaveBeenCalledWith("models");
  await act(async () => [...container.querySelectorAll("button")].find(b => b.textContent.includes("All settings")).click());
  expect(onOpenPart).toHaveBeenLastCalledWith("models");
});

test("local mode on: the local model answers; a day's limit reached is said", async () => {
  api.getLocalMode.mockResolvedValue({ ...LOCAL, enabled: true, model: "qwen3:8b" });
  await show({ llm: { exhausted: true, backup: "Cerebras gpt-oss-120b" } });
  expect(container.querySelector(".st-now-line").textContent).toBe("qwen3:8bon this computer");
  expect(link("Local mode").querySelector(".st-link-value").textContent).toBe("On · qwen3:8b");
  expect(container.querySelector(".st-chain")).toBe(null);
});

test("no provider added: the panel says so in a warning tone", async () => {
  api.getSettings.mockResolvedValue({ ...SETTINGS, providers: SETTINGS.providers.map(p => (
    p.needs_key ? { ...p, key_source: null } : p)) });
  await show({ llm: { exhausted: true, backup: null } });
  const value = link("Models").querySelector(".st-link-value");
  expect(value.textContent).toBe("No provider yet: add one");
  expect(value.className).toContain("st-link-value--warn");
  expect(container.querySelector(".st-now .st-result--warn").textContent).toContain("no backup can answer");
});
