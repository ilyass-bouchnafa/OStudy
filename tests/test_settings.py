"""Settings page: encrypted API keys, model per role, fallback order."""

import asyncio
import logging

import httpx
import openai
import pytest
from fastapi.testclient import TestClient
from langchain_core.messages import HumanMessage

import backend.main as main
from src import config, settings_store
from src.generation import llm_call
from src.llm import client as llm
from src.llm.client import _make_client as real_make_client
from src.llm.providers import PROVIDERS

KEY = "gsk_TestKey0123456789abcdefXYZ9"


@pytest.fixture
def api():
    return TestClient(main.app)


# ─── API keys ────────────────────────────────────────────

def test_a_saved_key_is_never_sent_back_nor_stored_in_clear(api, caplog):
    with caplog.at_level(logging.DEBUG):
        saved = api.put("/settings/keys/groq", json={"api_key": KEY})
        listed = api.get("/settings")
    assert saved.status_code == 200 and listed.status_code == 200
    assert KEY not in saved.text and KEY not in listed.text and KEY not in caplog.text
    groq = next(p for p in listed.json()["providers"] if p["name"] == "groq")
    assert groq["key_source"] == "settings" and groq["key_hint"] == "gsk_…XYZ9"
    assert KEY.encode() not in settings_store.DB_PATH.read_bytes()      # encrypted on disk
    assert settings_store.get_api_key("groq") == KEY


def test_the_saved_key_takes_over_from_env_and_env_is_the_fallback(api, monkeypatch):
    monkeypatch.setattr(config, "GROQ_API_KEY", "gsk_from_env_file_0000")
    assert llm.key_source("groq") == "env"
    api.put("/settings/keys/groq", json={"api_key": KEY})
    assert real_make_client("groq", False).api_key == KEY
    status = api.delete("/settings/keys/groq").json()
    assert status["key_source"] == "env" and status["key_hint"] == "gsk_…0000"
    assert real_make_client("groq", False).api_key == "gsk_from_env_file_0000"


def test_a_key_change_applies_to_the_next_call_without_restart(api, fake_llm, monkeypatch):
    monkeypatch.setattr(config, "OPENROUTER_API_KEY", None)
    api.put("/settings/models", json={"models": {"rag": "openrouter:openai/gpt-oss-20b"}})
    with pytest.raises(llm.ProviderNotConfigured):
        llm._api_key("openrouter")
    api.put("/settings/keys/openrouter", json={"api_key": "sk-or-v1-0123456789"})
    assert llm._api_key("openrouter") == "sk-or-v1-0123456789"


def test_a_key_saved_with_another_encryption_key_is_ignored(caplog, tmp_path, monkeypatch):
    settings_store.set_api_key("groq", KEY)
    monkeypatch.setattr(settings_store, "KEY_PATH", tmp_path / "other.key")
    with caplog.at_level(logging.WARNING):
        assert settings_store.get_api_key("groq") is None
    assert "cannot be decrypted" in caplog.text


@pytest.mark.parametrize("method, url, payload, status", [
    ("put", "/settings/keys/unknown", {"api_key": KEY}, 422),          # unknown provider
    ("put", "/settings/keys/groq", {"api_key": "short"}, 422),
    ("put", "/settings/keys/groq", {"api_key": "gsk with spaces inside"}, 422),
    ("put", "/settings/keys/ollama", {"api_key": KEY}, 400),             # no key for Ollama
])
def test_invalid_key_requests_are_rejected(api, method, url, payload, status):
    assert getattr(api, method)(url, json=payload).status_code == status


def test_testing_a_key_makes_one_tiny_call(api, fake_llm):
    fake_llm.reply("OK")
    result = api.post("/settings/keys/groq/test", json={"api_key": KEY}).json()
    assert result["ok"] and result["model"] == "openai/gpt-oss-20b" and result["latency_ms"] >= 0
    assert fake_llm.requests[0]["max_tokens"] == 16


def test_a_rejected_key_is_reported_without_echoing_it(api, fake_llm):
    response = httpx.Response(401, request=httpx.Request("POST", "https://api.groq.com/openai/v1/chat"))
    fake_llm.reply(openai.AuthenticationError(f"Invalid API Key {KEY}", response=response, body=None))
    result = api.post("/settings/keys/groq/test", json={"api_key": KEY}).json()
    assert result == {"ok": False, "model": "openai/gpt-oss-20b", "message": "The provider rejected the API key.",
                      "latency_ms": None}


def test_provider_error_text_is_returned_without_the_key(api, fake_llm):
    response = httpx.Response(404, request=httpx.Request("POST", "http://localhost:11434/v1/chat"))
    fake_llm.reply(openai.NotFoundError("not found", response=response,
                                        body={"message": f"model 'gpt-oss:20b' not found ({KEY})"}))
    result = api.post("/settings/keys/ollama/test", json={"api_key": KEY}).json()
    assert not result["ok"] and "model 'gpt-oss:20b' not found" in result["message"] and KEY not in result["message"]


# ─── Model per role ──────────────────────────────────────

def test_a_model_change_applies_to_the_next_answer_without_restart(api, fake_llm):
    roles = api.put("/settings/models", json={"models": {"rag": "ollama:gpt-oss:20b"}}).json()
    by_role = {r["role"]: r for r in roles}
    assert by_role["rag"] == {"role": "rag", "label": by_role["rag"]["label"], "model": "ollama:gpt-oss:20b",
                              "source": "settings", "reasoning": None, "reasoning_default": "medium",
                              "reasoning_supported": True}
    assert by_role["planner"]["model"] == "ollama:gpt-oss:20b" and by_role["planner"]["source"] == "default"

    asyncio.run(llm_call.call_llm([HumanMessage(content="Bonjour")]))
    assert fake_llm.requests[-1]["provider"] == "ollama" and fake_llm.requests[-1]["model"] == "gpt-oss:20b"

    api.put("/settings/models", json={"models": {"rag": ""}})
    asyncio.run(llm_call.call_llm([HumanMessage(content="Bonjour")]))
    assert fake_llm.requests[-1]["provider"] == "groq" and fake_llm.requests[-1]["model"] == "openai/gpt-oss-20b"


def test_each_role_can_have_its_own_model(api, fake_llm):
    api.put("/settings/models", json={"models": {"direct": "nvidia:meta/llama-3.3-70b-instruct"}})
    asyncio.run(llm_call.call_llm([HumanMessage(content="Bonjour")], role="direct"))
    asyncio.run(llm_call.call_llm([HumanMessage(content="Bonjour")]))
    assert [(r["provider"], r["model"]) for r in fake_llm.requests] == [
        ("nvidia", "meta/llama-3.3-70b-instruct"), ("groq", "openai/gpt-oss-20b")]


@pytest.mark.parametrize("models", [{"rag": "gpt-oss-20b"}, {"rag": "azure:gpt-5"}, {"judge": "groq:x"}])
def test_invalid_role_models_are_rejected(api, models):
    assert api.put("/settings/models", json={"models": models}).status_code == 422
    assert llm.stored_model("rag") is None


# ─── Fallback and calibrated settings ────────────────────

def test_fallback_order_is_saved_and_completed(api):
    assert api.get("/settings").json()["fallback_order"] == llm.DEFAULT_FALLBACK_ORDER
    saved = api.put("/settings/fallback", json={"order": ["ollama", "groq"]}).json()
    assert saved["order"][:3] == ["ollama", "groq", "cerebras"] and len(saved["order"]) == len(PROVIDERS)
    assert api.put("/settings/fallback", json={"order": ["groq", "groq"]}).status_code == 422


def test_each_backup_provider_can_answer_with_a_chosen_model(api):
    body = {"order": ["groq", "mistral"], "models": {"mistral": "mistral-medium-latest", "gemini": ""}}
    assert api.put("/settings/fallback", json=body).json()["models"] == {"mistral": "mistral-medium-latest"}
    assert api.get("/settings").json()["fallback_models"] == {"mistral": "mistral-medium-latest"}
    wrong = api.put("/settings/fallback", json={"order": ["groq"], "models": {"mistral": "gpt-9"}})
    assert wrong.status_code == 422 and "mistral:gpt-9" in wrong.json()["detail"]


def test_the_reasoning_level_of_a_role_is_chosen_in_settings(api, fake_llm):
    roles = {r["role"]: r for r in api.get("/settings").json()["roles"]}
    assert roles["planner"]["reasoning_default"] == "low" and roles["direct"]["reasoning"] is None
    api.put("/settings/models", json={"reasoning": {"direct": "high"}})
    api.post("/chat", json={"message": "Combien font deux et deux ?", "mode": "direct"})
    assert fake_llm.requests[-1]["reasoning_effort"] == "high"
    api.put("/settings/models", json={"reasoning": {"direct": None}})
    api.post("/chat", json={"message": "Combien font deux et deux ?", "mode": "direct"})
    assert fake_llm.requests[-1]["reasoning_effort"] == config.LLM_REASONING_EFFORT


def test_measured_settings_are_shown_but_cannot_be_changed(api):
    advanced = {a["name"]: a["value"] for a in api.get("/settings").json()["advanced"]}
    assert advanced["Refusal threshold"] == config.REFUSAL_THRESHOLD
    assert advanced["Embedding model"] == config.EMBEDDING_MODEL
    assert api.put("/settings/advanced", json={}).status_code in (404, 405)
