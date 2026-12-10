"""
backend/settings_routes.py

Routes of the Settings page: API keys per provider (saved encrypted, never
sent back), the models each provider offers (read from the provider), the
user's order of models (src/llm/model_chain.py), the thinking level, and the
measured settings shown read-only. The older routes (model of each role,
provider order) still work: they make the order until the user saves one. Changes apply to the next LLM call, without a
restart; whatever is not set here comes from .env.
"""

import logging

from fastapi import APIRouter, HTTPException, Query

from backend.schemas import (
    AdvancedSetting,
    ApiKeyRequest,
    ChainAddRequest,
    ChainGroup,
    ChainModel,
    ChainRequest,
    ChainView,
    FallbackRequest,
    FallbackView,
    KeyTestRequest,
    KeyTestResult,
    LocalAllowRequest,
    LocalModelRequest,
    LocalModeRequest,
    LocalModeView,
    ModelDownloadRequest,
    ProviderModelsView,
    ProviderName,
    ProviderStatus,
    RoleModel,
    RoleModelsRequest,
    SettingsView,
    UsageView,
)
from src import config, settings_store, usage_store
from src.llm import client, local_mode, model_chain
from src.llm.providers import PROVIDERS, parse_model_ref

logger = logging.getLogger("ostudy.api")

router = APIRouter(prefix="/settings", tags=["settings"])

ROLE_LABELS = {
    "rag": "Answers from your documents",
    "tutor": "Tutor mode (your course first, then general explanations)",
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
        signup_url=provider.signup_url, offer=provider.offer, price=provider.price,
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


def _chain_view() -> ChainView:
    retired = model_chain.retired()
    local = local_mode.allowed()
    groups = []
    for group in client.chain():
        refs = []
        for spec in group["refs"]:
            ref = parse_model_ref(spec)
            state = ("retired" if spec in retired else "no_key" if client.key_source(ref.provider) is None
                     else "not_allowed" if ref.provider == "ollama" and not local
                     else "off" if ref.provider == "ollama" and not client.ollama_running() else "ready")
            refs.append(ChainModel(ref=spec, provider=ref.provider, model=ref.model, state=state))
        groups.append(ChainGroup(name=group["name"], refs=refs))
    return ChainView(groups=groups, saved=model_chain.saved() is not None)


@router.get("", response_model=SettingsView)
def get_settings():
    return SettingsView(providers=[_provider_status(name) for name in PROVIDERS], chain=_chain_view(), roles=_roles(),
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
    if client.key_source(provider) is None:      # no key left (none in .env either): its models leave the order
        model_chain.forget_provider(provider)
    logger.info("API key deleted for %s", provider)
    return _provider_status(provider)


@router.post("/keys/{provider}/test", response_model=KeyTestResult)
def test_key(provider: ProviderName, body: KeyTestRequest):
    return client.check_provider(provider, api_key=body.api_key, model=body.model)


@router.get("/providers/{provider}/models", response_model=ProviderModelsView)
def provider_models(provider: ProviderName):
    """The chat models the provider offers now, read from it with the key in use."""
    if client.key_source(provider) is None:
        raise HTTPException(409, detail=f"Add a key for {PROVIDERS[provider].label} first.")
    return client.models_of(provider)


@router.put("/chain", response_model=ChainView, responses={422: {"description": "Invalid order"}})
def save_chain(body: ChainRequest):
    """The whole order of the models, as the user arranged it (names, models, providers of each)."""
    try:
        model_chain.save([g.model_dump() for g in body.groups])
    except model_chain.ChainError as e:
        raise HTTPException(422, detail=str(e)) from e
    return _chain_view()


@router.post("/chain/models", response_model=ChainView, responses={422: {"description": "Invalid model"}})
def add_chain_model(body: ChainAddRequest):
    """One more model of a provider: beside the same model at other providers, else at the end."""
    try:
        model_chain.save(model_chain.with_model(client.chain(), body.provider, body.model, body.name))
    except model_chain.ChainError as e:
        raise HTTPException(422, detail=str(e)) from e
    return _chain_view()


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
    shared = None
    if client.shared_left() is not None:
        shared = {"used": usage_store.shared_today(), "limit": config.SHARED_KEY_DAILY_REQUESTS}
    return UsageView(days=usage_store.daily_usage(days), rate_limits=usage_store.rate_limits(), shared_keys=shared)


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


@router.put("/local/allowed", response_model=LocalModeView)
def allow_local_models(body: LocalAllowRequest):
    """The user lets OStudy answer with the models of this computer (Ollama), or takes it back."""
    local_mode.allow(body.allowed)
    logger.info("Models of this computer %s", "allowed" if body.allowed else "no longer allowed")
    return local_mode.view()


@router.post("/local/models", response_model=ChainView,
             responses={409: {"description": "Not allowed, Ollama not running or model missing"}})
def add_local_model(body: LocalModelRequest):
    """A model installed in Ollama joins the order of the models, prepared with the right context."""
    if not local_mode.allowed():
        raise HTTPException(409, detail="Allow OStudy to use the models of this computer first.")
    try:
        served = local_mode.prepare(body.model)
    except local_mode.LocalModeError as e:
        raise HTTPException(409, detail=str(e)) from e
    model_chain.save(model_chain.with_model(client.chain(), "ollama", served, body.model))
    return _chain_view()


@router.post("/local/pull", response_model=LocalModeView, status_code=202,
             responses={409: {"description": "Ollama is not running"}})
def download_local_model(body: ModelDownloadRequest):
    """Telecharge un modele avec Ollama en arriere-plan ; progression dans GET /settings/local (pull)."""
    try:
        local_mode.start_pull(body.model)
    except local_mode.LocalModeError as e:
        raise HTTPException(409, detail=str(e)) from e
    return local_mode.view()
