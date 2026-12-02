"""
src/llm/providers.py

Registre des fournisseurs de LLM et de leurs modeles. Les quatre exposent
une API compatible OpenAI (meme SDK, base_url differente) ; ce qui change de
l'un a l'autre est decrit ici sous forme de CAPACITES, et le client
(src/llm/client.py) omet un parametre que le modele ne gere pas au lieu
d'echouer.

Capacites relevees dans la documentation des fournisseurs (02/12/2026) :
  - Groq : reasoning_effort et response_format json_object pour gpt-oss ;
  - OpenRouter : effort de raisonnement passe dans un objet "reasoning" ;
  - NVIDIA NIM (API hebergee) : reasoning_effort documente seulement pour un
    NIM deploye soi-meme, mode JSON non documente -> consideres absents ;
  - Ollama : reasoning_effort et mode JSON documentes sur /v1.
Un modele absent du registre reste utilisable, avec les capacites minimales
(ni raisonnement reglable ni mode JSON : la sortie JSON est alors demandee
par le prompt et extraite du texte).

Ce module ne depend pas de la configuration : src/config.py s'en sert pour
valider les references "fournisseur:modele" au demarrage.
"""

from dataclasses import dataclass, field
from typing import Literal, Optional


@dataclass(frozen=True)
class Capabilities:
    reasoning_effort: bool = False   # low / medium / high accepte
    json_mode: bool = False          # response_format {"type": "json_object"}
    context_window: int = 8192       # tokens (entree + sortie)
    streaming: bool = True


MINIMAL = Capabilities()


@dataclass(frozen=True)
class Provider:
    name: str
    label: str
    base_url: str
    # Reglage qui porte la cle API ; None = pas de cle (Ollama, local)
    api_key_setting: Optional[str]
    # Forme du parametre d'effort de raisonnement attendue par l'API
    reasoning_style: Literal["reasoning_effort", "reasoning_object"] = "reasoning_effort"
    models: dict[str, Capabilities] = field(default_factory=dict)


_GPT_OSS = Capabilities(reasoning_effort=True, json_mode=True, context_window=131_072)

PROVIDERS: dict[str, Provider] = {
    "groq": Provider(
        "groq", "Groq", "https://api.groq.com/openai/v1", "GROQ_API_KEY",
        models={
            "openai/gpt-oss-20b": _GPT_OSS,
            "openai/gpt-oss-120b": _GPT_OSS,
            "llama-3.3-70b-versatile": Capabilities(json_mode=True, context_window=131_072),
            # Classifieur d'injection : repond par un score, fenetre de 512 tokens
            "meta-llama/llama-prompt-guard-2-86m": Capabilities(context_window=512, streaming=False),
        },
    ),
    "openrouter": Provider(
        "openrouter", "OpenRouter", "https://openrouter.ai/api/v1", "OPENROUTER_API_KEY",
        reasoning_style="reasoning_object",
        models={
            "openai/gpt-oss-20b": _GPT_OSS,
            "openai/gpt-oss-120b": _GPT_OSS,
            "meta-llama/llama-3.3-70b-instruct": Capabilities(json_mode=True, context_window=131_072),
        },
    ),
    "nvidia": Provider(
        "nvidia", "NVIDIA NIM", "https://integrate.api.nvidia.com/v1", "NVIDIA_API_KEY",
        models={
            "openai/gpt-oss-20b": Capabilities(context_window=131_072),
            "openai/gpt-oss-120b": Capabilities(context_window=131_072),
            "meta/llama-3.3-70b-instruct": Capabilities(context_window=128_000),
        },
    ),
    "ollama": Provider(
        # URL par defaut ; OLLAMA_BASE_URL la remplace (autre machine, Docker)
        "ollama", "Ollama (local)", "http://localhost:11434/v1", None,
        models={
            # Fenetre maximale du modele ; celle utilisee depend du serveur Ollama
            "gpt-oss:20b": _GPT_OSS,
            "llama3.1:8b": Capabilities(json_mode=True, context_window=131_072),
            "qwen3:8b": Capabilities(json_mode=True, context_window=40_960),
        },
    ),
}


@dataclass(frozen=True)
class ModelRef:
    """Un modele chez un fournisseur, ecrit "fournisseur:modele" dans les reglages."""

    provider: str
    model: str

    @property
    def capabilities(self) -> Capabilities:
        return PROVIDERS[self.provider].models.get(self.model, MINIMAL)

    @property
    def known(self) -> bool:
        return self.model in PROVIDERS[self.provider].models

    def __str__(self) -> str:
        return f"{self.provider}:{self.model}"


def parse_model_ref(spec: str) -> ModelRef:
    """
    "groq:openai/gpt-oss-20b" -> ModelRef. Coupe au PREMIER ":" : les noms
    Ollama en contiennent un ("ollama:gpt-oss:20b").
    """
    provider, separator, model = spec.strip().partition(":")
    if not separator or not model.strip():
        raise ValueError(f"expected provider:model, got {spec!r}")
    if provider not in PROVIDERS:
        raise ValueError(f"unknown provider {provider!r} (expected one of: {', '.join(PROVIDERS)})")
    return ModelRef(provider, model.strip())


# Meme modele chez plusieurs fournisseurs : c'est lui qu'on prend en priorite
# quand un fournisseur a epuise son quota du jour (src/llm/client.py), pour que
# la reponse reste comparable. Sans equivalent, le premier modele du fournisseur.
EQUIVALENT_MODELS: list[dict[str, str]] = [
    {"groq": "openai/gpt-oss-20b", "openrouter": "openai/gpt-oss-20b", "nvidia": "openai/gpt-oss-20b",
     "ollama": "gpt-oss:20b"},
    {"groq": "openai/gpt-oss-120b", "openrouter": "openai/gpt-oss-120b", "nvidia": "openai/gpt-oss-120b"},
    {"groq": "llama-3.3-70b-versatile", "openrouter": "meta-llama/llama-3.3-70b-instruct",
     "nvidia": "meta/llama-3.3-70b-instruct"},
]


def equivalent_model(ref: ModelRef, provider: str) -> ModelRef:
    """Le modele de `ref` chez `provider`, sinon le modele par defaut de ce fournisseur."""
    for group in EQUIVALENT_MODELS:
        if group.get(ref.provider) == ref.model and provider in group:
            return ModelRef(provider, group[provider])
    return ModelRef(provider, next(iter(PROVIDERS[provider].models)))
