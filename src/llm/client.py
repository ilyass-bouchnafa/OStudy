"""
src/llm/client.py

Point de passage unique de tous les appels LLM : reponse RAG, mode Direct,
planificateur de recherche, juge de l'evaluation, classifieur d'injection.

Chaque appel nomme un ROLE ; le modele du role (fournisseur + nom) et la cle
API viennent des reglages de l'interface (src/settings_store.py), sinon du
.env (src/config.py) : un changement s'applique a l'appel suivant, sans
redemarrer. Le client est le SDK openai pointe sur l'URL du
fournisseur, un par fournisseur et par mode (synchrone / asynchrone). Les
parametres que le modele ne gere pas (effort de raisonnement, mode JSON)
sont omis d'apres ses capacites (src/llm/providers.py) au lieu de provoquer
une erreur 400.
"""

import json
import logging
import re
import threading
import time
from dataclasses import dataclass
from typing import Optional, Union

import openai
from openai import AsyncOpenAI, OpenAI

from src import config, settings_store
from src.llm.providers import PROVIDERS, ModelRef, parse_model_ref

logger = logging.getLogger(__name__)

# Role -> reglage de repli dans src/config.py (None = suit le role "rag")
ROLES = {
    "rag": "RAG_LLM",
    "direct": "DIRECT_LLM",
    "planner": "PLANNER_LLM",
    "judge": "JUDGE_LLM",
    "guard": "INJECTION_CLASSIFIER_LLM",
}
# Roles reglables depuis l'interface (le juge et le classifieur restent dans .env)
USER_ROLES = ("rag", "planner", "direct")


class ProviderNotConfigured(RuntimeError):
    """Fournisseur choisi sans cle API : message ecrit par nous, montrable tel quel."""


def stored_model(role: str) -> Optional[ModelRef]:
    """Modele choisi dans l'interface pour ce role, s'il y en a un (et s'il est valide)."""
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


def model_for(role: str) -> ModelRef:
    """Interface, sinon .env ; planner et direct suivent le modele de reponse par defaut."""
    ref = stored_model(role) or getattr(config, ROLES[role])
    return ref if ref is not None else model_for("rag")


def key_source(provider: str) -> Optional[str]:
    """Origine de la cle utilisee : "settings" (interface), "env" (.env), "none" (pas de cle requise) ou None."""
    setting = PROVIDERS[provider].api_key_setting
    if setting is None:
        return "none"
    if settings_store.get_api_key(provider):
        return "settings"
    return "env" if getattr(config, setting, None) else None


def _api_key(provider: str) -> str:
    setting = PROVIDERS[provider].api_key_setting
    if setting is None:
        return "local"  # Ollama n'en verifie aucune, le SDK en exige une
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
    with _lock:
        key = (provider, asynchronous)
        if key not in _clients:
            _clients[key] = _make_client(provider, asynchronous)
        return _clients[key]


def reset_clients() -> None:
    """A appeler quand une cle ou une URL change : les prochains appels recreent les clients."""
    with _lock:
        _clients.clear()


def request_kwargs(ref: ModelRef, messages: list[dict], *, temperature: Optional[float] = None,
                   reasoning_effort: Optional[str] = None, json_mode: bool = False) -> dict:
    """Arguments de chat.completions.create, limites a ce que le modele accepte."""
    caps = ref.capabilities
    if not ref.known and ref not in _warned:
        _warned.add(ref)
        logger.warning("model %s is not in the registry: reasoning effort and JSON mode are not sent", ref)
    kwargs = {"model": ref.model, "messages": messages}
    if temperature is not None:
        kwargs["temperature"] = temperature
    if reasoning_effort and caps.reasoning_effort:
        if PROVIDERS[ref.provider].reasoning_style == "reasoning_object":
            kwargs["extra_body"] = {"reasoning": {"effort": reasoning_effort}}
        else:
            kwargs["reasoning_effort"] = reasoning_effort
    if json_mode and caps.json_mode:
        kwargs["response_format"] = {"type": "json_object"}
    return kwargs


@dataclass
class Completion:
    content: str
    usage: dict
    model: ModelRef


def _usage(response) -> dict:
    """Tokens consommes ; reasoning_tokens (factures en sortie) quand le fournisseur les donne."""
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


def _prepare(role_or_ref: Union[str, ModelRef], asynchronous: bool, max_retries: Optional[int],
             timeout: Optional[float]):
    ref = role_or_ref if isinstance(role_or_ref, ModelRef) else model_for(role_or_ref)
    client = get_client(ref.provider, asynchronous)
    options = {k: v for k, v in (("max_retries", max_retries), ("timeout", timeout)) if v is not None}
    return ref, client.with_options(**options) if options else client


async def chat(role_or_ref: Union[str, ModelRef], messages: list[dict], *, temperature: Optional[float] = None,
               reasoning_effort: Optional[str] = None, json_mode: bool = False,
               max_retries: Optional[int] = None, timeout: Optional[float] = None) -> Completion:
    ref, client = _prepare(role_or_ref, True, max_retries, timeout)
    response = await client.chat.completions.create(**request_kwargs(
        ref, messages, temperature=temperature, reasoning_effort=reasoning_effort, json_mode=json_mode))
    return Completion(response.choices[0].message.content or "", _usage(response), ref)


def chat_sync(role_or_ref: Union[str, ModelRef], messages: list[dict], *, temperature: Optional[float] = None,
              reasoning_effort: Optional[str] = None, json_mode: bool = False,
              max_retries: Optional[int] = None, timeout: Optional[float] = None) -> Completion:
    ref, client = _prepare(role_or_ref, False, max_retries, timeout)
    response = client.chat.completions.create(**request_kwargs(
        ref, messages, temperature=temperature, reasoning_effort=reasoning_effort, json_mode=json_mode))
    return Completion(response.choices[0].message.content or "", _usage(response), ref)


_FENCE = re.compile(r"^\s*```(?:json)?\s*|\s*```\s*$", re.IGNORECASE)


def parse_json_object(text: str) -> dict:
    """
    Objet JSON d'une reponse. Sans mode JSON, un modele entoure parfois
    l'objet de ```json ... ``` ou d'une phrase : on garde du premier "{" au
    dernier "}". ValueError si aucun objet n'est lisible.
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
    Appel minuscule (une phrase, 16 tokens au plus) pour verifier une cle : la
    liste des modeles ne suffit pas, elle est publique chez OpenRouter et
    NVIDIA. api_key absente = la cle enregistree (ou celle du .env). Le message
    d'erreur du fournisseur est rendu sans la cle.
    """
    model = model or next(iter(PROVIDERS[provider].models))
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
    if isinstance(error, openai.APIConnectionError):
        return "The provider cannot be reached."
    if isinstance(error, openai.RateLimitError):
        return "The key works, but its rate limit is reached for now."
    if isinstance(error, openai.APIStatusError):
        detail = error.body.get("message") if isinstance(error.body, dict) else None
        return f"The provider answered {error.status_code}: {detail or error.message}"
    return f"{type(error).__name__}: {error}"
