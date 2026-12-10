"""
"Never blocked": more providers, each with an honest word on its offer, and a
chain where another provider answers the same conversation when one is used up.
"""

import asyncio
import typing

import httpx
import openai
import pytest
from fastapi.testclient import TestClient

import backend.main as main
from backend.schemas import ProviderName
from src import config
from src.llm import client, local_mode
from src.llm.providers import PROVIDERS, ModelRef, equivalent_model


def test_every_provider_says_where_to_get_a_key_and_what_its_offer_is():
    for name, provider in PROVIDERS.items():
        assert provider.offer and provider.signup_url.startswith("https://"), name
        if provider.api_key_setting:
            assert hasattr(config, provider.api_key_setting), name     # also readable from .env
        assert provider.models, name
    assert set(typing.get_args(ProviderName)) == set(PROVIDERS)
    assert set(client.DEFAULT_FALLBACK_ORDER) == set(PROVIDERS)


def test_the_offers_that_use_your_data_say_so():
    assert "improve its products" in PROVIDERS["gemini"].offer
    assert "turn it off" in PROVIDERS["mistral"].offer


def test_the_same_model_is_taken_at_another_provider_when_it_has_it():
    ref = ModelRef("groq", "openai/gpt-oss-120b")
    assert equivalent_model(ref, "cerebras") == ModelRef("cerebras", "gpt-oss-120b")
    assert equivalent_model(ref, "sambanova") == ModelRef("sambanova", "gpt-oss-120b")
    assert equivalent_model(ref, "gemini") == ModelRef("gemini", "gemini-flash-latest")    # else its first model


def test_the_token_count_of_a_stream_is_asked_only_where_it_is_documented(fake_llm):
    for ref, asked in ((ModelRef("groq", "openai/gpt-oss-20b"), True), (ModelRef("gemini", "gemini-flash-latest"), False)):
        fake_llm.requests.clear()
        asyncio.run(client.chat_stream(ref, [{"role": "user", "content": "Q ?"}], lambda text: None))
        assert ("stream_options" in fake_llm.requests[0]) is asked, ref


def test_settings_list_the_new_providers_with_their_offer():
    providers = {p["name"]: p for p in TestClient(main.app).get("/settings").json()["providers"]}
    assert {"cerebras", "sambanova", "gemini", "mistral", "github"} <= set(providers)
    assert providers["github"]["needs_key"] and providers["github"]["key_setting"] == "GITHUB_MODELS_TOKEN"
    assert providers["gemini"]["signup_url"] == "https://aistudio.google.com/apikey"


# ─── The chain ───────────────────────────────────────────

MESSAGES = [{"role": "user", "content": "C'est quoi un thread ?"}]


def _error(cls, status, message):
    request = httpx.Request("POST", "https://api.example/v1/chat/completions")
    return cls(message, response=httpx.Response(status, request=request), body=None)


@pytest.fixture
def keys(monkeypatch):
    """Groq, Gemini and Mistral have a key; the others do not."""
    for setting in ("GROQ_API_KEY", "GEMINI_API_KEY", "MISTRAL_API_KEY"):
        monkeypatch.setattr(config, setting, "test-key")
    for setting in ("OPENROUTER_API_KEY", "NVIDIA_API_KEY", "CEREBRAS_API_KEY", "SAMBANOVA_API_KEY",
                    "GITHUB_MODELS_TOKEN"):
        monkeypatch.setattr(config, setting, None)
    client.settings_store.set_preference("fallback_order", ["groq", "gemini", "mistral", "ollama"])


def test_a_backup_without_the_same_model_answers_with_the_one_chosen_in_settings(fake_llm, keys):
    rag = ModelRef("groq", "openai/gpt-oss-20b")
    assert client.backup_model(rag, "mistral") == ModelRef("mistral", "mistral-small-latest")     # its first
    client.settings_store.set_preference("fallback_models", {"mistral": "mistral-medium-latest"})
    assert client.backup_model(rag, "mistral") == ModelRef("mistral", "mistral-medium-latest")
    assert [str(c) for c in client._candidates("rag", rag)][:3] == [
        "groq:openai/gpt-oss-20b", "gemini:gemini-flash-latest", "mistral:mistral-medium-latest"]


def test_ollama_as_last_backup_uses_the_model_prepared_for_local_mode(keys):
    client.settings_store.set_preference(local_mode.PREFERENCE, {"enabled": False, "model": "qwen3:8b",
                                                                 "served": "ostudy-qwen3-8b"})
    try:
        backup = client.backup_model(ModelRef("groq", "openai/gpt-oss-120b"), "ollama")
        assert backup == ModelRef("ollama", "ostudy-qwen3-8b") and not local_mode.enabled()
    finally:
        PROVIDERS["ollama"].models.pop("ostudy-qwen3-8b", None)


def test_the_conversation_goes_on_with_the_next_provider_and_the_same_messages(fake_llm, keys):
    fake_llm.reply_for("groq", _error(openai.RateLimitError, 429, "tokens per day (TPD). Please try again in 1h"))
    fake_llm.reply_for("gemini", _error(openai.InternalServerError, 503, "overloaded"))
    fake_llm.reply("Un fil d'execution.")
    history = [{"role": "system", "content": "Tu es un tuteur."}, {"role": "user", "content": "Un processus ?"},
               {"role": "assistant", "content": "Un programme en cours."}, *MESSAGES]
    completion = asyncio.run(client.chat("direct", history))
    assert [r["provider"] for r in fake_llm.requests] == ["groq", "gemini", "mistral"]
    assert all(r["messages"] == history for r in fake_llm.requests)            # same context everywhere
    assert completion.model == ModelRef("mistral", "mistral-small-latest")
    assert completion.usage["fallback_reason"] == "daily"
    fake_llm.requests.clear()
    asyncio.run(client.chat("direct", MESSAGES))                               # both are set aside for now
    assert [r["provider"] for r in fake_llm.requests] == ["mistral"]


def test_what_ostudy_knows_about_the_student_is_dropped_when_another_provider_takes_over(fake_llm, keys):
    fake_llm.reply_for("groq", _error(openai.RateLimitError, 429, "tokens per day (TPD). Please try again in 1h"))
    fake_llm.reply_for("gemini", _error(openai.InternalServerError, 503, "overloaded"))
    fake_llm.reply("Un fil d'execution.")
    asyncio.run(client.chat("direct", [{"role": "system", "content": "Tu es un tuteur."},
                                       {"role": "system", "content": "PROFILE", client.NO_TRAINING_ONLY: True},
                                       *MESSAGES]))
    sent = {r["provider"]: "\n".join(m["content"] for m in r["messages"]) for r in fake_llm.requests}
    assert list(sent) == ["groq", "gemini", "mistral"]
    assert "PROFILE" in sent["groq"] and "PROFILE" not in sent["gemini"] + sent["mistral"]


def test_a_provider_that_stops_while_writing_is_replaced_from_the_start(fake_llm, keys):
    cut = openai.APIConnectionError(request=httpx.Request("POST", "https://api.groq.com"))
    fake_llm.reply_for("groq", ("Un thread est un fil", cut))
    fake_llm.reply("Un fil d'execution.")
    seen = []
    done = asyncio.run(client.chat_stream("rag", MESSAGES, seen.append))
    assert "Un thread est un fil" in seen                         # was on screen...
    assert seen[-1] == done.content == "Un fil d'execution."      # ...then written again by the next one
    assert done.model.provider == "gemini" and done.usage["fallback_reason"] == "unavailable"


def test_the_answer_says_why_another_provider_answered(fake_llm, keys):
    fake_llm.reply_for("groq", _error(openai.RateLimitError, 429, "tokens per minute (TPM): Limit 8000"))
    fake_llm.reply("Bonjour !")
    body = TestClient(main.app).post("/chat", json={"message": "Salut", "mode": "direct"}).json()
    assert body["notice"] == ("Groq is at its per-minute limit: this answer comes from Google Gemini "
                              "(gemini-flash-latest).")


def test_a_conversation_too_long_for_a_window_keeps_the_rules_and_the_last_exchanges():
    small = ModelRef("github", "openai/gpt-4.1-mini")                          # ~8 000 tokens
    old = [{"role": r, "content": "x" * 6_000} for r in ("user", "assistant") * 5]
    messages = [{"role": "system", "content": "Rules."}, *old, {"role": "user", "content": "Last question?"}]
    fitted = client.fit_to_window(messages, small, max_tokens=1_000)
    assert fitted[0]["content"] == "Rules." and fitted[-1]["content"] == "Last question?"
    assert fitted[1]["role"] == "user" and len(fitted) < len(messages)
    assert sum(len(m["content"]) for m in fitted) / client.CHARS_PER_TOKEN < 8_000 - 1_000
    assert client.fit_to_window(messages, ModelRef("groq", "openai/gpt-oss-20b")) == messages   # 131k fits
    assert client.fit_to_window(messages, ModelRef("openrouter", "some/unknown-model")) == messages


def test_a_window_error_sends_the_question_to_the_next_provider(fake_llm, keys):
    fake_llm.reply_for("groq", _error(openai.BadRequestError, 400,
                                      "This model's maximum context length is 131072 tokens"))
    fake_llm.reply("ok")
    assert asyncio.run(client.chat("rag", MESSAGES)).usage["fallback_reason"] == "too_long"
