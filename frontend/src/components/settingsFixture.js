// Settings as the API returns them, for the tests of the quick panel and the full page
const model = (provider, name, reasoning) => ({ id: `${provider}:${name}`, model: name, reasoning_effort: reasoning,
                                                json_mode: true, context_window: 131072, streaming: true });
export const SETTINGS = {
  providers: [
    { name: "groq", label: "Groq", needs_key: true, key_setting: "GROQ_API_KEY", key_source: "settings", key_hint: "gsk_…a1",
      signup_url: "https://console.groq.com/keys", offer: "Free plan with daily limits, no card needed.",
      models: [model("groq", "openai/gpt-oss-20b", true)] },
    { name: "cerebras", label: "Cerebras", needs_key: true, key_setting: "CEREBRAS_API_KEY", key_source: "env", key_hint: "csk_…z9",
      signup_url: "https://cloud.cerebras.ai", offer: "Free tier, fast.", models: [model("cerebras", "gpt-oss-120b", true)] },
    { name: "mistral", label: "Mistral", needs_key: true, key_setting: "MISTRAL_API_KEY", key_source: null, key_hint: null,
      signup_url: "https://console.mistral.ai/api-keys", offer: "Free Experiment plan. Turn off training in the Admin Console.",
      models: [model("mistral", "mistral-small-latest", false), model("mistral", "mistral-medium-latest", false)] },
    { name: "ollama", label: "Ollama", needs_key: false, key_setting: null, key_source: "none", key_hint: null,
      signup_url: null, offer: "", models: [model("ollama", "qwen3:8b", false)] },
  ],
  roles: [
    { role: "rag", label: "Answers from your documents", model: "groq:openai/gpt-oss-20b", source: "default",
      reasoning: null, reasoning_default: "medium", reasoning_supported: true },
    { role: "direct", label: "Direct mode", model: "groq:openai/gpt-oss-20b", source: "default",
      reasoning: "high", reasoning_default: "medium", reasoning_supported: true },
  ],
  fallback_order: ["groq", "mistral", "cerebras", "ollama"],
  fallback_models: {},
  advanced: [{ name: "REFUSAL_THRESHOLD", value: 0.2, note: "measured" }],
};

export const LOCAL = { enabled: false, model: null, served: null, context_tokens: 16384,
                       ollama: { running: false, version: null, models: [] }, recommended: [], pull: null };
