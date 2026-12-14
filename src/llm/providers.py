"""
src/llm/providers.py

Registry of the LLM providers and their models. They all expose an
OpenAI-compatible API (same SDK, different base_url); what differs from one to
the next is described here as CAPABILITIES, and the client (src/llm/client.py)
leaves out a parameter the model does not support instead of failing.

Capabilities read in the providers' documentation (2026-12-02):
  - Groq: reasoning_effort and response_format json_object for gpt-oss;
  - OpenRouter: reasoning effort passed in a "reasoning" object;
  - NVIDIA NIM (hosted API): reasoning_effort documented only for a
    self-hosted NIM, JSON mode not documented -> considered absent;
  - Ollama: reasoning_effort and JSON mode documented on /v1.
Added on 2026-12-09 (offers and terms read that day): Cerebras and SambaNova
(gpt-oss-120b), Google Gemini (reasoning_effort documented on its OpenAI
route), Mistral (JSON mode documented), GitHub Models. What could not be
checked without a key (JSON mode, usage at the end of the stream) is
considered absent.
A model absent from the registry can still be used, with the minimal
capabilities (no adjustable reasoning, no JSON mode: the JSON output is then
asked for in the prompt and extracted from the text); its window, when the
provider gives it in its list of models, is kept in LEARNED
(src/llm/model_chain.py). The models listed here are only suggestions: the
Models screen reads the provider's own list.
Offers read again on 2026-12-10: SambaNova and Cerebras ask for a payment
method, Mistral for a subscription (402); NVIDIA removed gpt-oss and llama-3.3
from its hosted API (410).

This module does not depend on the configuration: src/config.py uses it to
validate the "provider:model" references at startup.
"""

from dataclasses import dataclass, field
from typing import Literal, Optional


@dataclass(frozen=True)
class Capabilities:
    reasoning_effort: bool = False   # accepts low / medium / high
    json_mode: bool = False          # response_format {"type": "json_object"}
    context_window: int = 8192       # tokens (input + output)
    thinking_switch: bool = False    # reasons at length unless told not to (chat_template_kwargs.enable_thinking)
    streaming: bool = True


MINIMAL = Capabilities()


@dataclass(frozen=True)
class Provider:
    name: str
    label: str
    base_url: str
    # Setting that holds the API key; None = no key (Ollama, local)
    api_key_setting: Optional[str]
    # Form of the reasoning effort parameter the API expects
    reasoning_style: Literal["reasoning_effort", "reasoning_object"] = "reasoning_effort"
    models: dict[str, Capabilities] = field(default_factory=dict)
    # Where to get a key, and what the free offer is (data use included), shown in Settings
    signup_url: Optional[str] = None
    offer: str = ""
    # stream_options {"include_usage": true} documented: the tokens of a streamed answer are counted
    stream_usage: bool = True
    # What using it costs: "free" (a free plan), "card" (free credits once a payment method is
    # given), "paid" (a subscription), "local" (this computer)
    price: Literal["free", "card", "paid", "local"] = "free"
    # Its terms say the questions and answers sent through the API never train its models: only such
    # a provider receives what OStudy knows about the student (src/learner_store.profile_block)
    no_training: bool = False


_GPT_OSS = Capabilities(reasoning_effort=True, json_mode=True, context_window=131_072)

# Window of a model the registry does not describe, as its provider's list gave it:
# {(provider, model): Capabilities} (filled by src/llm/model_chain.list_models)
LEARNED: dict[tuple[str, str], Capabilities] = {}

PROVIDERS: dict[str, Provider] = {
    "groq": Provider(
        "groq", "Groq", "https://api.groq.com/openai/v1", "GROQ_API_KEY",
        signup_url="https://console.groq.com/keys", no_training=True,   # services agreement: no training on inputs
        offer="Free plan with daily limits, no card needed.",
        models={
            "openai/gpt-oss-20b": _GPT_OSS,
            "openai/gpt-oss-120b": _GPT_OSS,
            "llama-3.3-70b-versatile": Capabilities(json_mode=True, context_window=131_072),
            # Injection classifier: answers with a score, 512-token window
            "meta-llama/llama-prompt-guard-2-86m": Capabilities(context_window=512, streaming=False),
        },
    ),
    "openrouter": Provider(
        "openrouter", "OpenRouter", "https://openrouter.ai/api/v1", "OPENROUTER_API_KEY",
        reasoning_style="reasoning_object",
        signup_url="https://openrouter.ai/settings/keys",
        offer="Free models with a daily limit, raised once some credit has been bought.",
        models={
            "openai/gpt-oss-20b": _GPT_OSS,
            "openai/gpt-oss-120b": _GPT_OSS,
            "meta-llama/llama-3.3-70b-instruct": Capabilities(json_mode=True, context_window=131_072),
        },
    ),
    "nvidia": Provider(
        "nvidia", "NVIDIA NIM", "https://integrate.api.nvidia.com/v1", "NVIDIA_API_KEY",
        signup_url="https://build.nvidia.com/",
        offer="Free access for developers, with rate limits. Its models change often: pick them from its list.",
        models={
            # Answered on 10/12/2026; window not documented there, a conservative one is used.
            # Left to think, it used the whole output cap and answered nothing (14/12/2026: 2048 tokens,
            # against 82 without), so its reasoning is switched off
            "nvidia/nemotron-3.5-lightning-30b-a3b": Capabilities(context_window=32_768, thinking_switch=True),
        },
    ),
    "cerebras": Provider(
        "cerebras", "Cerebras", "https://api.cerebras.ai/v1", "CEREBRAS_API_KEY",
        signup_url="https://cloud.cerebras.ai/",
        offer="A payment method is asked before the first key, then free credits and pay as you go. Very fast.",
        stream_usage=False, price="card",
        models={"gpt-oss-120b": Capabilities(reasoning_effort=True, context_window=65_536)},
    ),
    "sambanova": Provider(
        "sambanova", "SambaNova", "https://api.sambanova.ai/v1", "SAMBANOVA_API_KEY",
        signup_url="https://cloud.sambanova.ai/apis",
        offer="A payment method is now asked before the first answer (402 without one).",
        stream_usage=False, price="card",
        models={"gpt-oss-120b": Capabilities(reasoning_effort=True, context_window=128_000)},
    ),
    "gemini": Provider(
        "gemini", "Google Gemini", "https://generativelanguage.googleapis.com/v1beta/openai/", "GEMINI_API_KEY",
        signup_url="https://aistudio.google.com/apikey",
        offer=("Free plan: Google may use questions, passages and answers to improve its products, and people may "
               "read them (not in the EEA, the UK or Switzerland). Not the case on a project with billing."),
        stream_usage=False,
        models={
            # Aliases of Google's current Flash models
            "gemini-flash-latest": Capabilities(reasoning_effort=True, json_mode=True, context_window=1_048_576),
            "gemini-flash-lite-latest": Capabilities(reasoning_effort=True, json_mode=True, context_window=1_048_576),
        },
    ),
    "mistral": Provider(
        "mistral", "Mistral", "https://api.mistral.ai/v1", "MISTRAL_API_KEY",
        signup_url="https://console.mistral.ai/api-keys",
        offer=("The API now asks for a subscription (402 without one). Your data may train Mistral's models: "
               "turn it off in the Admin Console, Privacy."),
        stream_usage=False, price="paid",
        models={
            "mistral-small-latest": Capabilities(json_mode=True, context_window=128_000),
            "mistral-medium-latest": Capabilities(json_mode=True, context_window=128_000),
        },
    ),
    "github": Provider(
        "github", "GitHub Models", "https://models.github.ai/inference", "GITHUB_MODELS_TOKEN",
        signup_url="https://github.com/settings/personal-access-tokens/new",
        offer=("Free with a GitHub account: a token with the models (read) permission. Low daily limits and about "
               "8,000 tokens per question, so long conversations go to the next provider."),
        stream_usage=False,
        models={
            # Free use: ~8 000 tokens in per request, whatever the model's own window
            "openai/gpt-4.1-mini": Capabilities(json_mode=True, context_window=8_000),
            "openai/gpt-4.1": Capabilities(json_mode=True, context_window=8_000),
        },
    ),
    "ollama": Provider(
        # Default URL; OLLAMA_BASE_URL replaces it (another computer, Docker)
        "ollama", "Ollama (local)", "http://localhost:11434/v1", None,
        signup_url="https://ollama.com/download",
        offer="On this computer: free and private, slower.", price="local", no_training=True,
        models={
            # Maximum window of the model; the one in use depends on the Ollama server
            "gpt-oss:20b": _GPT_OSS,
            "llama3.1:8b": Capabilities(json_mode=True, context_window=131_072),
            "qwen3:8b": Capabilities(json_mode=True, context_window=40_960),
        },
    ),
}


@dataclass(frozen=True)
class ModelRef:
    """A model at a provider, written "provider:model" in the settings."""

    provider: str
    model: str

    @property
    def capabilities(self) -> Capabilities:
        return PROVIDERS[self.provider].models.get(self.model) or LEARNED.get((self.provider, self.model), MINIMAL)

    @property
    def known(self) -> bool:
        """Its window is known (described here, or given by the provider's list)."""
        return self.model in PROVIDERS[self.provider].models or (self.provider, self.model) in LEARNED

    def __str__(self) -> str:
        return f"{self.provider}:{self.model}"


def parse_model_ref(spec: str) -> ModelRef:
    """
    "groq:openai/gpt-oss-20b" -> ModelRef. Split at the FIRST ":": Ollama's names
    contain one ("ollama:gpt-oss:20b").
    """
    provider, separator, model = spec.strip().partition(":")
    if not separator or not model.strip():
        raise ValueError(f"expected provider:model, got {spec!r}")
    if provider not in PROVIDERS:
        raise ValueError(f"unknown provider {provider!r} (expected one of: {', '.join(PROVIDERS)})")
    return ModelRef(provider, model.strip())


# Same model at several providers: it is the one tried first when a provider
# has used up its daily quota (src/llm/client.py), so that the answer stays
# comparable. Without an equivalent, the provider's first model.
EQUIVALENT_MODELS: list[dict[str, str]] = [
    {"groq": "openai/gpt-oss-20b", "openrouter": "openai/gpt-oss-20b", "ollama": "gpt-oss:20b"},
    {"groq": "openai/gpt-oss-120b", "openrouter": "openai/gpt-oss-120b",
     "cerebras": "gpt-oss-120b", "sambanova": "gpt-oss-120b"},
    {"groq": "llama-3.3-70b-versatile", "openrouter": "meta-llama/llama-3.3-70b-instruct"},
]


def same_model(ref: ModelRef, provider: str) -> Optional[ModelRef]:
    """The model of `ref` at `provider`, if it offers it."""
    if ref.provider == provider:
        return ref
    for group in EQUIVALENT_MODELS:
        if group.get(ref.provider) == ref.model and provider in group:
            return ModelRef(provider, group[provider])
    return None
