"""LLM providers: registry, per-role models, capabilities and the shared client."""

import asyncio
import logging

import pytest
from fastapi.testclient import TestClient

from src import config
from src.config import ConfigError, load_settings
from src.llm import client
from src.llm.client import ProviderNotConfigured, _make_client as real_make_client, parse_json_object, request_kwargs
from src.llm.providers import PROVIDERS, ModelRef, parse_model_ref
from src.retrieval.query_planner import plan_query

MESSAGES = [{"role": "user", "content": "C'est quoi un thread ?"}]


def test_default_models_are_unchanged():
    assert str(client.model_for("rag")) == "groq:openai/gpt-oss-20b"
    assert client.model_for("planner") == client.model_for("rag") == client.model_for("direct")
    assert str(client.model_for("judge")) == "groq:openai/gpt-oss-120b"
    assert str(client.model_for("guard")) == "groq:meta-llama/llama-prompt-guard-2-86m"


@pytest.mark.parametrize("spec, expected", [
    ("groq:openai/gpt-oss-20b", ModelRef("groq", "openai/gpt-oss-20b")),
    ("ollama:gpt-oss:20b", ModelRef("ollama", "gpt-oss:20b")),       # the Ollama name contains ":"
    (" nvidia:meta/llama-3.3-70b-instruct ", ModelRef("nvidia", "meta/llama-3.3-70b-instruct")),
])
def test_model_references_are_parsed(spec, expected):
    assert parse_model_ref(spec) == expected


@pytest.mark.parametrize("spec", ["openai/gpt-oss-20b", "unknown:model", "groq:"])
def test_invalid_model_references_are_rejected(spec):
    with pytest.raises(ValueError):
        parse_model_ref(spec)


@pytest.mark.parametrize("env, expected", [
    ({"PLANNER_LLM": "gpt-oss-20b"}, "PLANNER_LLM: expected provider:model"),
    ({"JUDGE_LLM": "azure:gpt-5"}, "JUDGE_LLM: unknown provider 'azure'"),
    ({"LLM_PROVIDER": "azure"}, "LLM_PROVIDER: unknown provider"),
    ({"OLLAMA_BASE_URL": "localhost:11434"}, "OLLAMA_BASE_URL: must start with http"),
])
def test_invalid_provider_settings_stop_startup(monkeypatch, env, expected):
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    with pytest.raises(ConfigError) as error:
        load_settings(_env_file=None)
    assert expected in str(error.value)


def test_role_models_can_be_set_separately(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "openrouter")
    monkeypatch.setenv("PLANNER_LLM", "ollama:qwen3:8b")
    monkeypatch.setenv("DIRECT_LLM", "")
    settings = load_settings(_env_file=None)
    assert settings.llm_provider == "openrouter"
    assert settings.planner_llm == "ollama:qwen3:8b" and settings.direct_llm is None


# ─── Capabilities: an unsupported parameter is left out, without an error ─

def _kwargs(ref):
    return request_kwargs(ref, MESSAGES, temperature=0, reasoning_effort="low", json_mode=True)


def test_groq_and_ollama_receive_reasoning_effort_and_json_mode():
    for ref in (ModelRef("groq", "openai/gpt-oss-20b"), ModelRef("ollama", "gpt-oss:20b")):
        kwargs = _kwargs(ref)
        assert kwargs["reasoning_effort"] == "low" and kwargs["response_format"] == {"type": "json_object"}
        assert kwargs["temperature"] == 0 and kwargs["model"] == ref.model


def test_openrouter_receives_the_effort_in_a_reasoning_object():
    kwargs = _kwargs(ModelRef("openrouter", "openai/gpt-oss-20b"))
    assert kwargs["extra_body"] == {"reasoning": {"effort": "low"}} and "reasoning_effort" not in kwargs


def test_missing_capabilities_are_omitted():
    kwargs = _kwargs(ModelRef("nvidia", "openai/gpt-oss-20b"))
    assert "reasoning_effort" not in kwargs and "response_format" not in kwargs and "extra_body" not in kwargs
    kwargs = _kwargs(ModelRef("groq", "llama-3.3-70b-versatile"))
    assert "reasoning_effort" not in kwargs and kwargs["response_format"] == {"type": "json_object"}


def test_unknown_model_gets_minimal_capabilities_and_a_warning(caplog):
    ref = ModelRef("groq", "some/new-model")
    with caplog.at_level(logging.WARNING):
        kwargs = _kwargs(ref)
    assert set(kwargs) == {"model", "messages", "temperature"}
    assert "not in the registry" in caplog.text


# ─── The same question goes through the four providers ───────────────

@pytest.mark.parametrize("provider", list(PROVIDERS))
def test_the_same_question_goes_through_every_provider(monkeypatch, fake_llm, provider):
    model = next(iter(PROVIDERS[provider].models))
    monkeypatch.setattr(config, "RAG_LLM", ModelRef(provider, model))
    fake_llm.reply("Un fil d'execution.")
    completion = asyncio.run(client.chat("rag", MESSAGES, reasoning_effort="medium"))
    assert completion.content == "Un fil d'execution." and completion.model.provider == provider
    assert fake_llm.requests[0]["provider"] == provider and fake_llm.requests[0]["model"] == model


@pytest.mark.parametrize("provider, setting, url", [
    ("groq", "GROQ_API_KEY", "https://api.groq.com/openai/v1/"),
    ("openrouter", "OPENROUTER_API_KEY", "https://openrouter.ai/api/v1/"),
    ("nvidia", "NVIDIA_API_KEY", "https://integrate.api.nvidia.com/v1/"),
])
def test_real_clients_point_at_the_provider_url(monkeypatch, provider, setting, url):
    monkeypatch.setattr(config, setting, "test-key")
    built = real_make_client(provider, asynchronous=False)
    assert str(built.base_url) == url and built.api_key == "test-key"


def test_ollama_needs_no_key_and_its_url_is_configurable(monkeypatch):
    monkeypatch.setattr(config, "OLLAMA_BASE_URL", "http://ollama:11434/v1")
    built = real_make_client("ollama", asynchronous=True)
    assert str(built.base_url) == "http://ollama:11434/v1/"


def test_missing_key_is_a_clear_error_and_a_503(monkeypatch):
    monkeypatch.setattr(config, "OPENROUTER_API_KEY", None)
    with pytest.raises(ProviderNotConfigured, match="OPENROUTER_API_KEY"):
        real_make_client("openrouter", asynchronous=True)

    import backend.main as main

    async def unconfigured(question, thread_id, scope=None, mode="rag"):
        raise ProviderNotConfigured("No API key for OpenRouter: set OPENROUTER_API_KEY.")

    monkeypatch.setattr(main, "ask_async", unconfigured)
    response = TestClient(main.app).post("/chat", json={"message": "q"})
    assert response.status_code == 503 and "OPENROUTER_API_KEY" in response.json()["detail"]


# ─── JSON output without a JSON mode ─────────────────────────────────

@pytest.mark.parametrize("text", [
    '{"a": 1}',
    '```json\n{"a": 1}\n```',
    'Voici le JSON demande :\n{"a": 1}\nBonne journee.',
])
def test_json_object_is_found_in_the_model_output(text):
    assert parse_json_object(text) == {"a": 1}


@pytest.mark.parametrize("text", ["pas de json", "[1, 2]", ""])
def test_output_without_a_json_object_is_an_error(text):
    with pytest.raises(ValueError):
        parse_json_object(text)


def test_planner_works_with_a_model_without_json_mode(monkeypatch, fake_llm):
    monkeypatch.setattr(config, "PLANNER_LLM", ModelRef("nvidia", "openai/gpt-oss-20b"))
    fake_llm.reply('```json\n{"standalone_question": "Quels sont les avantages du DFS ?", "language": "fr"}\n```')
    history = [{"role": "user", "content": "C'est quoi le DFS ?"}, {"role": "assistant", "content": "Un parcours."}]
    plan = asyncio.run(plan_query("Et ses avantages ?", history, False, False))
    sent = fake_llm.requests[0]
    assert sent["provider"] == "nvidia" and "response_format" not in sent and "reasoning_effort" not in sent
    assert plan.standalone_question == "Quels sont les avantages du DFS ?" and plan.rewritten and plan.error is None


def test_groq_json_rejection_is_still_salvaged_through_the_openai_sdk(fake_llm):
    # The openai SDK keeps in .body the "error" object of Groq's 400 response
    import httpx
    import openai

    failed = '{"standalone_question":"Quels sont les inconvenients du DFS ?","language":"fr","hypothetical_passage":"x"]'
    payload = {"error": {"message": "Failed to validate JSON", "type": "invalid_request_error",
                         "code": "json_validate_failed", "failed_generation": failed}}
    raw = openai.OpenAI(api_key="k", base_url="https://api.groq.com/openai/v1")
    response = httpx.Response(400, json=payload, request=httpx.Request("POST", "https://api.groq.com/openai/v1/chat"))
    error = raw._make_status_error_from_response(response)
    assert isinstance(error, openai.BadRequestError)

    fake_llm.reply(error)
    history = [{"role": "user", "content": "C'est quoi le DFS ?"}, {"role": "assistant", "content": "Un parcours."}]
    plan = asyncio.run(plan_query("Et ses inconvenients ?", history, False, True))
    assert plan.standalone_question == "Quels sont les inconvenients du DFS ?" and plan.salvaged
