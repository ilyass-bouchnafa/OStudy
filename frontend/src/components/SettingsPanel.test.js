import React, { act } from "react";
import { createRoot } from "react-dom/client";
import SettingsPanel from "./SettingsPanel";
import { api } from "../api";

jest.mock("../api", () => ({
  api: { getSettings: jest.fn(), saveModels: jest.fn(), saveFallback: jest.fn(), getUsage: jest.fn() },
}));
jest.mock("./SourcesSection", () => () => null);
jest.mock("./LocalModeSection", () => () => null);

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const model = (provider, name, reasoning) => ({ id: `${provider}:${name}`, model: name, reasoning_effort: reasoning,
                                                json_mode: true, context_window: 131072, streaming: true });
const SETTINGS = {
  providers: [
    { name: "groq", label: "Groq", needs_key: true, key_setting: "GROQ_API_KEY", key_source: "settings", key_hint: "gsk_…a1",
      signup_url: "https://console.groq.com/keys", offer: "Free plan with daily limits, no card needed.",
      models: [model("groq", "openai/gpt-oss-20b", true)] },
    { name: "mistral", label: "Mistral", needs_key: true, key_setting: "MISTRAL_API_KEY", key_source: null, key_hint: null,
      signup_url: "https://console.mistral.ai/api-keys", offer: "Free Experiment plan. Turn off training in the Admin Console.",
      models: [model("mistral", "mistral-small-latest", false), model("mistral", "mistral-medium-latest", false)] },
  ],
  roles: [
    { role: "rag", label: "Answers from your documents", model: "groq:openai/gpt-oss-20b", source: "default",
      reasoning: null, reasoning_default: "medium", reasoning_supported: true },
    { role: "direct", label: "Direct mode", model: "groq:openai/gpt-oss-20b", source: "default",
      reasoning: "high", reasoning_default: "medium", reasoning_supported: true },
  ],
  fallback_order: ["groq", "mistral"],
  fallback_models: {},
  advanced: [],
};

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
const show = async () => { await act(async () => root.render(<SettingsPanel onClose={() => {}} />)); await flush(); };
const button = (text) => [...container.querySelectorAll("button")].find(b => b.textContent.trim() === text);
const change = (select, value) => act(() => {
  Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value").set.call(select, value);
  select.dispatchEvent(new Event("change", { bubbles: true }));
});

test("each provider says what its offer is and where to get a key", async () => {
  await show();
  const offers = [...container.querySelectorAll(".st-offer")];
  expect(offers.map(o => o.querySelector("a").textContent)).toEqual(["Manage keys", "Get a key"]);
  expect(offers[1].textContent).toContain("Turn off training");
  expect(offers[1].querySelector("a").getAttribute("href")).toBe("https://console.mistral.ai/api-keys");
});

test("the thinking level is chosen per role, and only for a model that has one", async () => {
  api.saveModels.mockResolvedValue(SETTINGS.roles);
  await show();
  const levels = () => [...container.querySelectorAll(".st-input--thinking")];
  expect(levels().map(s => s.value)).toEqual(["", "high"]);
  change(levels()[0], "low");
  change(container.querySelector("#role-direct"), "mistral:mistral-small-latest");
  expect(levels()[1].disabled).toBe(true);
  await act(async () => button("Save models").click());
  expect(api.saveModels).toHaveBeenCalledWith({ rag: null, direct: "mistral:mistral-small-latest" },
                                              { rag: "low", direct: "high" });
});

test("the backup order says which providers have no key and saves each one's model", async () => {
  api.saveFallback.mockResolvedValue({ order: ["groq", "mistral"], models: { mistral: "mistral-medium-latest" } });
  await show();
  const rows = [...container.querySelectorAll(".st-order li")];
  expect(rows[1].className).toBe("st-order--off");
  expect(rows[1].textContent).toContain("Mistral (no key)");
  change(rows[1].querySelector("select"), "mistral-medium-latest");
  await act(async () => button("Save order").click());
  expect(api.saveFallback).toHaveBeenCalledWith(["groq", "mistral"], { groq: null, mistral: "mistral-medium-latest" });
});
