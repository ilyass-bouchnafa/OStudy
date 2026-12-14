"""
src/llm/client.py

Single gateway of every LLM call: RAG answer, Direct mode, search planner,
evaluation judge, injection classifier.

Each call names a ROLE; the model of the role (provider + name) and the API
key come from the settings of the interface (src/settings_store.py), else from
.env (src/config.py): a change applies to the next call, without a restart.
The client is the openai SDK pointed at the provider's URL, one per provider
and per mode (synchronous / asynchronous). The parameters a model does not
support (reasoning effort, JSON mode) are left out according to its
capabilities (src/llm/providers.py) instead of causing a 400 error.

Fallback: the roles of the interface (rag, planner, direct) follow the user's
order of models (src/llm/model_chain.py: each model, then its other
providers); a model that cannot answer (daily quota, per-minute limit, outage,
payment required, retired model, conversation too long) hands over to the next
one, and the answer says so. A conversation can impose its model (prefer()):
it is tried first. The judge and the classifier never fall back: an evaluation
measures a fixed model.
Each successful call is counted (src/usage_store.py).
"""

import json
import logging
import re
import threading
import time
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Callable, Optional, Union

import httpx
import openai
from openai import AsyncOpenAI, OpenAI

from src import config, settings_store, usage_store, workspace
from src.llm import local_mode, model_chain
from src.llm.providers import PROVIDERS, ModelRef, parse_model_ref, same_model

logger = logging.getLogger(__name__)

# Role -> fallback setting in src/config.py (None = follows the "rag" role)
ROLES = {
    "rag": "RAG_LLM",
    "tutor": "TUTOR_LLM",
    "direct": "DIRECT_LLM",
    "planner": "PLANNER_LLM",
    "judge": "JUDGE_LLM",
    "guard": "INJECTION_CLASSIFIER_LLM",
}
# Roles that can be set in the interface (the judge and the classifier stay in .env)
USER_ROLES = ("rag", "tutor", "planner", "direct")
REASONING_LEVELS = ("low", "medium", "high")


class ProviderNotConfigured(RuntimeError):
    """Provider chosen without an API key: our own message, can be shown as it is."""


class QuotaExhausted(RuntimeError):
    """Daily quota used up, and no backup provider answered."""


class SharedQuotaUsed(RuntimeError):
    """This account used its share of the server's keys for today, and none of its own keys answered."""


def stored_model(role: str) -> Optional[ModelRef]:
    """Model chosen in the interface for this role, if there is one (and if it is valid)."""
    if role not in USER_ROLES:
        return None
    spec = settings_store.get_preference(f"model.{role}")
    if not spec:
        return None
    try:
        return parse_model_ref(spec)
    except ValueError:
        logger.warning("ignoring the stored model of role %s: %r is not provider:model", role, spec)
        return None


# The model a conversation imposes for the current request (POST /chat with "model")
_preferred: ContextVar[Optional[ModelRef]] = ContextVar("preferred_model", default=None)


def prefer(ref: Optional[ModelRef]):
    """For the rest of this request (and the tasks it starts): this model first. Returns the token of reset()."""
    return _preferred.set(ref)


def reset_preferred(token) -> None:
    _preferred.reset(token)


def _legacy_model(role: str) -> ModelRef:
    ref = stored_model(role) or getattr(config, ROLES[role])
    return ref if ref is not None else _legacy_model("rag")


def model_for(role: str) -> ModelRef:
    """
    Roles of the interface: local mode's model (src/llm/local_mode.py), else the
    model the conversation imposes, else the first model of the user's order that
    can answer (a key, not retired), else the older settings (.env). The judge and
    the classifier: their own model of .env.
    """
    if role in USER_ROLES:
        local = local_mode.served_model()
        if local:
            return ModelRef("ollama", local)
        preferred = _preferred.get()
        if preferred is not None:
            return preferred
        if model_chain.saved() is not None:
            refs = chain_refs()
            ready = _ready(refs)
            if ready or refs:
                return (ready or refs)[0]
    return _legacy_model(role)


def chain() -> list[dict]:
    """The order of the models: the one saved by the user, else the one the older settings make."""
    saved = model_chain.saved()
    return saved if saved is not None else derived_chain()


def derived_chain() -> list[dict]:
    """
    Before the user saves an order: the model of the answers, then for each
    provider with a key (in the older provider order, Ollama last) the model it
    would answer with (Ollama only with the user's permission). The calls keep exactly that order: a model joins the
    entry before it only when it is the same model, else it is a new entry.
    """
    primary = _legacy_model("rag")
    result = [{"name": model_chain.default_name(primary.model), "refs": [str(primary)]}]
    for provider in fallback_order():
        if provider == primary.provider or key_source(provider) is None:
            continue
        if provider == "ollama" and not local_mode.allowed():
            continue
        backup = backup_model(primary, provider)
        last = result[-1]
        if model_chain.canonical(parse_model_ref(last["refs"][0]).model) == model_chain.canonical(backup.model):
            last["refs"].append(str(backup))
        else:
            result.append({"name": model_chain.default_name(backup.model), "refs": [str(backup)]})
    return result


def chain_refs() -> list[ModelRef]:
    return [parse_model_ref(r) for group in chain() for r in group["refs"]]


def _ready(refs: list[ModelRef]) -> list[ModelRef]:
    """The ones that can be called: a key (or none needed), not retired by their provider."""
    retired = model_chain.retired()
    local = local_mode.allowed()
    return [r for r in refs if str(r) not in retired and key_source(r.provider) is not None
            and (r.provider != "ollama" or local)]


def stored_reasoning(role) -> Optional[str]:
    """Reasoning level chosen in Settings for a role of the interface, if any."""
    if not isinstance(role, str) or role not in USER_ROLES:
        return None
    level = settings_store.get_preference(f"reasoning.{role}")
    return level if level in REASONING_LEVELS else None


def reasoning_default(role: str) -> str:
    """The level a role uses without a choice: the search planning asks for low, the answers for .env's."""
    return "low" if role == "planner" else config.LLM_REASONING_EFFORT


def key_source(provider: str) -> Optional[str]:
    """Where the key in use comes from: "settings" (interface), "env" (.env), "none" (no key needed) or None."""
    setting = PROVIDERS[provider].api_key_setting
    if setting is None:
        return "none"
    if settings_store.get_api_key(provider):
        return "settings"
    return "env" if getattr(config, setting, None) else None


def _api_key(provider: str) -> str:
    setting = PROVIDERS[provider].api_key_setting
    if setting is None:
        return "local"  # Ollama checks none, the SDK requires one
    key = settings_store.get_api_key(provider) or getattr(config, setting, None)
    if not key:
        raise ProviderNotConfigured(f"No API key for {PROVIDERS[provider].label}: add it in Settings "
                                    f"or set {setting}.")
    return key


def _base_url(provider: str) -> str:
    return config.OLLAMA_BASE_URL if provider == "ollama" else PROVIDERS[provider].base_url


def _make_client(provider: str, asynchronous: bool, api_key: Optional[str] = None):
    cls = AsyncOpenAI if asynchronous else OpenAI
    return cls(api_key=api_key or _api_key(provider), base_url=_base_url(provider))


_clients: dict = {}
_lock = threading.Lock()
_warned: set = set()


def get_client(provider: str, asynchronous: bool = True):
    """One client per key: two accounts with their own keys never share a client."""
    try:
        api_key = _api_key(provider)
    except ProviderNotConfigured:
        api_key = None          # _make_client says it (a test's fake client needs no key)
    with _lock:
        key = (provider, asynchronous, api_key)
        if key not in _clients:
            _clients[key] = _make_client(provider, asynchronous, api_key)
        return _clients[key]


def reset_clients() -> None:
    """To be called when a key or a URL changes: the next calls create the clients again."""
    with _lock:
        _clients.clear()


def request_kwargs(ref: ModelRef, messages: list[dict], *, temperature: Optional[float] = None,
                   reasoning_effort: Optional[str] = None, json_mode: bool = False,
                   max_tokens: Optional[int] = None) -> dict:
    """
    Arguments of chat.completions.create, limited to what the model accepts.
    max_tokens: cap of the output (reasoning included). OpenRouter reserves the
    credit of the cap BEFORE the call: without one, it reserves the rest of the
    context (~17,000 tokens) and refuses (402) an almost empty account.
    """
    caps = ref.capabilities
    if not ref.known and ref not in _warned:
        _warned.add(ref)
        logger.warning("model %s is not in the registry: reasoning effort and JSON mode are not sent", ref)
    kwargs = {"model": ref.model, "messages": fit_to_window(for_provider(messages, ref), ref, max_tokens)}
    if temperature is not None:
        kwargs["temperature"] = temperature
    if reasoning_effort and caps.reasoning_effort:
        if PROVIDERS[ref.provider].reasoning_style == "reasoning_object":
            kwargs["extra_body"] = {"reasoning": {"effort": reasoning_effort}}
        else:
            kwargs["reasoning_effort"] = reasoning_effort
    if caps.thinking_switch:
        kwargs["extra_body"] = {"chat_template_kwargs": {"enable_thinking": False}}
    if json_mode and caps.json_mode:
        kwargs["response_format"] = {"type": "json_object"}
    if max_tokens:
        kwargs["max_tokens"] = max_tokens
    return kwargs


# A message marked so (what OStudy knows about the student) reaches only a provider that does not
# train on the data (Provider.no_training): joined to the system prompt there, left out elsewhere,
# so a switch to another provider drops it too.
# With the value LAST, it is joined to the end of the last message instead: a small model follows what it reads last.
NO_TRAINING_ONLY, LAST = "no_training_only", "last"


def for_provider(messages: list[dict], ref: ModelRef) -> list[dict]:
    marked = [m for m in messages if m.get(NO_TRAINING_ONLY)]
    if not marked:
        return messages
    kept = [m for m in messages if not m.get(NO_TRAINING_ONLY)]
    provider = PROVIDERS.get(ref.provider)
    if not (provider and provider.no_training):
        return kept
    private = [m["content"] for m in marked if m[NO_TRAINING_ONLY] != LAST]
    last = [m["content"] for m in marked if m[NO_TRAINING_ONLY] == LAST]
    if last and kept:
        kept = [*kept[:-1], {**kept[-1], "content": "\n\n".join([kept[-1]["content"], *last])}]
    if not private:
        return kept
    if kept and kept[0]["role"] == "system":
        return [{**kept[0], "content": "\n\n".join([kept[0]["content"], *private])}, *kept[1:]]
    return [{"role": "system", "content": "\n\n".join(private)}, *kept]


CHARS_PER_TOKEN = 3.0     # French text is ~3.5 characters a token: an estimate on the safe side
_RESERVED_OUTPUT = 1024   # when no output cap is given


def _estimate(message: dict) -> float:
    return len(str(message.get("content") or "")) / CHARS_PER_TOKEN + 4


def fit_to_window(messages: list[dict], ref: ModelRef, max_tokens: Optional[int] = None) -> list[dict]:
    """
    The conversation as it fits in this model's window: the instructions (system)
    and the last message are kept, the oldest exchanges go first. Only for a
    model whose window is known; a model that cannot take even that refuses
    the call, and the next provider is tried.
    """
    if not ref.known:
        return messages
    budget = ref.capabilities.context_window - (max_tokens or _RESERVED_OUTPUT)
    if sum(map(_estimate, messages)) <= budget:
        return messages
    head = messages[:1] if messages and messages[0].get("role") == "system" else []
    middle, last = messages[len(head):-1], messages[-1:]
    fixed = sum(map(_estimate, head + last))
    while middle and fixed + sum(map(_estimate, middle)) > budget:
        middle = middle[1:]
        while middle and middle[0].get("role") == "assistant":     # start again on a question
            middle = middle[1:]
    dropped = len(messages) - len(head) - len(middle) - len(last)
    if dropped:
        logger.info("%d oldest message(s) left out to fit the window of %s", dropped, ref)
    return head + middle + last


def _usage(response) -> dict:
    """Tokens used; reasoning_tokens (billed as output) when the provider gives them."""
    usage = getattr(response, "usage", None)
    if usage is None:
        return {"input_tokens": None, "output_tokens": None, "total_tokens": None, "reasoning_tokens": None}
    details = getattr(usage, "completion_tokens_details", None)
    return {
        "input_tokens": usage.prompt_tokens,
        "output_tokens": usage.completion_tokens,
        "total_tokens": usage.total_tokens,
        "reasoning_tokens": getattr(details, "reasoning_tokens", None),
    }


# ─── Fallback when a quota is used up ────────────────────

# Same models first (gpt-oss), then the others; only providers with a key are tried
DEFAULT_FALLBACK_ORDER = ["groq", "cerebras", "sambanova", "openrouter", "nvidia", "mistral", "gemini", "github",
                          "ollama"]
_fallback_enabled = True
_exhausted: dict[ModelRef, float] = {}   # model -> time (time.time) when it can be tried again
# Short pauses (per-minute limit, provider down): model -> (until, reason); not a used-up daily quota
_paused: dict[ModelRef, tuple[float, str]] = {}
_DEFAULT_PAUSE_S = 600
RATE_PAUSE_S = 60            # per-minute limit without an announced wait
RATE_PAUSE_MAX_S = 300
UNAVAILABLE_PAUSE_S = 120    # 5xx, timeout, connection refused
PAYMENT_PAUSE_S = 6 * 3600   # 402: asked again a few times a day, in case a payment method was added
_TRY_AGAIN = re.compile(r"try again in\s+(?:(\d+)h)?\s*(?:(\d+)m)?\s*(?:([\d.]+)s)?", re.IGNORECASE)


def set_fallback_enabled(enabled: bool) -> None:
    """The evaluation turns it off: a fallback would silently change the measured model."""
    global _fallback_enabled
    _fallback_enabled = enabled


def fallback_order() -> list[str]:
    stored = settings_store.get_preference("fallback_order") or []
    order = [p for p in stored if p in PROVIDERS]
    return order + [p for p in DEFAULT_FALLBACK_ORDER if p not in order]


def fallback_models() -> dict[str, str]:
    """Model chosen in Settings for each backup provider, used when it does not offer the same model."""
    stored = settings_store.get_preference("fallback_models") or {}
    return {p: m for p, m in stored.items() if p in PROVIDERS and isinstance(m, str) and m.strip()}


def backup_model(ref: ModelRef, provider: str) -> ModelRef:
    """
    The model a backup provider answers with: the same model when it offers it,
    else the one chosen in Settings, else (Ollama) the one prepared for local
    mode, else its first model.
    """
    same = same_model(ref, provider)
    if same:
        return same
    chosen = fallback_models().get(provider)
    if chosen:
        return ModelRef(provider, chosen)
    if provider == "ollama":
        prepared = local_mode.prepared_model()
        if prepared:
            return ModelRef(provider, prepared)
    return ModelRef(provider, next(iter(PROVIDERS[provider].models)))


def models_of(provider: str, api_key: Optional[str] = None) -> dict:
    """The chat models the provider offers now (its own list, read with the key given or in use)."""
    return model_chain.list_models(provider, api_key or _key_or_none(provider))


# Over the model's window (a 400). Not Groq's 413 "Request too large" (a per-minute
# token limit): the study tools split such a request themselves (src/generation/study.py).
_TOO_LONG = re.compile(r"context.{0,20}(length|window)|maximum.{0,40}tokens|tokens.{0,40}exceed|"
                       r"reduce the length|too long", re.IGNORECASE)


def failure_reason(error: Exception) -> Optional[str]:
    """
    Why a provider did not answer, when another one can: "daily" (quota of the
    day), "rate" (per-minute limit, after the SDK's own retries), "unavailable"
    (5xx, timeout, unreachable), "too_long" (the conversation is over its
    window), "retired" (the model is gone there: 410, or 404 naming the model),
    "payment" (402: a payment method or a subscription is asked).
    None: an error another provider would not fix (key, request).
    """
    if is_daily_quota(error):
        return "daily"
    if isinstance(error, openai.RateLimitError):
        return "rate"
    if isinstance(error, (openai.APIConnectionError, openai.InternalServerError)):
        return "unavailable"
    status = getattr(error, "status_code", None)
    if status == 410 or (status == 404 and re.search(r"model", str(error), re.IGNORECASE)):
        return "retired"
    if status == 402:
        return "payment"
    if isinstance(status, int) and status >= 500:
        return "unavailable"
    if status in (400, 422) and _TOO_LONG.search(str(error)):
        return "too_long"
    return None


def is_daily_quota(error: Exception) -> bool:
    """429 of the DAILY quota (Groq: TPD / RPD; OpenRouter: free-models-per-day)."""
    text = str(error).lower()
    return any(marker in text for marker in ("per day", "per-day", "(tpd)", "(rpd)", "daily"))


def _pause_s(error: Exception) -> float:
    """Delay before trying an exhausted model again: the one the provider announces, else 10 min."""
    match = _TRY_AGAIN.search(str(error))
    if match and any(match.groups()):
        h, m, sec = match.groups()
        return int(h or 0) * 3600 + int(m or 0) * 60 + float(sec or 0)
    response = getattr(error, "response", None)
    retry_after = response.headers.get("retry-after") if response is not None else None
    try:
        return float(retry_after) if retry_after else _DEFAULT_PAUSE_S
    except ValueError:
        return _DEFAULT_PAUSE_S


# A quota belongs to a key: the keys of .env (and of the local account) share
# _exhausted / _paused; an account's own key has its own books.
_other_books: dict[str, tuple[dict, dict]] = {}


def _holder(provider: str) -> str:
    if workspace.is_local() or key_source(provider) != "settings":
        return workspace.LOCAL
    return workspace.current()


def _books(ref: ModelRef) -> tuple[dict, dict]:
    """(exhausted, paused) for the key that serves this model now."""
    holder = _holder(ref.provider)
    if holder == workspace.LOCAL:
        return _exhausted, _paused
    return _other_books.setdefault(holder, ({}, {}))


def _available(ref: ModelRef) -> bool:
    exhausted, paused_book = _books(ref)
    now = time.time()
    until = exhausted.get(ref)
    if until is not None and until > now:
        return False
    exhausted.pop(ref, None)
    paused = paused_book.get(ref)
    if paused is not None and paused[0] > now:
        return False
    paused_book.pop(ref, None)
    return True


def _skip_reason(ref: ModelRef) -> Optional[str]:
    """Why a model is skipped for now (it failed on an earlier question)."""
    exhausted, paused_book = _books(ref)
    if ref in exhausted:
        return "daily"
    paused = paused_book.get(ref)
    return paused[1] if paused else None


def _candidates(role, ref: ModelRef) -> list[ModelRef]:
    """The role's model, then the user's order of models (those with a key, not retired, not set aside)."""
    if local_mode.enabled():
        return [ref]          # local mode: nothing is ever sent to another provider
    retired = model_chain.retired()
    candidates = [ref] if _available(ref) and str(ref) not in retired else []
    if _fallback_enabled and role in USER_ROLES:
        for other in _ready(chain_refs()):
            if other != ref and other not in candidates and _available(other):
                candidates.append(other)
    return candidates or [ref]


_DURATION = re.compile(r"^(?:(\d+)h)?(?:(\d+)m)?(?:([\d.]+)s)?$")


def _seconds(duration: Optional[str]) -> Optional[float]:
    """"7h12m3.5s", "2m59.56s", "0.4s" (provider headers) -> seconds."""
    match = _DURATION.match((duration or "").strip())
    if not duration or not match or not any(match.groups()):
        return None
    h, m, sec = match.groups()
    return int(h or 0) * 3600 + int(m or 0) * 60 + float(sec or 0)


_ollama_seen: tuple = (0.0, False)   # (when, running)
_OLLAMA_CHECK_S = 60


def _ollama_running() -> bool:
    """
    Ollama needs no key, so it is always a backup on paper: it is announced
    only if it answers (asked at most once a minute, only when a quota is used up).
    """
    global _ollama_seen
    when, running = _ollama_seen
    if time.time() - when > _OLLAMA_CHECK_S:
        try:
            httpx.get(f"{_base_url('ollama').rstrip('/')}/models", timeout=0.5).raise_for_status()
            running = True
        except Exception:
            running = False
        _ollama_seen = (time.time(), running)
    return running


def ollama_running() -> bool:
    return _ollama_running()


def quota_status(role: str = "rag") -> dict:
    """
    Daily limit of the answer model, for the app: used up (a 429 of the daily
    quota) and until when, the provider that answers instead, and the requests
    left today when the provider says it in its headers (Groq).
    """
    primary = model_for(role)
    until = _books(primary)[0].get(primary)
    exhausted = until is not None and until > time.time()
    backup = next((c for c in _candidates(role, primary)
                   if c != primary and (c.provider != "ollama" or _ollama_running())), None) if exhausted else None
    status = {
        "model": str(primary), "provider": PROVIDERS[primary.provider].label, "exhausted": exhausted,
        "back_at": datetime.fromtimestamp(until, timezone.utc).isoformat() if exhausted else None,
        "backup": f"{PROVIDERS[backup.provider].label} ({backup.model})" if backup else None,
        "requests_limit": None, "requests_left": None, "requests_reset_at": None,
    }
    seen = next((r for r in usage_store.rate_limits()
                 if r["provider"] == primary.provider and r["model"] == primary.model), None)
    if seen and seen["limit_requests"]:
        wait = _seconds(seen["reset_requests"])
        observed = datetime.fromisoformat(seen["observed_at"])
        reset_at = observed + timedelta(seconds=wait) if wait is not None else None
        # Seen before its reset time: what was left then; after it, the whole quota again
        refilled = reset_at is not None and reset_at <= datetime.now(timezone.utc)
        status.update(requests_limit=seen["limit_requests"],
                      requests_left=seen["limit_requests"] if refilled else seen["remaining_requests"],
                      requests_reset_at=None if refilled or reset_at is None else reset_at.isoformat())
    return status


# ─── Calls ───────────────────────────────────────────────

@dataclass
class Completion:
    content: str
    usage: dict
    model: ModelRef
    fallback_from: Optional[ModelRef] = None   # model of the role, if another one answered in its place


def on_shared_key(provider: str) -> bool:
    """True when this call would use a key of the server (.env) for an account other than the owner's."""
    return not workspace.is_local() and key_source(provider) == "env"


def shared_left() -> Optional[int]:
    """Calls this account may still make today with the server's keys; None without a limit."""
    if not config.SHARED_KEY_DAILY_REQUESTS or workspace.is_local():
        return None
    return max(0, config.SHARED_KEY_DAILY_REQUESTS - usage_store.shared_today())


def _client_for(ref: ModelRef, asynchronous: bool, max_retries: Optional[int], timeout: Optional[float]):
    if on_shared_key(ref.provider) and shared_left() == 0:
        raise SharedQuotaUsed(f"Today's share of the server's {PROVIDERS[ref.provider].label} key is used up "
                              "for this account.")
    client = get_client(ref.provider, asynchronous)
    options = {k: v for k, v in (("max_retries", max_retries), ("timeout", timeout)) if v is not None}
    return client.with_options(**options) if options else client


def _stream_usage(ref: ModelRef) -> dict:
    """Ask for the token count at the end of a stream where the provider documents it."""
    return {"stream_options": {"include_usage": True}} if PROVIDERS[ref.provider].stream_usage else {}


def _finish(role, ref: ModelRef, primary: ModelRef, raw, fallback_reason: Optional[str] = None,
            started: Optional[float] = None) -> Completion:
    response = raw.parse()
    choice = response.choices[0]
    content = without_thinking(choice.message.content or "")
    return _completion(role, ref, primary, content, response, raw.headers, getattr(choice, "finish_reason", None),
                       fallback_reason, started)


def _elapsed_ms(started: Optional[float]) -> Optional[int]:
    return round((time.monotonic() - started) * 1000) if started is not None else None


_THINKING = re.compile(r"^\s*<think>.*?(?:</think>\s*|$)", re.DOTALL)


def without_thinking(text: str) -> str:
    """
    Some local models (qwen3) write their reasoning first, between <think> and
    </think>, in the answer itself: never shown nor kept. While it is being
    written (no </think> yet), nothing is left.
    """
    return _THINKING.sub("", text, count=1) if text.lstrip().startswith("<think>") else text


def _completion(role, ref: ModelRef, primary: ModelRef, content: str, response, headers,
                finish_reason: Optional[str] = None, fallback_reason: Optional[str] = None,
                started: Optional[float] = None) -> Completion:
    """
    Counts the call (src/usage_store.py), says when another provider answered in
    place of the role's, and when the output was cut at its cap (truncated).
    """
    fallback_from = primary if ref != primary else None
    usage = {**_usage(response), "model": str(ref), "fallback_from": str(fallback_from) if fallback_from else None,
             "fallback_reason": fallback_reason if fallback_from else None, "truncated": finish_reason == "length"}
    usage_store.record(ref.provider, ref.model, role if isinstance(role, str) else "custom", usage,
                       headers=headers, fallback=fallback_from is not None, latency_ms=_elapsed_ms(started))
    if on_shared_key(ref.provider):
        usage_store.count_shared()
    return Completion(content, usage, ref, fallback_from)


class EmptyAnswer(Exception):
    """The provider answered without any text (all its output spent on reasoning)."""


def _on_failure(ref: ModelRef, primary: ModelRef, error: Exception) -> str:
    """
    A candidate failed: its reason, after setting aside the model for a while
    (daily quota: until the announced time; per-minute limit, outage: a few
    minutes). An error another provider would not fix is raised for the role's
    own model; a backup that fails that way is skipped.
    """
    if isinstance(error, SharedQuotaUsed):
        return "shared"                  # the account's own keys, if any, come next
    if isinstance(error, EmptyAnswer):
        logger.warning("%s answered nothing; trying the next provider", ref)
        return "empty"
    reason = failure_reason(error)
    now = time.time()
    exhausted, paused_book = _books(ref)
    if reason == "daily":
        exhausted[ref] = now + _pause_s(error)
        logger.warning("daily quota used up for %s; trying the next provider", ref)
    elif reason == "rate":
        announced = _pause_s(error) if _announced(error) else RATE_PAUSE_S
        paused_book[ref] = (now + min(announced, RATE_PAUSE_MAX_S), reason)
        logger.warning("rate limit of %s; trying the next provider", ref)
    elif reason == "unavailable":
        paused_book[ref] = (now + UNAVAILABLE_PAUSE_S, reason)
        logger.warning("%s did not answer (%s); trying the next provider", ref, type(error).__name__)
    elif reason == "too_long":
        logger.warning("the conversation is too long for %s; trying the next provider", ref)
    elif reason == "retired":
        model_chain.mark_retired(ref)
    elif reason == "payment":
        paused_book[ref] = (now + PAYMENT_PAUSE_S, reason)
        logger.warning("%s asks for a payment; trying the next provider", ref)
    elif ref == primary:
        raise error                      # ordinary error of the chosen model: no fallback
    else:
        logger.warning("fallback %s failed (%s)", ref, type(error).__name__)
    return reason or "failed"


def _announced(error: Exception) -> bool:
    response = getattr(error, "response", None)
    return bool(_TRY_AGAIN.search(str(error)) or (response is not None and response.headers.get("retry-after")))


def _none_answered(primary: ModelRef, failures: list) -> Exception:
    """Every candidate failed: the role's own error, or a used-up daily quota said plainly."""
    first_ref, first_error, first_reason = failures[0]
    if all(reason == "shared" for _ref, _error, reason in failures):
        return SharedQuotaUsed("Your account used its share of the server's keys for today. Add your own key "
                               "in Settings → Models, or try again tomorrow.")
    if len(failures) == 1 and first_ref == primary:
        return first_error               # no other provider to try (evaluation, judge, no other key)
    if first_reason == "daily" or (first_ref != primary and _skip_reason(primary) == "daily"):
        error = QuotaExhausted(f"The daily quota of {primary} is used up and no other provider answered.")
        error.__cause__ = failures[-1][1]
        return error
    return first_error


def _fallback_reason(primary: ModelRef, ref: ModelRef, failures: list) -> Optional[str]:
    if ref == primary:
        return None
    for failed, _error, reason in failures:
        if failed == primary:
            return reason
    return _skip_reason(primary) or "unavailable"


async def chat(role_or_ref: Union[str, ModelRef], messages: list[dict], *, temperature: Optional[float] = None,
               reasoning_effort: Optional[str] = None, json_mode: bool = False, max_tokens: Optional[int] = None,
               max_retries: Optional[int] = None, timeout: Optional[float] = None) -> Completion:
    primary = role_or_ref if isinstance(role_or_ref, ModelRef) else model_for(role_or_ref)
    reasoning_effort = stored_reasoning(role_or_ref) or reasoning_effort
    failures, empty = [], None
    for ref in _candidates(role_or_ref, primary):
        started = time.monotonic()
        try:
            raw = await _client_for(ref, True, max_retries, timeout).chat.completions.with_raw_response.create(
                **request_kwargs(ref, messages, temperature=temperature, reasoning_effort=reasoning_effort,
                                 json_mode=json_mode, max_tokens=max_tokens))
            if not isinstance(raw.parse(), str):
                completion = _finish(role_or_ref, ref, primary, raw, _fallback_reason(primary, ref, failures), started)
                if completion.content.strip():
                    return completion
                empty = empty or completion
            raise EmptyAnswer(str(ref))
        except Exception as e:
            failures.append((ref, e, _on_failure(ref, primary, e)))
    if empty:
        return empty                     # no one did better: the caller handles an empty text
    raise _none_answered(primary, failures)


async def chat_stream(role_or_ref: Union[str, ModelRef], messages: list[dict], on_text: Callable[[str], None], *,
                      temperature: Optional[float] = None, reasoning_effort: Optional[str] = None,
                      max_tokens: Optional[int] = None) -> Completion:
    """
    Same call as chat(), the answer read as it is written: on_text receives the
    whole text so far after each piece. When a provider stops (quota, limit,
    outage), the next one writes the answer again from the start: its first
    piece replaces the text shown, nothing is stitched to another model's text.
    """
    primary = role_or_ref if isinstance(role_or_ref, ModelRef) else model_for(role_or_ref)
    reasoning_effort = stored_reasoning(role_or_ref) or reasoning_effort
    failures, empty = [], None
    for ref in _candidates(role_or_ref, primary):
        text, usage, finish_reason = "", None, None
        started = time.monotonic()
        try:
            raw = await _client_for(ref, True, None, None).chat.completions.with_raw_response.create(
                **request_kwargs(ref, messages, temperature=temperature, reasoning_effort=reasoning_effort,
                                 max_tokens=max_tokens),
                stream=True, **_stream_usage(ref))
            async for chunk in raw.parse():
                usage = chunk.usage or usage
                if chunk.choices:
                    finish_reason = getattr(chunk.choices[0], "finish_reason", None) or finish_reason
                piece = chunk.choices[0].delta.content if chunk.choices else None
                if piece:
                    text += piece
                    shown = without_thinking(text)
                    if shown:
                        on_text(shown)
            completion = _completion(role_or_ref, ref, primary, without_thinking(text), SimpleNamespace(usage=usage),
                                     raw.headers, finish_reason, _fallback_reason(primary, ref, failures), started)
            if completion.content.strip():
                return completion
            empty = empty or completion
            raise EmptyAnswer(str(ref))
        except Exception as e:
            failures.append((ref, e, _on_failure(ref, primary, e)))
    if empty:
        return empty
    raise _none_answered(primary, failures)


def chat_sync(role_or_ref: Union[str, ModelRef], messages: list[dict], *, temperature: Optional[float] = None,
              reasoning_effort: Optional[str] = None, json_mode: bool = False,
              max_retries: Optional[int] = None, timeout: Optional[float] = None) -> Completion:
    """Without fallback: for the judge and the classifier, which must stay on their model."""
    ref = role_or_ref if isinstance(role_or_ref, ModelRef) else model_for(role_or_ref)
    started = time.monotonic()
    raw = _client_for(ref, False, max_retries, timeout).chat.completions.with_raw_response.create(
        **request_kwargs(ref, messages, temperature=temperature, reasoning_effort=reasoning_effort,
                         json_mode=json_mode))
    return _finish(role_or_ref, ref, ref, raw, started=started)


_FENCE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.IGNORECASE)


def parse_json_object(text: str) -> dict:
    """
    JSON object of an answer. Without JSON mode, a model sometimes wraps the
    object in ```json ... ``` or in a sentence: everything from the first "{" to
    the last "}" is kept. ValueError if no object can be read.
    """
    text = _FENCE.sub("", text or "")
    try:
        data = json.loads(text)
    except ValueError:
        start, end = text.find("{"), text.rfind("}")
        if start < 0 or end <= start:
            raise ValueError("no JSON object in the model output") from None
        data = json.loads(text[start:end + 1])
    if not isinstance(data, dict):
        raise ValueError("the model output is JSON but not an object")
    return data


def check_provider(provider: str, api_key: Optional[str] = None, model: Optional[str] = None) -> dict:
    """
    Tiny call (one sentence, 16 tokens at most) to check a key: the list of
    models is not enough, it is public at OpenRouter and NVIDIA. No api_key =
    the saved key (or the one of .env). The provider's error message is returned
    without the key.
    """
    if not model:
        in_order = [r.model for r in chain_refs() if r.provider == provider]
        model = in_order[0] if in_order else next(iter(PROVIDERS[provider].models), None)
    if not model:
        listed = models_of(provider, api_key)["models"]
        model = listed[0]["id"] if listed else None
    if not model:
        return {"ok": False, "model": "", "message": "Add one of this provider's models first."}
    start = time.perf_counter()
    try:
        tester = _make_client(provider, False, api_key).with_options(max_retries=0, timeout=20)
        tester.chat.completions.create(model=model, max_tokens=16,
                                       messages=[{"role": "user", "content": "Reply with OK."}])
    except ProviderNotConfigured as e:
        return {"ok": False, "model": model, "message": str(e)}
    except Exception as e:
        message = _describe_error(e)
        for secret in filter(None, (api_key, _key_or_none(provider))):
            message = message.replace(secret, "***")
        return {"ok": False, "model": model, "message": message[:300]}
    return {"ok": True, "model": model, "message": "The provider answered.",
            "latency_ms": round((time.perf_counter() - start) * 1000)}


def _key_or_none(provider: str) -> Optional[str]:
    try:
        return _api_key(provider)
    except ProviderNotConfigured:
        return None


def _describe_error(error: Exception) -> str:
    if isinstance(error, openai.AuthenticationError):
        return "The provider rejected the API key."
    if isinstance(error, openai.APITimeoutError):
        return "The provider did not answer in time: it may be busy, try again in a moment."
    if isinstance(error, openai.APIConnectionError):
        return "The provider cannot be reached."
    if isinstance(error, openai.RateLimitError):
        return "The key works, but its rate limit is reached for now."
    reason = failure_reason(error)
    if reason == "payment":
        return "The key works, but the provider asks for a payment method or a subscription before answering (402)."
    if reason == "retired":
        return "This model is no longer offered by the provider: pick another one in its list."
    if getattr(error, "status_code", None) in (503, 529):
        return "The provider is overloaded right now: try again in a moment."
    if isinstance(error, openai.APIStatusError):
        detail = error.body.get("message") if isinstance(error.body, dict) else None
        return f"The provider answered {error.status_code}: {detail or error.message}"
    return f"{type(error).__name__}: {error}"
