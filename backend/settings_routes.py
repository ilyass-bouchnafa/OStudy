"""
backend/settings_routes.py

Routes of the Settings page: API keys per provider (saved encrypted, never
sent back), model of each role, provider fallback order, and the measured
settings shown read-only. Changes apply to the next LLM call, without a
restart; whatever is not set here comes from .env.
"""

import logging

from fastapi import APIRouter, HTTPException

from backend.schemas import (
    AdvancedSetting,
    ApiKeyRequest,
    FallbackRequest,
    KeyTestRequest,
    KeyTestResult,
    ProviderName,
    ProviderStatus,
    RoleModel,
    RoleModelsRequest,
    SettingsView,
)
from src import config, settings_store
from src.llm import client
from src.llm.providers import PROVIDERS, parse_model_ref

logger = logging.getLogger("driverag.api")

router = APIRouter(prefix="/settings", tags=["settings"])

ROLE_LABELS = {
    "rag": "Answers from your documents",
    "planner": "Search planning (follow-ups, multi-part questions)",
    "direct": "Direct mode (no documents)",
}
DEFAULT_FALLBACK = ["groq", "openrouter", "nvidia", "ollama"]


def _provider_status(name: str) -> ProviderStatus:
    provider = PROVIDERS[name]
    source = client.key_source(name)
    hint = None
    if source == "settings":
        hint = settings_store.mask(settings_store.get_api_key(name))
    elif source == "env":
        hint = settings_store.mask(getattr(config, provider.api_key_setting))
    return ProviderStatus(
        name=name, label=provider.label, needs_key=provider.api_key_setting is not None,
        key_setting=provider.api_key_setting, key_source=source, key_hint=hint,
        models=[{"id": f"{name}:{model}", "model": model, **vars(caps)} for model, caps in provider.models.items()],
    )


def _roles() -> list[RoleModel]:
    return [RoleModel(role=role, label=ROLE_LABELS[role], model=str(client.model_for(role)),
                      source="settings" if client.stored_model(role) else "default")
            for role in client.USER_ROLES]


def _fallback_order() -> list[str]:
    stored = settings_store.get_preference("fallback_order") or []
    order = [p for p in stored if p in PROVIDERS]
    return order + [p for p in DEFAULT_FALLBACK if p not in order]


def _advanced() -> list[AdvancedSetting]:
    note_index = "Changing it requires re-indexing every document."
    note_cal = "Measured on the test set; changing it changes when the assistant refuses."
    return [
        AdvancedSetting(name="Embedding model", value=config.EMBEDDING_MODEL, note=note_index),
        AdvancedSetting(name="Reranker model", value=config.RERANKER_MODEL, note=note_cal),
        AdvancedSetting(name="Refusal threshold", value=config.REFUSAL_THRESHOLD, note=note_cal),
        AdvancedSetting(name="Rerank margin", value=config.RERANK_MARGIN, note=note_cal),
        AdvancedSetting(name="Candidates reranked", value=config.TOP_K_RETRIEVAL, note=note_cal),
        AdvancedSetting(name="Passages kept", value=config.TOP_K_RERANKED, note=note_cal),
        AdvancedSetting(name="Chunk size", value=config.CHUNK_SIZE, note=note_index),
        AdvancedSetting(name="Answer temperature", value=config.LLM_TEMPERATURE, note=note_cal),
        AdvancedSetting(name="Reasoning effort", value=config.LLM_REASONING_EFFORT, note=note_cal),
        AdvancedSetting(name="Search index", value=config.QDRANT_COLLECTION, note=note_index),
    ]


@router.get("", response_model=SettingsView)
def get_settings():
    return SettingsView(providers=[_provider_status(name) for name in PROVIDERS], roles=_roles(),
                        fallback_order=_fallback_order(), advanced=_advanced())


@router.put("/keys/{provider}", response_model=ProviderStatus)
def save_key(provider: ProviderName, body: ApiKeyRequest):
    if PROVIDERS[provider].api_key_setting is None:
        raise HTTPException(400, detail=f"{PROVIDERS[provider].label} does not use an API key.")
    settings_store.set_api_key(provider, body.api_key)
    client.reset_clients()
    logger.info("API key saved for %s", provider)
    return _provider_status(provider)


@router.delete("/keys/{provider}", response_model=ProviderStatus)
def delete_key(provider: ProviderName):
    settings_store.delete_api_key(provider)
    client.reset_clients()
    logger.info("API key deleted for %s", provider)
    return _provider_status(provider)


@router.post("/keys/{provider}/test", response_model=KeyTestResult)
def test_key(provider: ProviderName, body: KeyTestRequest):
    return client.check_provider(provider, api_key=body.api_key, model=body.model)


@router.put("/models", response_model=list[RoleModel])
def save_models(body: RoleModelsRequest):
    for role, spec in body.models.items():
        if spec and spec.strip():
            try:
                spec = str(parse_model_ref(spec))
            except ValueError as e:
                raise HTTPException(422, detail=f"{role}: {e}") from None
        settings_store.set_preference(f"model.{role}", spec.strip() if spec and spec.strip() else None)
    return _roles()


@router.put("/fallback", response_model=list[ProviderName])
def save_fallback(body: FallbackRequest):
    if len(set(body.order)) != len(body.order):
        raise HTTPException(422, detail="Each provider can appear only once.")
    settings_store.set_preference("fallback_order", body.order)
    return _fallback_order()
