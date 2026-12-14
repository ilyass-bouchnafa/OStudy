"""The user's order of models: grouping, the calls it drives, retired models, the provider's own list."""

import asyncio

import httpx
import openai
import pytest
from fastapi.testclient import TestClient

import backend.main as main
from src import config
from src.llm import client as llm
from src.llm import model_chain
from src.llm.providers import LEARNED, ModelRef

MESSAGES = [{"role": "user", "content": "C'est quoi un thread ?"}]
TPD = "Rate limit reached on tokens per day (TPD): Limit 200000. Please try again in 7m12.5s."


def _error(cls, status, message):
    request = httpx.Request("POST", "https://api.example/v1/chat/completions")
    return cls(message, response=httpx.Response(status, request=request), body=None)


@pytest.fixture
def keys(monkeypatch):
    monkeypatch.setattr(config, "GROQ_API_KEY", "gsk_test")
    monkeypatch.setattr(config, "OPENROUTER_API_KEY", "sk-or-test")
    monkeypatch.setattr(config, "NVIDIA_API_KEY", "nvapi-test")


def _chat(role="rag"):
    return asyncio.run(llm.chat(role, MESSAGES))


# ─── Grouping ────────────────────────────────────────────

def test_the_same_model_at_another_provider_joins_its_entry():
    chain = model_chain.with_model([], "groq", "openai/gpt-oss-120b")
    chain = model_chain.with_model(chain, "nvidia", "nvidia/nemotron-3.5-lightning-30b-a3b")
    chain = model_chain.with_model(chain, "cerebras", "gpt-oss-120b")
    chain = model_chain.with_model(chain, "ollama", "gpt-oss:120b")
    assert chain == [
        {"name": "gpt-oss-120b", "refs": ["groq:openai/gpt-oss-120b", "cerebras:gpt-oss-120b", "ollama:gpt-oss:120b"]},
        {"name": "nemotron-3.5-lightning-30b-a3b", "refs": ["nvidia:nvidia/nemotron-3.5-lightning-30b-a3b"]},
    ]


def test_a_model_added_again_is_renamed_not_doubled():
    chain = model_chain.with_model([], "groq", "openai/gpt-oss-20b")
    chain = model_chain.with_model(chain, "groq", "openai/gpt-oss-20b", name="Fast")
    assert chain == [{"name": "Fast", "refs": ["groq:openai/gpt-oss-20b"]}]


def test_removing_a_provider_keeps_the_order_of_the_others():
    chain = [{"name": "A", "refs": ["groq:a", "openrouter:a"]}, {"name": "B", "refs": ["groq:b"]},
             {"name": "C", "refs": ["nvidia:c"]}]
    assert model_chain.without_provider(chain, "groq") == [{"name": "A", "refs": ["openrouter:a"]},
                                                          {"name": "C", "refs": ["nvidia:c"]}]


def test_an_order_with_an_unknown_provider_is_refused():
    with pytest.raises(model_chain.ChainError, match="unknown provider"):
        model_chain.save([{"name": "X", "refs": ["nowhere:x"]}])


# ─── The calls follow the saved order ────────────────────

def test_calls_follow_the_saved_order_same_model_first(fake_llm, keys):
    model_chain.save([{"name": "Big", "refs": ["groq:openai/gpt-oss-120b", "openrouter:openai/gpt-oss-120b"]},
                      {"name": "NV", "refs": ["nvidia:nvidia/nemotron-3.5-lightning-30b-a3b"]}])
    assert llm.model_for("rag") == ModelRef("groq", "openai/gpt-oss-120b")
    fake_llm.reply_for("groq", _error(openai.RateLimitError, 429, TPD))
    fake_llm.reply_for("openrouter", _error(openai.InternalServerError, 503, "overloaded"))
    completion = _chat()
    assert completion.model == ModelRef("nvidia", "nvidia/nemotron-3.5-lightning-30b-a3b")
    assert [r["provider"] for r in fake_llm.requests] == ["groq", "openrouter", "nvidia"]


def test_a_model_without_a_key_is_skipped(fake_llm, keys, monkeypatch):
    monkeypatch.setattr(config, "GROQ_API_KEY", None)
    model_chain.save([{"name": "A", "refs": ["groq:openai/gpt-oss-20b"]},
                      {"name": "B", "refs": ["openrouter:openai/gpt-oss-20b"]}])
    assert llm.model_for("rag") == ModelRef("openrouter", "openai/gpt-oss-20b")


def test_a_retired_model_is_set_aside_and_said(fake_llm, keys):
    model_chain.save([{"name": "Old", "refs": ["nvidia:openai/gpt-oss-20b"]},
                      {"name": "New", "refs": ["groq:openai/gpt-oss-20b"]}])
    fake_llm.reply_for("nvidia", _error(openai.APIStatusError, 410, "The model 'openai/gpt-oss-20b' has reached "
                                                                     "its end of life"))
    completion = _chat()
    assert completion.model.provider == "groq" and completion.usage["fallback_reason"] == "retired"
    assert "nvidia:openai/gpt-oss-20b" in model_chain.retired()

    fake_llm.requests.clear()
    _chat()
    assert [r["provider"] for r in fake_llm.requests] == ["groq"]      # not asked again
    view = TestClient(main.app).get("/settings").json()["chain"]
    assert [r["state"] for g in view["groups"] for r in g["refs"]] == ["retired", "ready"]


def test_a_provider_asking_for_a_payment_hands_over(fake_llm, keys):
    model_chain.save([{"name": "A", "refs": ["openrouter:openai/gpt-oss-20b", "groq:openai/gpt-oss-20b"]}])
    fake_llm.reply_for("openrouter", _error(openai.APIStatusError, 402, "A payment method is required"))
    body = TestClient(main.app).post("/chat", json={"message": "Combien font deux et deux ?", "mode": "direct"}).json()
    assert body["model"] == "groq:openai/gpt-oss-20b"
    assert body["notice"].startswith("OpenRouter now asks for a payment")


def test_a_conversation_can_impose_its_model(fake_llm, keys):
    model_chain.save([{"name": "A", "refs": ["groq:openai/gpt-oss-20b"]},
                      {"name": "B", "refs": ["openrouter:meta-llama/llama-3.3-70b-instruct"]}])
    body = TestClient(main.app).post("/chat", json={"message": "Combien font deux et deux ?", "mode": "direct",
                                                    "model": "openrouter:meta-llama/llama-3.3-70b-instruct"}).json()
    assert body["model"] == "openrouter:meta-llama/llama-3.3-70b-instruct"
    assert fake_llm.requests[0]["model"] == "meta-llama/llama-3.3-70b-instruct"
    assert llm.model_for("rag") == ModelRef("groq", "openai/gpt-oss-20b")      # only for that request


def test_an_imposed_model_that_fails_hands_over_to_the_order(fake_llm, keys):
    model_chain.save([{"name": "A", "refs": ["groq:openai/gpt-oss-20b"]}])
    fake_llm.reply_for("openrouter", _error(openai.RateLimitError, 429, TPD))
    body = TestClient(main.app).post("/chat", json={"message": "Combien font deux et deux ?", "mode": "direct",
                                                    "model": "openrouter:openai/gpt-oss-20b"}).json()
    assert body["model"] == "groq:openai/gpt-oss-20b" and body["notice"]


def test_an_imposed_model_must_be_provider_model(fake_llm, keys):
    response = TestClient(main.app).post("/chat", json={"message": "Combien font deux et deux ?", "mode": "direct", "model": "gpt-4"})
    assert response.status_code == 422


# ─── Settings routes ─────────────────────────────────────

def test_without_a_saved_order_the_older_settings_make_it(fake_llm, keys):
    view = TestClient(main.app).get("/settings").json()["chain"]
    assert view["saved"] is False
    assert view["groups"][0]["refs"][0]["ref"] == str(config.RAG_LLM)


def test_a_model_is_added_beside_the_same_one_and_the_order_saved(fake_llm, keys):
    api = TestClient(main.app)
    api.put("/settings/chain", json={"groups": [{"name": "Big", "refs": ["groq:openai/gpt-oss-120b"]}]})
    view = api.post("/settings/chain/models", json={"provider": "openrouter", "model": "openai/gpt-oss-120b"}).json()
    assert view["saved"] and [r["ref"] for r in view["groups"][0]["refs"]] == [
        "groq:openai/gpt-oss-120b", "openrouter:openai/gpt-oss-120b"]
    view = api.post("/settings/chain/models", json={"provider": "nvidia", "model": "z-ai/glm-5.3-flash",
                                                    "name": "GLM"}).json()
    assert [g["name"] for g in view["groups"]] == ["Big", "GLM"]


def test_removing_a_key_takes_its_models_out_of_the_order(fake_llm, keys, monkeypatch):
    api = TestClient(main.app)
    monkeypatch.setattr(config, "OPENROUTER_API_KEY", None)
    api.put("/settings/keys/openrouter", json={"api_key": "sk-or-saved-key"})
    api.put("/settings/chain", json={"groups": [{"name": "A", "refs": ["openrouter:x", "groq:x"]},
                                                {"name": "B", "refs": ["openrouter:y"]}]})
    view = api.get("/settings").json()["chain"]
    assert [r["state"] for g in view["groups"] for r in g["refs"]] == ["ready", "ready", "ready"]
    api.delete("/settings/keys/openrouter")
    view = api.get("/settings").json()["chain"]
    assert [[r["ref"] for r in g["refs"]] for g in view["groups"]] == [["groq:x"]]


def test_the_models_list_needs_a_key(keys, monkeypatch):
    monkeypatch.setattr(config, "GEMINI_API_KEY", None)
    assert TestClient(main.app).get("/settings/providers/gemini/models").status_code == 409


# ─── The provider's own list ─────────────────────────────

class _Response:
    def __init__(self, status, data):
        self.status_code, self._data = status, data

    def raise_for_status(self):
        if self.status_code >= 400:
            request = httpx.Request("GET", "https://api.example/v1/models")
            raise httpx.HTTPStatusError("refused", request=request, response=httpx.Response(self.status_code))

    def json(self):
        return self._data


def test_the_list_keeps_chat_models_and_learns_their_window(monkeypatch):
    seen = {}

    def get(url, headers, timeout):
        seen.update(url=url, headers=headers)
        return _Response(200, {"data": [
            {"id": "z-ai/glm-5.3-flash", "context_window": 200_000},
            {"id": "nvidia/nv-embedqa-mistral-7b-v2"},
            {"id": "nvidia/llama-3.1-nemoguard-8b-topic-control"},
            {"id": "nvidia/nemotron-3.5-lightning-30b-a3b"},
        ]})

    monkeypatch.setattr(model_chain.httpx, "get", get)
    monkeypatch.setitem(LEARNED, ("nvidia", "placeholder"), None)   # LEARNED restored after the test
    listed = model_chain.list_models("nvidia", "nvapi-test")
    assert seen["url"].endswith("/models") and seen["headers"]["Authorization"] == "Bearer nvapi-test"
    assert [m["id"] for m in listed["models"]] == ["nvidia/nemotron-3.5-lightning-30b-a3b", "z-ai/glm-5.3-flash"]
    assert listed["models"][0]["known"] and listed["error"] is None
    assert ModelRef("nvidia", "z-ai/glm-5.3-flash").capabilities.context_window == 200_000
    LEARNED.pop(("nvidia", "z-ai/glm-5.3-flash"), None)


def test_gemini_names_lose_their_prefix_and_openrouter_says_what_is_free(monkeypatch):
    monkeypatch.setattr(model_chain.httpx, "get", lambda url, headers, timeout: _Response(200, {"data": [
        {"id": "models/gemini-2.5-flash"}, {"id": "models/gemini-2.5-flash-image"}]}))
    assert [m["id"] for m in model_chain.list_models("gemini", "key")["models"]] == ["gemini-2.5-flash"]
    monkeypatch.setattr(model_chain.httpx, "get", lambda url, headers, timeout: _Response(200, {"data": [
        {"id": "a/paid", "pricing": {"prompt": "0.000001", "completion": "0.000002"}},
        {"id": "b/free:free", "pricing": {"prompt": "0", "completion": "0"}}]}))
    models = model_chain.list_models("openrouter", "key")["models"]
    assert [(m["id"], m["free"]) for m in models] == [("b/free:free", True), ("a/paid", False)]


def test_a_refused_list_gives_the_known_models_and_why(monkeypatch):
    monkeypatch.setattr(model_chain.httpx, "get", lambda url, headers, timeout: _Response(401, {}))
    listed = model_chain.list_models("groq", "bad-key")
    assert listed["error"] == "The provider rejected the API key."
    assert "openai/gpt-oss-20b" in [m["id"] for m in listed["models"]]


# ─── What the Test button says ───────────────────────────

@pytest.mark.parametrize("error, said", [
    (_error(openai.APIStatusError, 402, "You need a subscription"), "payment method or a subscription"),
    (_error(openai.APIStatusError, 410, "The model has reached its end of life"), "no longer offered"),
    (_error(openai.InternalServerError, 503, "high demand"), "overloaded"),
    (openai.APITimeoutError(request=httpx.Request("POST", "https://api.example")), "did not answer in time"),
])
def test_the_test_button_says_what_happened_in_plain_words(fake_llm, keys, error, said):
    fake_llm.reply_for("groq", error)
    result = llm.check_provider("groq")
    assert not result["ok"] and said in result["message"]


def test_a_provider_without_a_list_says_to_type_the_name(monkeypatch):
    class Plain(_Response):
        def json(self):
            raise ValueError("Expecting value")
    monkeypatch.setattr(model_chain.httpx, "get", lambda url, headers, timeout: Plain(200, None))
    listed = model_chain.list_models("github", "token")
    assert "type the name" in listed["error"] and listed["models"][0]["id"] == "openai/gpt-4.1-mini"
