"""
src/llm/model_chain.py

The models a user answers with, in the order they are tried. One entry per
model; a model offered by several providers holds them in order, so a
provider that cannot answer hands over to the same model elsewhere before
another model is tried:

    [{"name": "gpt-oss-120b", "refs": ["groq:openai/gpt-oss-120b", "openrouter:openai/gpt-oss-120b"]},
     {"name": "Gemini Flash", "refs": ["gemini:gemini-flash-latest"]}]

Saved per account (preference "model_chain"). Without a saved order,
src/llm/client.py builds one from the older settings (model of the answers,
order of the providers), so nothing changes until the user edits it.

Also here: the models a provider offers, read from the provider itself
(GET /models of its OpenAI-compatible API, GitHub's catalogue), since a
list written in the code ages (models are retired every few months), and
the models a provider has retired (404 / 410 on a call), skipped until the
user removes or adds them again.
"""

import logging
import re
from datetime import datetime, timezone
from typing import Optional

import httpx

from src import config, settings_store
from src.llm.providers import LEARNED, PROVIDERS, Capabilities, ModelRef, parse_model_ref

logger = logging.getLogger(__name__)

CHAIN = "model_chain"
RETIRED = "models_retired"
MAX_NAME = 60


class ChainError(ValueError):
    """A chain or a model that cannot be saved: the message is shown as it is."""


# ─── Names ───────────────────────────────────────────────

def canonical(model: str) -> str:
    """The same model under its names at different providers: "openai/gpt-oss-120b",
    "gpt-oss-120b", "gpt-oss:120b" (Ollama), "models/gemini-2.5-flash" (Gemini)."""
    name = model.strip().lower()
    name = name.removeprefix("models/").rsplit("/", 1)[-1].removeprefix("ostudy-")   # made by local_mode.prepare()
    name = name.removesuffix(":free")
    return re.sub(r"[:_\s]+", "-", name)


def default_name(model: str) -> str:
    """The name shown for a model added without one: its own, without the publisher."""
    return model.strip().removeprefix("models/").rsplit("/", 1)[-1].removesuffix(":free")


# ─── The saved order ─────────────────────────────────────

def _clean(groups) -> list[dict]:
    """Validated chain: known providers, "provider:model" refs, each ref once, no empty entry."""
    if not isinstance(groups, list):
        raise ChainError("The order of the models must be a list.")
    seen, result = set(), []
    for group in groups:
        if not isinstance(group, dict):
            raise ChainError("Each model of the order must have a name and providers.")
        refs = []
        for spec in group.get("refs") or []:
            try:
                ref = str(parse_model_ref(str(spec)))
            except ValueError as e:
                raise ChainError(str(e)) from None
            if ref not in seen:
                seen.add(ref)
                refs.append(ref)
        if not refs:
            continue
        name = str(group.get("name") or "").strip()[:MAX_NAME] or default_name(parse_model_ref(refs[0]).model)
        result.append({"name": name, "refs": refs})
    return result


def saved() -> Optional[list[dict]]:
    """The order saved by the user, None if they never saved one."""
    stored = settings_store.get_preference(CHAIN)
    if stored is None:
        return None
    try:
        return _clean(stored)
    except ChainError as e:
        logger.warning("ignoring the saved order of the models: %s", e)
        return None


def save(groups) -> list[dict]:
    chain = _clean(groups)
    settings_store.set_preference(CHAIN, chain)
    retired = _retired()
    for ref in [r for group in chain for r in group["refs"]]:
        retired.pop(ref, None)
    return chain


def with_model(chain: list[dict], provider: str, model: str, name: Optional[str] = None) -> list[dict]:
    """
    The chain with one more model at a provider: beside the same model at other
    providers if the chain has it (then tried after them), else as a new model at
    the end. Already there: unchanged (renamed if a name is given).
    """
    if provider not in PROVIDERS:
        raise ChainError(f"Unknown provider: {provider}.")
    model = model.strip()
    if not model:
        raise ChainError("Give the model's name, as the provider writes it.")
    ref = str(ModelRef(provider, model))
    chain = [{"name": g["name"], "refs": list(g["refs"])} for g in chain]
    key = canonical(model)
    for group in chain:
        if ref in group["refs"] or any(canonical(parse_model_ref(r).model) == key for r in group["refs"]):
            if ref not in group["refs"]:
                group["refs"].append(ref)
            if name and name.strip():
                group["name"] = name.strip()[:MAX_NAME]
            return chain
    chain.append({"name": (name or "").strip()[:MAX_NAME] or default_name(model), "refs": [ref]})
    return chain


def without_provider(chain: list[dict], provider: str) -> list[dict]:
    """The chain once a provider is removed: its models leave, the others keep their order."""
    result = []
    for group in chain:
        refs = [r for r in group["refs"] if parse_model_ref(r).provider != provider]
        if refs:
            result.append({"name": group["name"], "refs": refs})
    return result


def forget_provider(provider: str) -> None:
    """A provider's key was removed: its models leave the saved order (if one is saved)."""
    chain = saved()
    if chain is not None:
        settings_store.set_preference(CHAIN, without_provider(chain, provider))


# ─── Models retired by their provider ────────────────────

def _retired() -> dict:
    stored = settings_store.get_preference(RETIRED)
    return dict(stored) if isinstance(stored, dict) else {}


def retired() -> set[str]:
    return set(_retired())


def mark_retired(ref: ModelRef) -> None:
    """A call said the model no longer exists there: skipped from now on, and shown as retired."""
    books = _retired()
    if str(ref) not in books:
        books[str(ref)] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        settings_store.set_preference(RETIRED, books)
        logger.warning("%s is retired by its provider: skipped from now on", ref)


# ─── The models a provider offers ────────────────────────

# Not chat models: embeddings, rerankers, safety classifiers, speech, images, video, OCR…
_NOT_CHAT = re.compile(
    r"embed|rerank|guard|safety|moderation|whisper|tts|speech|audio|transcri|\bclip\b|nvclip|dall-e|"
    r"imagen|image-generation|-image\b|sora|veo|video|detector|retriev|\bpii\b|gliner|calibration|translate|"
    r"starcoder|\bocr\b|reward|content-safety|topic-control|aqa|orpheus", re.IGNORECASE)


def is_chat_model(model_id: str) -> bool:
    return not _NOT_CHAT.search(model_id)


def _context_of(item: dict) -> Optional[int]:
    for key in ("context_window", "context_length", "max_context_length", "max_model_len", "inputTokenLimit"):
        value = item.get(key)
        if isinstance(value, int) and value > 0:
            return value
    limits = item.get("limits") or {}
    value = limits.get("max_input_tokens") if isinstance(limits, dict) else None
    return value if isinstance(value, int) and value > 0 else None


def _free_on_openrouter(item: dict) -> Optional[bool]:
    pricing = item.get("pricing")
    if not isinstance(pricing, dict):
        return None
    try:
        return float(pricing.get("prompt") or 0) == 0 and float(pricing.get("completion") or 0) == 0
    except (TypeError, ValueError):
        return None


def _base_url(provider: str) -> str:
    return config.OLLAMA_BASE_URL if provider == "ollama" else PROVIDERS[provider].base_url


def _fetch(provider: str, api_key: Optional[str]) -> list[dict]:
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    if provider == "github":
        url = "https://models.github.ai/catalog/models"
        headers["Accept"] = "application/vnd.github+json"
    else:
        url = f"{_base_url(provider).rstrip('/')}/models"
    response = httpx.get(url, headers=headers, timeout=15)
    response.raise_for_status()
    data = response.json()
    items = data if isinstance(data, list) else data.get("data") or data.get("models") or []
    return [i for i in items if isinstance(i, dict)]


def list_models(provider: str, api_key: Optional[str]) -> dict:
    """
    {"models": [{id, context_window, free, known}], "error": None | message}: the chat
    models the provider offers now, read with the key; the ones described in
    src/llm/providers.py are marked known (reasoning level, JSON mode). When the
    list cannot be read, the known ones are given with the reason.
    """
    known = PROVIDERS[provider].models
    try:
        items = _fetch(provider, api_key)
    except httpx.HTTPStatusError as e:
        status = e.response.status_code
        error = ("The provider rejected the API key." if status in (401, 403)
                 else f"The provider did not give its list of models ({status}).")
        return {"models": [{"id": m, "context_window": c.context_window, "free": None, "known": True}
                           for m, c in known.items()], "error": error}
    except ValueError:      # answered, but not with a list (GitHub's catalogue answers "OK" since 12/2026)
        return {"models": [{"id": m, "context_window": c.context_window, "free": None, "known": True}
                           for m, c in known.items()],
                "error": "This provider does not give its list of models: type the name of the one you want."}
    except httpx.HTTPError as e:
        logger.warning("model list of %s not read: %s", provider, type(e).__name__)
        return {"models": [{"id": m, "context_window": c.context_window, "free": None, "known": True}
                           for m, c in known.items()], "error": "The provider cannot be reached."}
    models = {}
    for item in items:
        model_id = str(item.get("id") or item.get("name") or "").strip()
        if provider == "gemini":
            model_id = model_id.removeprefix("models/")
        if not model_id or not is_chat_model(model_id):
            continue
        context = _context_of(item)
        if context and model_id not in known:
            LEARNED[(provider, model_id)] = Capabilities(context_window=context)
        models[model_id] = {"id": model_id, "context_window": context or (known[model_id].context_window
                                                                          if model_id in known else None),
                            "free": _free_on_openrouter(item) if provider == "openrouter" else None,
                            "known": model_id in known}
    listed = sorted(models.values(), key=lambda m: (not m["known"], m["free"] is False, m["id"].lower()))
    return {"models": listed, "error": None}
