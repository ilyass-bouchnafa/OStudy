"""
src/llm/local_mode.py

Local mode: every question, every passage of the documents and every answer
stays on this computer. The answer model of every role of the interface
(answers, search planning, Direct mode) is an Ollama model, and no other
provider is called, even when the local model fails.

Already local whatever the mode: the embedder, the reranker, the OCR and
voice transcription. Not changed by this mode: Google Drive folders are still
read from Google, and imported files are still added to the Drive folder.

This computer as a provider: with the user's permission (allowed()), models
installed in Ollama join the order of the models like any provider's, each
prepared with a big enough context (prepare()). Without it, Ollama is never
called, except in local mode, which is a permission of its own.

Ollama's OpenAI route cannot set the context size, and Ollama cuts what does
not fit from the START of the prompt (the rules) without saying it. So the
one-click setup creates, from the model chosen, a model of the same weights
with a context big enough for a question with its passages: "ostudy-qwen3-8b"
(a few lines of settings for Ollama, the weights are not copied).
"""

import json
import logging
import re
import threading
from typing import Optional

import httpx

from src import config, settings_store

logger = logging.getLogger(__name__)

# A question, its 10 passages, the history and the answer fit in it.
# Memory: about 2.5 GB more than the model itself for an 8B model.
CONTEXT_TOKENS = 16_384
PREFERENCE = "local_mode"
ALLOWED = "local_allowed"
DERIVED_PREFIX = "ostudy-"

# Proposed in the settings; any model installed in Ollama can be chosen
RECOMMENDED = [
    {"model": "qwen3:8b", "size_gb": 5.2, "note": "Good in French and English. Needs about 8 GB of free memory."},
    {"model": "llama3.1:8b", "size_gb": 4.9, "note": "Fast, a little weaker in French. About 8 GB of free memory."},
    {"model": "gpt-oss:20b", "size_gb": 14.0, "note": "The closest to the cloud model. Needs 16 GB of free memory."},
]

_MODEL_NAME = re.compile(r"^[a-z0-9][a-z0-9._/-]*(:[a-z0-9._-]+)?$")


class LocalModeError(RuntimeError):
    """Local mode cannot be used now: the message says what to do."""


def _native_url() -> str:
    """Ollama's own API (the app talks to its OpenAI route, …/v1, for answers)."""
    return re.sub(r"/v1/?$", "", config.OLLAMA_BASE_URL.rstrip("/"))


def settings() -> dict:
    stored = settings_store.get_preference(PREFERENCE) or {}
    return {"enabled": bool(stored.get("enabled")), "model": stored.get("model"), "served": stored.get("served")}


def allowed() -> bool:
    """
    The user let OStudy answer with the models of this computer. Asked once in
    Settings > Models; before that, granted only to who already prepared a model
    for local mode (they chose it then).
    """
    stored = settings_store.get_preference(ALLOWED)
    return bool(stored) if stored is not None else bool(settings()["served"])


def allow(value: bool) -> None:
    settings_store.set_preference(ALLOWED, bool(value))
    _reset()


def enabled() -> bool:
    return settings()["enabled"] and bool(settings()["served"])


def served_model() -> Optional[str]:
    """The Ollama model that answers in local mode (the one made with the right context)."""
    current = settings()
    if not current["enabled"] or not current["served"]:
        return None
    _register(current["served"], current["model"])
    return current["served"]


def prepared_model() -> Optional[str]:
    """
    The model made for local mode, even with local mode off: Ollama answers with
    it as the last backup, with a context big enough for a question and its passages.
    """
    current = settings()
    if not current["served"]:
        return None
    _register(current["served"], current["model"])
    return current["served"]


def _register(served: str, model: str) -> None:
    """The model made by OStudy can do what its base model does (JSON mode…), in the context it was given."""
    from dataclasses import replace

    from src.llm.providers import MINIMAL, PROVIDERS
    models = PROVIDERS["ollama"].models
    if served not in models:
        models[served] = replace(models.get(model, MINIMAL), context_window=CONTEXT_TOKENS)


def derived_name(model: str) -> str:
    return DERIVED_PREFIX + re.sub(r"[^a-z0-9._-]+", "-", model.lower()).strip("-")


def check_name(model: str) -> str:
    model = (model or "").strip()
    if not _MODEL_NAME.fullmatch(model):
        raise LocalModeError("This is not an Ollama model name (for example qwen3:8b).")
    return model


def ollama_status() -> dict:
    """Running or not, its version, the models installed (the ones made by OStudy left out)."""
    try:
        version = httpx.get(f"{_native_url()}/api/version", timeout=2).json().get("version")
        tags = httpx.get(f"{_native_url()}/api/tags", timeout=5).json().get("models", [])
    except (httpx.HTTPError, ValueError):
        return {"running": False, "version": None, "models": []}
    models = [{"model": m["name"], "size_gb": round(m.get("size", 0) / 1e9, 1)}
              for m in tags if not m["name"].startswith(DERIVED_PREFIX)]
    return {"running": True, "version": version, "models": models}


def _installed(model: str, models: list[dict]) -> bool:
    names = {m["model"] for m in models}
    return model in names or (":" not in model and f"{model}:latest" in names)


def enable(model: str) -> dict:
    """
    One click: checks Ollama and the model, makes the model with the right
    context, then every answer is local. LocalModeError says what is missing.
    """
    model = check_name(model)
    served = prepare(model)
    settings_store.set_preference(PREFERENCE, {"enabled": True, "model": model, "served": served})
    _reset()
    logger.info(f"Local mode on: {served} (from {model}, context {CONTEXT_TOKENS})")
    return settings()


def prepare(model: str) -> str:
    """
    The Ollama model OStudy answers with, made from `model` with a context big
    enough for a question and its passages (its name: derived_name(model)).
    LocalModeError says what is missing (Ollama not running, model not downloaded).
    """
    model = check_name(model)
    status = ollama_status()
    if not status["running"]:
        raise LocalModeError("Ollama is not running: open the Ollama app (or run \"ollama serve\"), then try again.")
    if not _installed(model, status["models"]):
        raise LocalModeError(f"{model} is not downloaded yet: download it first.")
    served = derived_name(model)
    try:
        response = httpx.post(f"{_native_url()}/api/create", timeout=120, json={
            "model": served, "from": model, "parameters": {"num_ctx": CONTEXT_TOKENS}, "stream": False})
        response.raise_for_status()
    except httpx.HTTPError as e:
        logger.error(f"Ollama could not make {served} from {model}: {e}")
        raise LocalModeError(f"Ollama could not prepare {model}. Check that Ollama is up to date.") from e
    _register(served, model)
    return served


def disable() -> dict:
    current = settings_store.get_preference(PREFERENCE) or {}
    settings_store.set_preference(PREFERENCE, {**current, "enabled": False})
    _reset()
    logger.info("Local mode off")
    return settings()


def _reset() -> None:
    from src.llm import client
    client.reset_clients()


# ─── Downloading a model from the app ────────────────────

_pull_lock = threading.Lock()
_pull: dict = {}          # {model, status, completed, total, error, done}
_pull_thread: Optional[threading.Thread] = None


def pull_status() -> Optional[dict]:
    with _pull_lock:
        return dict(_pull) if _pull else None


def start_pull(model: str) -> bool:
    """Downloads a model with Ollama in the background (progress: pull_status). False if one is downloading."""
    global _pull_thread
    model = check_name(model)
    if not ollama_status()["running"]:
        raise LocalModeError("Ollama is not running: open the Ollama app (or run \"ollama serve\"), then try again.")
    with _pull_lock:
        if _pull_thread is not None and _pull_thread.is_alive():
            return False
        _pull.clear()
        _pull.update(model=model, status="starting", completed=0, total=0, error=None, done=False)
        _pull_thread = threading.Thread(target=_download, args=(model,), name="ollama-pull", daemon=True)
        _pull_thread.start()
        return True


def _download(model: str) -> None:
    try:
        with httpx.stream("POST", f"{_native_url()}/api/pull", json={"model": model, "stream": True},
                          timeout=httpx.Timeout(30, read=600)) as response:
            response.raise_for_status()
            for line in response.iter_lines():
                if not line.strip():
                    continue
                event = json.loads(line)
                if event.get("error"):
                    raise LocalModeError(event["error"])
                with _pull_lock:
                    _pull["status"] = event.get("status", _pull["status"])
                    if event.get("total"):
                        _pull["total"], _pull["completed"] = event["total"], event.get("completed", 0)
        with _pull_lock:
            _pull.update(status="success", done=True)
        logger.info(f"Ollama model downloaded: {model}")
    except Exception as e:
        logger.warning(f"Download of {model} failed: {e}")
        with _pull_lock:
            _pull.update(error=str(e) if isinstance(e, LocalModeError) else
                         "The download stopped. Check the internet connection and the free disk space.", done=True)


def view() -> dict:
    """Everything the settings show about local mode."""
    return {**settings(), "allowed": allowed(), "context_tokens": CONTEXT_TOKENS, "ollama": ollama_status(),
            "recommended": RECOMMENDED, "pull": pull_status()}
