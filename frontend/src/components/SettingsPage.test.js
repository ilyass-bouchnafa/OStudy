import React, { act } from "react";
import { createRoot } from "react-dom/client";
import SettingsPage, { partOf } from "./SettingsPage";
import { api } from "../api";
import { LOCAL, SETTINGS } from "./settingsFixture";

jest.mock("../api", () => ({
  api: { getSettings: jest.fn(), saveModels: jest.fn(), getUsage: jest.fn(), saveKey: jest.fn(),
         testKey: jest.fn(), deleteKey: jest.fn(), getProviderModels: jest.fn(), saveChain: jest.fn(), addChainModel: jest.fn(),
         getLocalMode: jest.fn(), allowLocalModels: jest.fn(), addLocalModel: jest.fn() },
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
const show = async (part, props = {}) => {
  await act(async () => root.render(<SettingsPage part={part} onNavigate={() => {}} onClose={() => {}} {...props} />));
  await flush();
};
const button = (text) => [...container.querySelectorAll("button")].find(b => b.textContent.trim() === text);
const titles = () => [...container.querySelectorAll(".st-card:not(.ms-local) .st-card-title")].map(t => t.textContent);
const change = (select, value) => act(() => {
  Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value").set.call(select, value);
  select.dispatchEvent(new Event("change", { bubbles: true }));
});

const typeIn = (input, value) => act(async () => {
  Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, value);
  input.dispatchEvent(new Event("input", { bubbles: true }));
});
const rows = () => [...container.querySelectorAll(".ms-group")];
const names = () => rows().map(r => r.querySelector(".ms-group-name").textContent.trim());
const asSaved = (groups) => groups.map(g => ({ name: g.name, refs: g.refs.map(r => r.ref) }));
const GROUPS = SETTINGS.chain.groups;

test("the address names the part; an unknown or older part opens the first one", () => {
  expect(partOf("#settings/models")).toBe("models");
  expect(partOf("#settings")).toBe("models");
  expect(partOf("#settings/providers")).toBe("models");
  expect(partOf("#settings/nothing")).toBe("models");
  expect(partOf("#sources")).toBe(null);
  expect(partOf("")).toBe(null);
});

test("only the providers added are shown; the others are added from the list, the free ones first", async () => {
  await show("models");
  expect(titles()).toEqual(["Groq", "Cerebras"]);
  await act(async () => button("Add a provider").click());
  const offered = [...container.querySelectorAll(".sp-catalog-item")];
  expect(offered.map(o => o.querySelector(".sp-catalog-name").textContent.trim())).toEqual(["MistralPaid"]);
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

test("a key saved for a new provider opens its list of models", async () => {
  api.saveKey.mockResolvedValue({});
  api.getProviderModels.mockResolvedValue({ models: [{ id: "mistral-small-latest", context_window: 128000, free: null, known: true }], error: null });
  await show("models");
  await act(async () => button("Add a provider").click());
  await act(async () => container.querySelector(".sp-catalog-item").click());
  await typeIn(container.querySelector("input[aria-label='API key for Mistral']"), "mistral-key-123456");
  api.getSettings.mockResolvedValue({ ...SETTINGS, providers: SETTINGS.providers.map(p => (
    p.name === "mistral" ? { ...p, key_source: "settings", key_hint: "mis…56" } : p)) });
  await act(async () => button("Save").click());
  await flush();
  expect(api.saveKey).toHaveBeenCalledWith("mistral", "mistral-key-123456");
  expect(titles()).toEqual(["Groq", "Cerebras", "Mistral"]);
  expect(api.getProviderModels).toHaveBeenCalledWith("mistral");
  expect(container.querySelector(".ms-picker").textContent).toContain("mistral-small-latest");
  expect(container.querySelector(".ms-pick-meta").textContent).toBe("128k tokens");
});

test("each provider shows its models; its list adds one, or a name typed when it is not listed", async () => {
  const added = { saved: true, groups: [...GROUPS, { name: "llama", refs: [{ ref: "groq:llama-3.3-70b-versatile", provider: "groq", model: "llama-3.3-70b-versatile", state: "ready" }] }] };
  api.getProviderModels.mockResolvedValue({ models: [
    { id: "openai/gpt-oss-20b", context_window: 131072, free: null, known: true },
    { id: "llama-3.3-70b-versatile", context_window: null, free: null, known: false }], error: null });
  api.addChainModel.mockResolvedValue(added);
  await show("models");
  const groq = container.querySelectorAll(".st-card")[0];
  expect([...groq.querySelectorAll(".ms-provider-models .ms-chip")].map(c => c.textContent)).toEqual(["gpt-oss-20b"]);
  await act(async () => button("Add models").click());
  await flush();
  const picks = [...container.querySelectorAll(".ms-pick-row")];
  expect(picks[0].querySelector("button").textContent).toBe(" Added");
  expect(picks[0].querySelector("button").disabled).toBe(true);
  await act(async () => picks[1].querySelector("button").click());
  expect(api.addChainModel).toHaveBeenCalledWith("groq", "llama-3.3-70b-versatile", undefined);
  expect(names()).toEqual(["gpt-oss-20b", "Big", "qwen3:8b", "llama"]);

  const [typed, name] = container.querySelectorAll(".ms-typed input");
  await typeIn(typed, "qwen/qwen3-32b");
  await typeIn(name, "Qwen");
  await act(async () => container.querySelector(".ms-typed button[type='submit']").click());
  expect(api.addChainModel).toHaveBeenLastCalledWith("groq", "qwen/qwen3-32b", "Qwen");
});

test("a provider without a list says so; the list is searchable", async () => {
  const many = Array.from({ length: 8 }, (_, i) => ({ id: `vendor/model-${i}`, context_window: null, free: i === 3, known: false }));
  api.getProviderModels.mockResolvedValue({ models: many, error: "This provider does not give its list of models: type the name of the one you want." });
  await show("models");
  await act(async () => button("Add models").click());
  await flush();
  expect(container.querySelector(".ms-picker .st-result--warn").textContent).toContain("type the name");
  await typeIn(container.querySelector(".ms-search input"), "model-3");
  const picks = [...container.querySelectorAll(".ms-pick-row")];
  expect(picks.map(r => r.querySelector(".ms-pick-id").textContent)).toEqual(["vendor/model-3"]);
  expect(picks[0].textContent).toContain("Free");
});

test("the order of use moves, renames, and orders the providers of a model; each change is saved", async () => {
  api.saveChain.mockImplementation(async (groups) => ({ saved: true, groups: groups.map(g => ({
    name: g.name, refs: g.refs.map(r => GROUPS.flatMap(x => x.refs).find(x => x.ref === r)) })) }));
  await show("models");
  expect(names()).toEqual(["gpt-oss-20b", "Big", "qwen3:8b"]);
  expect([...rows()[1].querySelectorAll(".ms-chip")].map(c => c.textContent)).toEqual(["Cerebras", "Mistral · No key"]);

  await act(async () => rows()[1].querySelector("button[title='Move up']").click());
  await flush();
  expect(api.saveChain).toHaveBeenLastCalledWith(asSaved([GROUPS[1], GROUPS[0], GROUPS[2]]));
  expect(names()).toEqual(["Big", "gpt-oss-20b", "qwen3:8b"]);

  await act(async () => rows()[0].querySelector("button[title='Rename']").click());
  const input = container.querySelector(".ms-rename");
  await typeIn(input, "GPT big");
  await act(async () => input.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true })));
  await flush();
  expect(api.saveChain.mock.calls.at(-1)[0][0].name).toBe("GPT big");

  await act(async () => rows()[0].querySelector(".ms-group-name").click());
  const refs = [...rows()[0].querySelectorAll(".ms-ref")];
  expect(refs.map(r => r.querySelector(".ms-ref-name").textContent)).toEqual(["Cerebras · gpt-oss-120b", "Mistral · gpt-oss-120b"]);
  await act(async () => refs[1].querySelector("button[title='Move up']").click());
  await flush();
  expect(api.saveChain.mock.calls.at(-1)[0][0].refs).toEqual(["mistral:gpt-oss-120b", "cerebras:gpt-oss-120b"]);
});

test("a change the server refuses is undone and said", async () => {
  api.saveChain.mockRejectedValue(new Error("unknown provider 'x'"));
  await show("models");
  await act(async () => rows()[2].querySelector("button[title='Remove qwen3:8b']").click());
  await flush();
  expect(names()).toEqual(["gpt-oss-20b", "Big", "qwen3:8b"]);
  expect(container.querySelector(".ms-order + .st-result--error").textContent).toContain("unknown provider");
});

test("an order not saved yet says where it comes from", async () => {
  api.getSettings.mockResolvedValue({ ...SETTINGS, chain: { ...SETTINGS.chain, saved: false } });
  await show("models");
  expect(container.textContent).toContain("Made from your earlier settings");
});

test("the thinking level applies to the answers", async () => {
  api.saveModels.mockResolvedValue(SETTINGS.roles);
  await show("models");
  change(container.querySelector("#ms-thinking"), "low");
  await flush();
  expect(api.saveModels).toHaveBeenCalledWith({}, { rag: "low", tutor: "low", direct: "low" });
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

test("this computer answers only once allowed; then its installed models join the order", async () => {
  const running = { ...LOCAL, allowed: false, ollama: { running: true, version: "0.30.10", models: [{ model: "qwen3:8b", size_gb: 5.2 }] } };
  api.getLocalMode.mockResolvedValue(running);
  api.allowLocalModels.mockResolvedValue({ ...running, allowed: true });
  api.addLocalModel.mockResolvedValue({ saved: true, groups: [...GROUPS, { name: "qwen3:8b", refs: [
    { ref: "ollama:ostudy-qwen3-8b", provider: "ollama", model: "ostudy-qwen3-8b", state: "ready" }] }] });
  await show("models");
  const card = container.querySelector(".ms-local");
  expect(card.querySelector(".st-badge").textContent).toBe("Ollama 0.30.10 is running");
  expect(card.querySelector(".ms-pick-row")).toBe(null);
  await act(async () => card.querySelector(".ms-allow input").click());
  await flush();
  expect(api.allowLocalModels).toHaveBeenCalledWith(true);
  const row = card.querySelector(".ms-pick-row");
  expect(row.textContent).toContain("5.2 GB");
  await act(async () => row.querySelector("button").click());
  await flush();
  expect(api.addLocalModel).toHaveBeenCalledWith("qwen3:8b");
  expect(names()).toEqual(["gpt-oss-20b", "Big", "qwen3:8b", "qwen3:8b"]);
  expect(card.querySelector(".ms-pick-row button").textContent).toBe(" Added");
});

test("without Ollama, the card says where to get it", async () => {
  await show("models");
  const card = container.querySelector(".ms-local");
  expect(card.querySelector(".st-badge").textContent).toBe("Ollama is not running");
  expect(card.querySelector("a").getAttribute("href")).toBe("https://ollama.com/download");
});
