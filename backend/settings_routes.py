"""
backend/settings_routes.py

Routes of the Settings page: API keys per provider (saved encrypted, never
sent back), model of each role, provider fallback order, and the measured
settings shown read-only. Changes apply to the next LLM call, without a
restart; whatever is not set here comes from .env.
"""

import logging

from fastapi import APIRouter, HTTPException, Query

from backend.schemas import (
    AdvancedSetting,
    ApiKeyRequest,
    FallbackRequest,
    FallbackView,
    KeyTestRequest,
    KeyTestResult,
    LocalModeRequest,
    LocalModeView,
    ModelDownloadRequest,
    ProviderName,
    ProviderStatus,
    RoleModel,
    RoleModelsRequest,
    SettingsView,
    UsageView,
)
from src import config, settings_store, usage_store
from src.llm import client, local_mode
from src.llm.providers import PROVIDERS, parse_model_ref

logger = logging.getLogger("ostudy.api")

router = APIRouter(prefix="/settings", tags=["settings"])

ROLE_LABELS = {
    "rag": "Answers from your documents",
    "planner": "Search planning (follow-ups, multi-part questions)",
    "direct": "Direct mode (no documents)",
}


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
        signup_url=provider.signup_url, offer=provider.offer,
        models=[{"id": f"{name}:{model}", "model": model, **vars(caps)} for model, caps in provider.models.items()],
    )


def _roles() -> list[RoleModel]:
    return [RoleModel(role=role, label=ROLE_LABELS[role], model=str(client.model_for(role)),
                      source="settings" if client.stored_model(role) else "default",
                      reasoning=client.stored_reasoning(role), reasoning_default=client.reasoning_default(role),
                      reasoning_supported=client.model_for(role).capabilities.reasoning_effort)
            for role in client.USER_ROLES]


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
                        fallback_order=client.fallback_order(), fallback_models=client.fallback_models(),
                        advanced=_advanced())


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
    for role, level in body.reasoning.items():
        settings_store.set_preference(f"reasoning.{role}", level)
    return _roles()


@router.put("/fallback", response_model=FallbackView)
def save_fallback(body: FallbackRequest):
    """Order of the providers tried when one cannot answer, and the model each answers with."""
    if len(set(body.order)) != len(body.order):
        raise HTTPException(422, detail="Each provider can appear only once.")
    settings_store.set_preference("fallback_order", body.order)
    if body.models is not None:
        models = {p: m.strip() for p, m in body.models.items() if m and m.strip()}
        unknown = [f"{p}:{m}" for p, m in models.items() if m not in PROVIDERS[p].models and p != "ollama"]
        if unknown:
            raise HTTPException(422, detail=f"Unknown model: {', '.join(unknown)}.")
        settings_store.set_preference("fallback_models", models)
    return FallbackView(order=client.fallback_order(), models=client.fallback_models())


@router.get("/usage", response_model=UsageView)
def get_usage(days: int = Query(7, ge=1, le=90)):
    return UsageView(days=usage_store.daily_usage(days), rate_limits=usage_store.rate_limits())


# ─── Local mode ──────────────────────────────────────────
# Toutes les reponses ecrites par un modele Ollama de cet ordinateur, aucun
# autre fournisseur appele (src/llm/local_mode.py).

@router.get("/local", response_model=LocalModeView)
def get_local_mode():
    return local_mode.view()


@router.put("/local", response_model=LocalModeView, responses={409: {"description": "Ollama or the model is missing"}})
def set_local_mode(body: LocalModeRequest):
    """
    En un clic : verifie Ollama et le modele, prepare le modele avec un contexte
    suffisant, puis toutes les reponses sont locales. 409 : ce qui manque.
    """
    try:
        if body.enabled:
            if not body.model:
                raise local_mode.LocalModeError("Choose a model first.")
            local_mode.enable(body.model)
        else:
            local_mode.disable()
    except local_mode.LocalModeError as e:
        raise HTTPException(409, detail=str(e)) from e
    return local_mode.view()


@router.post("/local/pull", response_model=LocalModeView, status_code=202,
             responses={409: {"description": "Ollama is not running"}})
def download_local_model(body: ModelDownloadRequest):
    """Telecharge un modele avec Ollama en arriere-plan ; progression dans GET /settings/local (pull)."""
    try:
        local_mode.start_pull(body.model)
    except local_mode.LocalModeError as e:
        raise HTTPException(409, detail=str(e)) from e
    return local_mode.view()
