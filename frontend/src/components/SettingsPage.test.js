import React, { act } from "react";
import { createRoot } from "react-dom/client";
import SettingsPage, { partOf } from "./SettingsPage";
import { api } from "../api";
import { SETTINGS } from "./settingsFixture";

jest.mock("../api", () => ({
  api: { getSettings: jest.fn(), saveModels: jest.fn(), saveFallback: jest.fn(), getUsage: jest.fn(), saveKey: jest.fn(),
         testKey: jest.fn(), deleteKey: jest.fn() },
}));
jest.mock("./SourcesSection", () => () => null);
jest.mock("./LocalModeSection", () => () => null);

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let container;
let root;
beforeEach(() => {
  jest.clearAllMocks();
  api.getSettings.mockResolvedValue(SETTINGS);
  api.getUsage.mockResolvedValue({ days: [], rate_limits: [] });
  container = document.createElement("div");
  document.body.appendChild(container);
  root = createRoot(container);
});
afterEach(() => {
  act(() => root.unmount());
  container.remove();
});
const flush = () => act(() => new Promise(resolve => setTimeout(resolve, 0)));
const show = async (part, props = {}) => {
  await act(async () => root.render(<SettingsPage part={part} onNavigate={() => {}} onClose={() => {}} {...props} />));
  await flush();
};
const button = (text) => [...container.querySelectorAll("button")].find(b => b.textContent.trim() === text);
const titles = () => [...container.querySelectorAll(".st-card-title")].map(t => t.textContent);
const change = (select, value) => act(() => {
  Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value").set.call(select, value);
  select.dispatchEvent(new Event("change", { bubbles: true }));
});

test("the address names the part; an unknown part opens the first one", () => {
  expect(partOf("#settings/models")).toBe("models");
  expect(partOf("#settings")).toBe("providers");
  expect(partOf("#settings/nothing")).toBe("providers");
  expect(partOf("#sources")).toBe(null);
  expect(partOf("")).toBe(null);
});

test("only the providers added are shown; the others are added from the list", async () => {
  await show("providers");
  expect(titles()).toEqual(["Groq", "Cerebras"]);
  await act(async () => button("Add a provider").click());
  const offered = [...container.querySelectorAll(".sp-catalog-item")];
  expect(offered.map(o => o.querySelector(".sp-catalog-name").textContent.trim())).toEqual(["Mistral"]);
  expect(offered[0].textContent).toContain("Turn off training");
  await act(async () => offered[0].click());
  expect(container.querySelector(".sp-catalog")).toBe(null);
  expect(titles()).toEqual(["Mistral", "Groq", "Cerebras"]);
  expect(document.activeElement.getAttribute("aria-label")).toBe("API key for Mistral");
  const link = container.querySelector(".st-card--new .st-offer a");
  expect(link.textContent).toBe("Get a key");
  expect(link.getAttribute("href")).toBe("https://console.mistral.ai/api-keys");
  await act(async () => button("Cancel").click());
  expect(titles()).toEqual(["Groq", "Cerebras"]);
});

test("a key saved for a provider added from the list keeps it", async () => {
  api.saveKey.mockResolvedValue({});
  await show("providers");
  await act(async () => button("Add a provider").click());
  await act(async () => container.querySelector(".sp-catalog-item").click());
  const input = container.querySelector("input[aria-label='API key for Mistral']");
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, "mistral-key-123456");
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
  api.getSettings.mockResolvedValue({ ...SETTINGS, providers: SETTINGS.providers.map(p => (
    p.name === "mistral" ? { ...p, key_source: "settings", key_hint: "mis…56" } : p)) });
  await act(async () => button("Save").click());
  await flush();
  expect(api.saveKey).toHaveBeenCalledWith("mistral", "mistral-key-123456");
  expect(titles()).toEqual(["Groq", "Cerebras", "Mistral"]);
});

test("models are chosen among the providers that can answer, with a thinking level per role", async () => {
  api.saveModels.mockResolvedValue(SETTINGS.roles);
  await show("models");
  const groups = [...container.querySelectorAll("#role-rag optgroup")].map(g => g.label);
  expect(groups).toEqual(["Groq", "Cerebras", "Ollama"]);
  const levels = () => [...container.querySelectorAll(".st-input--thinking")];
  expect(levels().map(s => s.value)).toEqual(["", "high"]);
  change(levels()[0], "low");
  change(container.querySelector("#role-direct"), "ollama:qwen3:8b");
  expect(levels()[1].disabled).toBe(true);
  await act(async () => button("Save models").click());
  expect(api.saveModels).toHaveBeenCalledWith({ rag: null, direct: "ollama:qwen3:8b" }, { rag: "low", direct: "high" });
});

test("the backup chain orders the providers that can answer; the others keep their place", async () => {
  api.saveFallback.mockResolvedValue({ order: ["cerebras", "mistral", "groq", "ollama"], models: {} });
  await show("backup");
  const rows = () => [...container.querySelectorAll(".st-order li")];
  expect(rows().map(r => r.querySelector(".st-order-name").textContent)).toEqual(["1. Groq", "2. Cerebras", "3. Ollama"]);
  expect(container.querySelector(".sp-skipped").textContent).toContain("1 provider without a key is skipped");
  await act(async () => rows()[1].querySelector("button[title='Move up']").click());
  change(rows()[0].querySelector("select"), "gpt-oss-120b");
  await act(async () => button("Save order").click());
  expect(api.saveFallback).toHaveBeenCalledWith(["cerebras", "mistral", "groq", "ollama"],
                                                { cerebras: "gpt-oss-120b", mistral: null, groq: null, ollama: null });
});

test("the nav moves between parts, and Escape closes the page", async () => {
  const onNavigate = jest.fn();
  const onClose = jest.fn();
  await show("advanced", { onNavigate, onClose });
  expect(container.querySelector("[aria-current='page']").textContent).toContain("Advanced");
  expect(container.querySelector(".st-table").textContent).toContain("REFUSAL_THRESHOLD");
  await act(async () => button("Usage").click());
  expect(onNavigate).toHaveBeenCalledWith("usage");
  await act(async () => window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" })));
  expect(onClose).toHaveBeenCalled();
});

test("the backup chain says which model answers first", async () => {
  const onNavigate = jest.fn();
  await show("backup", { onNavigate });
  const lead = [...container.querySelectorAll(".sp-lead")].find(p => p.textContent.startsWith("First:"));
  expect(lead.textContent).toBe("First: Groq · openai/gpt-oss-20b, the model chosen in Models. Then, in this order:");
  await act(async () => lead.querySelector("button").click());
  expect(onNavigate).toHaveBeenCalledWith("models");
});
