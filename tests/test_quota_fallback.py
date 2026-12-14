"""Daily-quota fallback to the next provider, and the usage dashboard."""

import asyncio

import httpx
import openai
import pytest
from fastapi.testclient import TestClient

import backend.main as main
from src import config, settings_store, usage_store, workspace
from src.llm import client as llm
from src.llm.providers import ModelRef

MESSAGES = [{"role": "user", "content": "C'est quoi un thread ?"}]
TPD = ("Rate limit reached for model `openai/gpt-oss-20b` in organization `org_x` on tokens per day (TPD): "
       "Limit 200000, Used 199801, Requested 1200. Please try again in 7m12.5s.")
TPM = "Rate limit reached for model `openai/gpt-oss-20b` on tokens per minute (TPM): Limit 8000"


def _error(cls, status, message):
    request = httpx.Request("POST", "https://api.example/v1/chat/completions")
    return cls(message, response=httpx.Response(status, request=request), body=None)


@pytest.fixture
def keys(monkeypatch):
    """Groq and OpenRouter have a key, NVIDIA does not; Ollama comes last."""
    monkeypatch.setattr(config, "GROQ_API_KEY", "gsk_test")
    monkeypatch.setattr(config, "OPENROUTER_API_KEY", "sk-or-test")
    monkeypatch.setattr(config, "NVIDIA_API_KEY", None)


def _chat(role="rag"):
    return asyncio.run(llm.chat(role, MESSAGES))


def test_daily_quota_moves_to_the_next_provider_with_the_same_model(fake_llm, keys):
    fake_llm.reply_for("groq", _error(openai.RateLimitError, 429, TPD)).reply("Un fil d'execution.")
    completion = _chat()
    assert completion.content == "Un fil d'execution."
    assert completion.model == ModelRef("openrouter", "openai/gpt-oss-20b")
    assert completion.fallback_from == ModelRef("groq", "openai/gpt-oss-20b")
    assert completion.usage["fallback_from"] == "groq:openai/gpt-oss-20b"
    assert [r["provider"] for r in fake_llm.requests] == ["groq", "openrouter"]


def test_an_exhausted_model_is_skipped_until_its_quota_comes_back(fake_llm, keys, monkeypatch):
    fake_llm.reply_for("groq", _error(openai.RateLimitError, 429, TPD))
    _chat()
    _chat()
    assert [r["provider"] for r in fake_llm.requests] == ["groq", "openrouter", "openrouter"]
    pause = llm._exhausted[ModelRef("groq", "openai/gpt-oss-20b")] - llm.time.time()
    assert 425 < pause <= 432.5                      # "try again in 7m12.5s"
    monkeypatch.setitem(llm._exhausted, ModelRef("groq", "openai/gpt-oss-20b"), 0)   # quota back
    fake_llm.provider_replies.clear()
    _chat()
    assert fake_llm.requests[-1]["provider"] == "groq"


def test_the_chosen_order_is_followed(fake_llm, keys, monkeypatch):
    monkeypatch.setattr(config, "NVIDIA_API_KEY", "nvapi-test")
    llm.settings_store.set_preference("fallback_order", ["groq", "nvidia", "openrouter"])
    fake_llm.reply_for("groq", _error(openai.RateLimitError, 429, TPD))
    assert _chat().model.provider == "nvidia"


@pytest.mark.parametrize("error, reason", [
    (_error(openai.RateLimitError, 429, TPM), "rate"),        # per-minute limit, after the SDK's own retries
    (_error(openai.InternalServerError, 500, "upstream error"), "unavailable"),
])
def test_a_per_minute_limit_or_an_outage_also_switches_provider(fake_llm, keys, error, reason):
    fake_llm.reply_for("groq", error).reply("Un fil d'execution.")
    completion = _chat()
    assert completion.model.provider == "openrouter" and completion.usage["fallback_reason"] == reason
    assert ModelRef("groq", "openai/gpt-oss-20b") not in llm._exhausted     # not taken for a daily quota


@pytest.mark.parametrize("error", [
    _error(openai.AuthenticationError, 401, "Invalid API key"),
    _error(openai.BadRequestError, 400, "messages: field required"),
])
def test_an_error_another_provider_would_not_fix_does_not_switch(fake_llm, keys, error):
    fake_llm.reply_for("groq", error)
    with pytest.raises(type(error)):
        _chat()
    assert [r["provider"] for r in fake_llm.requests] == ["groq"]


def test_when_no_other_provider_answers_the_error_says_so(fake_llm, keys):
    llm.local_mode.allow(True)                       # the models of this computer may answer too
    fake_llm.reply_for("groq", _error(openai.RateLimitError, 429, TPD))
    fake_llm.reply_for("openrouter", _error(openai.RateLimitError, 429, "Rate limit exceeded: free-models-per-day"))
    fake_llm.reply_for("ollama", openai.APIConnectionError(request=httpx.Request("POST", "http://localhost:11434")))
    with pytest.raises(llm.QuotaExhausted):
        _chat()
    assert [r["provider"] for r in fake_llm.requests] == ["groq", "openrouter", "ollama"]


def test_evaluation_and_judge_never_switch(fake_llm, keys):
    fake_llm.reply_for("groq", _error(openai.RateLimitError, 429, TPD))
    with pytest.raises(openai.RateLimitError):
        llm.chat_sync("judge", MESSAGES)
    llm.set_fallback_enabled(False)
    with pytest.raises(openai.RateLimitError):
        _chat()
    assert {r["provider"] for r in fake_llm.requests} == {"groq"}


def test_the_answer_says_which_provider_replied(fake_llm, keys):
    fake_llm.reply_for("groq", _error(openai.RateLimitError, 429, TPD)).reply("Bonjour !")
    body = TestClient(main.app).post("/chat", json={"message": "Combien font deux et deux ?", "mode": "direct"}).json()
    assert body["answer"] == "Bonjour !" and body["model"] == "openrouter:openai/gpt-oss-20b"
    assert body["notice"] == ("Groq has used up its daily quota: this answer comes from OpenRouter "
                              "(openai/gpt-oss-20b).")


def test_no_fallback_means_a_429_with_a_plain_message(fake_llm, keys, monkeypatch):
    async def exhausted(question, thread_id, scope=None, mode="rag"):
        raise llm.QuotaExhausted("used up")

    monkeypatch.setattr(main, "ask_async", exhausted)
    response = TestClient(main.app).post("/chat", json={"message": "q"})
    assert response.status_code == 429 and "Settings" in response.json()["detail"]


# ─── Usage ───────────────────────────────────────────────

def test_usage_and_announced_quotas_are_shown(fake_llm, keys):
    fake_llm.headers = {"x-ratelimit-limit-requests": "1000", "x-ratelimit-remaining-requests": "998",
                        "x-ratelimit-reset-requests": "2m52s", "x-ratelimit-limit-tokens": "8000",
                        "x-ratelimit-remaining-tokens": "7950", "x-ratelimit-reset-tokens": "0.4s"}
    _chat()
    _chat("planner")
    fake_llm.headers = {}
    fake_llm.reply_for("groq", _error(openai.RateLimitError, 429, TPD))
    _chat()

    usage = TestClient(main.app).get("/settings/usage").json()
    rows = {(r["provider"], r["model"]): r for r in usage["days"]}
    assert rows[("groq", "openai/gpt-oss-20b")]["requests"] == 2
    assert rows[("groq", "openai/gpt-oss-20b")]["input_tokens"] == 20
    assert rows[("openrouter", "openai/gpt-oss-20b")] | {"day": None, "answer_ms": 0} == {
        "day": None, "provider": "openrouter", "model": "openai/gpt-oss-20b", "requests": 1,
        "input_tokens": 10, "output_tokens": 5, "fallbacks": 1, "answers": 1, "answers_timed": 1, "answer_ms": 0}
    (limits,) = usage["rate_limits"]
    assert limits["provider"] == "groq" and limits["remaining_requests"] == 998 and limits["limit_tokens"] == 8000


def test_a_usage_write_failure_never_breaks_the_answer(fake_llm, keys, monkeypatch):
    def broken():
        raise OSError("disk full")

    monkeypatch.setattr(usage_store, "_connect", broken)
    assert _chat().content == "ok"


# ─── Daily limit shown in the app (/health) ──────────────

def test_health_says_how_many_requests_are_left_today(fake_llm, keys):
    fake_llm.headers = {"x-ratelimit-limit-requests": "1000", "x-ratelimit-remaining-requests": "998",
                        "x-ratelimit-reset-requests": "7h12m"}
    _chat()
    llm_status = TestClient(main.app).get("/health").json()["llm"]
    assert llm_status["model"] == "groq:openai/gpt-oss-20b" and not llm_status["exhausted"]
    assert (llm_status["requests_limit"], llm_status["requests_left"]) == (1000, 998)
    assert llm_status["requests_reset_at"] is not None


def test_a_used_up_model_says_when_it_is_back_and_who_answers_meanwhile(fake_llm, keys):
    fake_llm.reply_for("groq", _error(openai.RateLimitError, 429, TPD)).reply("ok")
    _chat()
    status = llm.quota_status()
    assert status["exhausted"] and status["backup"] == "OpenRouter (openai/gpt-oss-20b)"
    back = llm.datetime.fromisoformat(status["back_at"]).timestamp() - llm.time.time()
    assert 425 < back <= 432.5                       # "try again in 7m12.5s"


def test_a_used_up_model_without_another_key_has_no_backup(fake_llm, keys, monkeypatch):
    monkeypatch.setattr(config, "OPENROUTER_API_KEY", None)
    monkeypatch.setitem(llm._exhausted, ModelRef("groq", "openai/gpt-oss-20b"), llm.time.time() + 600)
    monkeypatch.setattr(llm, "_ollama_running", lambda: False)    # no key needed, but not running
    assert llm.quota_status()["exhausted"] and llm.quota_status()["backup"] is None
    monkeypatch.setattr(llm, "_ollama_running", lambda: True)
    assert llm.quota_status()["backup"] is None            # not allowed to use this computer's models
    llm.local_mode.allow(True)
    assert llm.quota_status()["backup"].startswith("Ollama")


def test_requests_seen_before_the_reset_time_are_full_again_after_it(fake_llm, keys, monkeypatch):
    fake_llm.headers = {"x-ratelimit-limit-requests": "1000", "x-ratelimit-remaining-requests": "0",
                        "x-ratelimit-reset-requests": "0.001s"}
    _chat()
    llm.time.sleep(1.1)
    status = llm.quota_status()
    assert status["requests_left"] == 1000 and status["requests_reset_at"] is None


def test_the_models_of_this_computer_answer_only_once_allowed(fake_llm, keys):
    fake_llm.reply_for("groq", _error(openai.RateLimitError, 429, TPD))
    fake_llm.reply_for("openrouter", _error(openai.RateLimitError, 429, "Rate limit exceeded: free-models-per-day"))
    with pytest.raises(llm.QuotaExhausted):
        _chat()
    assert "ollama" not in [r["provider"] for r in fake_llm.requests]


def test_each_answer_is_timed_and_counted_apart_from_the_other_calls(fake_llm, keys, monkeypatch):
    monkeypatch.setattr(llm, "_elapsed_ms", lambda started: 1500 if started is not None else None)
    _chat("rag")                                       # an answer: 1500 ms
    _chat("planner")                                   # preparing the search: not an answer
    rows = usage_store.daily_usage(1)
    assert sum(r["requests"] for r in rows) == 2
    assert sum(r["answers"] for r in rows) == 1
    assert sum(r["answer_ms"] for r in rows) == 1500 and sum(r["answers_timed"] for r in rows) == 1


def test_usage_kept_before_durations_still_reads(tmp_path, monkeypatch):
    import sqlite3
    from contextlib import closing

    from src import settings_store
    monkeypatch.setattr(settings_store, "DB_PATH", tmp_path / "old.db")
    with closing(sqlite3.connect(tmp_path / "old.db")) as conn, conn:
        conn.execute("""CREATE TABLE llm_usage (
            owner_id TEXT NOT NULL, day TEXT NOT NULL, provider TEXT NOT NULL, model TEXT NOT NULL,
            role TEXT NOT NULL, requests INTEGER NOT NULL DEFAULT 0, input_tokens INTEGER NOT NULL DEFAULT 0,
            output_tokens INTEGER NOT NULL DEFAULT 0, fallbacks INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (owner_id, day, provider, model, role))""")
        conn.execute("INSERT INTO llm_usage VALUES ('local', date('now', 'localtime'), 'groq', 'm', 'rag', 3, 10, 20, 0)")
    row = usage_store.daily_usage(1, owner_id="local")[0]
    assert row["answers"] == 3 and row["answers_timed"] == 0 and row["answer_ms"] == 0


# ─── The server's keys, shared by the accounts ───────────

GUEST = "a" * 32         # the workspace of an account other than the computer owner's


def test_another_account_has_a_daily_share_of_the_servers_keys_and_is_told_when_it_is_used(fake_llm, keys,
                                                                                            monkeypatch):
    monkeypatch.setattr(config, "SHARED_KEY_DAILY_REQUESTS", 2)
    monkeypatch.setattr(config, "OPENROUTER_API_KEY", None)
    with workspace.using(GUEST):
        _chat()
        _chat()
        assert usage_store.shared_today() == 2 and llm.shared_left() == 0
        with pytest.raises(llm.SharedQuotaUsed, match="own key"):
            _chat()
    assert len(fake_llm.requests) == 2                         # the third call was never sent
    assert usage_store.shared_today(workspace.LOCAL) == 0       # the owner's account is never counted
    _chat()
    assert len(fake_llm.requests) == 3


def test_its_own_key_takes_over_and_is_never_counted(fake_llm, keys, monkeypatch):
    monkeypatch.setattr(config, "SHARED_KEY_DAILY_REQUESTS", 1)
    settings_store.set_api_key("openrouter", "sk-or-mine", owner_id=GUEST)
    with workspace.using(GUEST):
        _chat()
        completion = _chat()
        assert completion.model.provider == "openrouter"
        assert completion.usage["fallback_reason"] == "shared"
        _chat()
        assert usage_store.shared_today() == 1
    assert [r["provider"] for r in fake_llm.requests] == ["groq", "openrouter", "openrouter"]


def test_no_limit_when_the_setting_is_zero(fake_llm, keys, monkeypatch):
    monkeypatch.setattr(config, "SHARED_KEY_DAILY_REQUESTS", 0)
    with workspace.using(GUEST):
        assert llm.shared_left() is None
        for _ in range(3):
            _chat()
    assert len(fake_llm.requests) == 3


def test_the_429_of_a_used_share_says_what_to_do(fake_llm, keys, monkeypatch):
    async def used(question, thread_id, scope=None, mode="rag"):
        raise llm.SharedQuotaUsed("used")

    monkeypatch.setattr(main, "ask_async", used)
    response = TestClient(main.app).post("/chat", json={"message": "q"})
    assert response.status_code == 429 and "your own key" in response.json()["detail"].lower()
