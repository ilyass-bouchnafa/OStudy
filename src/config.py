"""
src/config.py

Reglages de l'application, lus et VALIDES une seule fois au demarrage
(pydantic-settings) depuis les variables d'environnement et le fichier .env
a la racine. Une valeur invalide arrete le demarrage avec un message qui
nomme la variable, au lieu d'une erreur au milieu d'une requete.

Trois familles :
  - environnement : ou tourne l'application (URL, chemins, secrets, limites) ;
  - calibre : valeurs MESUREES sur le jeu d'evaluation ; les changer est une
    nouvelle experience (et souvent une reindexation), jamais un simple choix ;
  - choix de l'utilisateur : modifiables sans re-mesure. Ils seront aussi
    reglables depuis l'interface (base de parametres), au-dessus de .env.

Les noms en MAJUSCULES exportes en bas du fichier restent l'interface du
reste du code (from src.config import TOP_K_RETRIEVAL).
"""

import math
from pathlib import Path
from typing import Literal, Optional

from dotenv import load_dotenv
from pydantic import Field, SecretStr, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from src.llm.providers import PROVIDERS, ModelRef, parse_model_ref

ROOT_DIR = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT_DIR / ".env"

# Les bibliotheques tierces (LangSmith, Hugging Face) lisent leurs propres
# variables dans os.environ : .env y est charge sans ecraser l'environnement.
# Aucune valeur par defaut n'y est ecrite d'ici.
load_dotenv(ENV_FILE)


class ConfigError(ValueError):
    """Configuration invalide : le message liste chaque variable fautive."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE, env_file_encoding="utf-8",
                                      extra="ignore", case_sensitive=False)

    # ─── Environnement ───────────────────────────────────
    # Cles des fournisseurs de LLM (src/llm/providers.py) ; seule celle du
    # fournisseur utilise est necessaire. Ollama n'en demande pas.
    groq_api_key: Optional[SecretStr] = None
    openrouter_api_key: Optional[SecretStr] = None
    nvidia_api_key: Optional[SecretStr] = None
    cerebras_api_key: Optional[SecretStr] = None
    sambanova_api_key: Optional[SecretStr] = None
    gemini_api_key: Optional[SecretStr] = None
    mistral_api_key: Optional[SecretStr] = None
    github_models_token: Optional[SecretStr] = None
    ollama_base_url: str = "http://localhost:11434/v1"
    google_drive_folder_id: Optional[str] = None

    qdrant_url: str = "http://localhost:6333"
    # Collections VERSIONNEES : un changement de chunking ou d'embedder cree une
    # nouvelle collection (indexation complete) au lieu d'ecraser l'ancienne ;
    # revenir en arriere = changer cette valeur. Historique :
    #   driverag     chunker v1 + MiniLM (premiere baseline)
    #   driverag_v2  chunker v2 + multilingual-e5-small (adopte le 31/10/2026)
    qdrant_collection: str = Field("driverag_v2", min_length=1)
    # Secondes. Le defaut du client (5 s) est trop court pour les ecritures
    # lourdes sur Qdrant sous Docker Desktop / Windows (upsert de gros fichiers).
    qdrant_timeout: int = Field(60, ge=1)

    # Copie locale de chaque fichier Drive, cle = (drive_id, modifiedTime) : une
    # reindexation ne retelecharge que les fichiers modifies. Vide = desactive.
    drive_cache_dir: str = "data/drive_cache"
    # OCR of PDF pages without text (scans, photos of slides), local with
    # RapidOCR (src/ingestion/ocr.py). Only pages under ocr_min_chars are read;
    # lines read with less confidence are dropped. Engine chosen by measure:
    # evaluation/ocr_bench.py.
    ocr_enabled: bool = True
    ocr_min_chars: int = Field(20, ge=0)
    ocr_min_confidence: float = Field(0.5, ge=0, le=1)
    ocr_max_pages: int = Field(300, ge=1)   # per file: beyond, pages stay unread (a book takes ~1 h)
    # Base des conversations ; vide = data/conversations.db. L'evaluation et
    # les tests utilisent la leur.
    conversations_db: Optional[str] = None
    # Reglages saisis dans l'interface (cles API chiffrees, modele par role) ;
    # vide = data/settings.db. Cle de chiffrement : fichier local cree au premier
    # usage (vide = data/secret.key), hors depot ; la perdre rend les cles
    # enregistrees illisibles (il suffit de les ressaisir).
    settings_db: Optional[str] = None
    secret_key_file: Optional[str] = None
    # Accounts and sessions (src/accounts.py); empty = data/accounts.db
    accounts_db: Optional[str] = None
    # Days a sign-in lasts without being used
    session_days: int = Field(30, ge=1, le=365)
    # Session cookie only over HTTPS: true once deployed behind HTTPS
    cookie_secure: bool = False
    # Calls to a language model a day each account may make with the server's keys
    # (.env), the computer owner's account apart; an account's own keys are not
    # counted. 0 = no limit.
    shared_key_daily_requests: int = Field(300, ge=0)
    # "Continue with Google": an OAuth client of type "Web application" in the
    # same Google Cloud project as Drive, with the redirect URI
    # <API address>/auth/google/callback. Empty = the button is not shown.
    google_oauth_client_id: Optional[str] = None
    google_oauth_client_secret: Optional[SecretStr] = None
    # Where the interface is, for the return from Google's page and the links of e-mails
    frontend_url: str = "http://localhost:3000"
    # E-mails (address check, forgotten password) through an SMTP server. With
    # Gmail: smtp.gmail.com, port 587, the address as user and an app password
    # (Google account > Security > App passwords). Empty host = no e-mail sent.
    smtp_host: Optional[str] = None
    smtp_port: int = Field(587, ge=1, le=65535)
    smtp_user: Optional[str] = None
    smtp_password: Optional[SecretStr] = None
    mail_from: Optional[str] = None             # empty = smtp_user
    # Or through the web API of a sending service, once online: "brevo" or "resend",
    # with its key; MAIL_FROM must then be an address the service has verified.
    # Set, it is used in place of SMTP.
    mail_api: Optional[Literal["brevo", "resend"]] = None
    mail_api_key: Optional[SecretStr] = None
    # Dossier de ffmpeg (Whisper), ajoute au PATH s'il existe ; vide = ffmpeg deja dans le PATH
    ffmpeg_dir: Optional[str] = None

    # Taille maximale d'un fichier envoye a /upload et d'un audio envoye a
    # /transcribe ; au-dela, 413 avant toute lecture du corps de la requete.
    max_upload_mb: int = Field(50, ge=1)
    max_audio_mb: int = Field(25, ge=1)
    # Longueur maximale d'une question envoyee a /chat (caracteres) ; au-dela, 422.
    max_message_chars: int = Field(8000, ge=1)
    # Charge l'embedder et le reranker au demarrage du serveur, en arriere-plan :
    # la premiere question n'attend plus leur chargement.
    preload_models: bool = True
    # Server logs: level, and "json" (one object per line) for Docker or a log collector
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_format: Literal["text", "json"] = "text"

    # ─── Choix de l'utilisateur ──────────────────────────
    # Modele de reponse (mode RAG) : fournisseur + nom chez ce fournisseur.
    llm_provider: str = "groq"
    llm_model: str = Field("openai/gpt-oss-20b", min_length=1)
    # Un modele par role, ecrit "fournisseur:modele" ; vide = le modele de reponse.
    planner_llm: Optional[str] = None   # reecriture des questions, sous-questions
    direct_llm: Optional[str] = None    # mode Direct (sans documents)
    tutor_llm: Optional[str] = None     # mode Tuteur (le cours d'abord, puis une explication generale)
    # Juge et generation du jeu de test (evaluation/llm.py) : un modele plus fort
    # que celui evalue, avec son propre quota.
    judge_llm: str = "groq:openai/gpt-oss-120b"

    # ─── Calibre (mesure ; changer = nouvelle experience) ─
    # Chunking. Changer => reindexer.
    chunk_size: int = Field(1000, ge=100)
    chunk_overlap: int = Field(200, ge=0)
    # En-tete "dossier/fichier — section" ajoute au texte vu par l'embedding, BM25
    # et le reranker (src/retrieval/document_text.py). Changer => reindexer.
    contextual_header: bool = False

    # Longueur moyenne d'un chunk en tokens, pour la normalisation BM25.
    # Valeur fixe (mesuree : 64 tokens avec le chunker v1, 76,5 avec le v2) : une
    # petite erreur ne casse rien, contrairement a un vocabulaire desynchronise.
    # Garde a 64 : c'est la valeur avec laquelle la configuration adoptee a ete
    # evaluee ; l'ajuster = nouvelle experience (reindexation des vecteurs sparse).
    bm25_avgdl: float = Field(64.0, gt=0)

    # gpt-oss est un modele de raisonnement : la carte du modele recommande
    # temperature 1.0 ; reasoning_effort low / medium / high regle les tokens
    # de raisonnement factures. 0,1 + medium mesures (src/generation/groq_llm.py).
    llm_temperature: float = Field(0.1, ge=0, le=2)
    llm_reasoning_effort: Literal["low", "medium", "high"] = "medium"
    # Output caps, reasoning included. Longest answers seen: ~1 600 tokens of
    # text, ~1 900 with the reasoning. OpenRouter reserves the credit of the cap
    # before the call (without one, the whole context: 402 on a low balance).
    answer_max_tokens: int = Field(4096, ge=256)
    planner_max_tokens: int = Field(2048, ge=256)

    # Classifieur Prompt Guard 2 (Groq, quota separe : 14 400 requetes/jour,
    # 15 000 tokens/min) : si active, chaque chunk est score A L'INGESTION (score
    # stocke dans le payload Qdrant, aucun appel a la requete) et les chunks au
    # seuil sont ecartes. DESACTIVE par defaut : 5/10 jailbreaks detectes, mais
    # 11 des 1 555 chunks reels (0,7 %) au-dessus du seuil, tous du vrai cours
    # (syntaxe PL/SQL, commandes shell, OCR bruite ; 4 a > 0,99, donc aucun
    # seuil ne les separe) ; et ~30 min d'ingestion en plus par reindexation.
    injection_classifier: bool = False
    injection_classifier_llm: str = "groq:meta-llama/llama-prompt-guard-2-86m"
    injection_threshold: float = Field(0.5, ge=0, le=1)

    # multilingual-e5-small : multilingue FR/EN/AR, 384 dimensions, fenetre de 512
    # tokens (MiniLM, l'ancien modele, tronquait 42 a 50 % des chunks a 128 tokens).
    # Mesure : Recall@10 avant rerank 0,806 -> 0,894, MRR 0,592 -> 0,748.
    # Changer de modele => nouvelle collection (la dimension est verifiee a l'ouverture).
    embedding_model: str = "intfloat/multilingual-e5-small"
    # Cross-encoder multilingue entraine sur mMARCO, leger, gratuit
    reranker_model: str = "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"

    # Candidats envoyes au reranker : son cout (CPU) est proportionnel a ce nombre.
    top_k_retrieval: int = Field(30, ge=1)
    # Chunks gardes apres rerank (contexte du LLM)
    top_k_reranked: int = Field(10, ge=1)
    # Marge du filtre relatif apres rerank (src/retrieval/reranker.py) : on garde
    # les chunks a moins de RERANK_MARGIN points du meilleur score. "inf" = les
    # TOP_K_RERANKED meilleurs sans filtre. Echelle propre au reranker.
    # 4 (01/12/2026) : 2,5 ecartait des pages trouvees (54 % des questions avec
    # une seule page, 10/50 pages perdues sur les questions a plusieurs pages) ;
    # Recall@10 apres rerank 0,912 -> 0,928 (6 : identique, 1,7 page de plus) ;
    # faithfulness 0,88 -> 0,94, 13 % de tokens en plus.
    rerank_margin: float = Field(4.0, gt=0)

    # Expansion de requete, desactivee. Ablation sur 82 items (31/10/2026) : apres
    # rerank, MRR 0,906 (reecriture seule) / 0,918 (+ multi-query + HyDE) / 0,911
    # (sans HyDE) / 0,901 (sans multi-query), Recall@10 0,912 / 0,896 / 0,891 /
    # 0,890 : ecarts de 1 a 2 questions, le reranker absorbe le gain. Le
    # multi-query seul DEGRADE les candidats (MRR 0,798 -> 0,723). L'expansion
    # coute un appel LLM par question (100 % contre 11 % : seules les questions
    # avec historique appellent le planificateur) et ~0,5-0,8 s de recherche.
    # La reecriture des questions de suivi reste active.
    use_multi_query: bool = False
    use_hyde: bool = False
    multi_query_count: int = Field(3, ge=1, le=10)
    # Questions a plusieurs parties : sous-questions du planificateur, recherche
    # et rerank PAR sous-question. Planificateur appele seulement si
    # query_planner.looks_multipart() se declenche.
    use_decomposition: bool = True
    max_sub_questions: int = Field(4, ge=2, le=10)

    # Refus decide par le code : si le meilleur score du reranker est sous ce
    # seuil, aucun passage n'est juge pertinent : refus localise SANS appel au
    # LLM (plus fiable qu'une consigne de prompt, et gratuit). Valeur calibree
    # par evaluation/calibrate_refusal.py sur les questions avec / sans reponse
    # du jeu de test ; vide = porte desactivee (le prompt decide seul).
    # Calibre le 31/10/2026 sur driverag_v2 + e5-small + reecriture, reranker
    # mmarco-mMiniLMv2 : 82 % des questions sans reponse refusees, 0 faux refus
    # (evaluation/runs/2026-10-31_0151_retrieval_rewrite.json). A recalibrer a
    # chaque changement de reranker, d'embedder ou de chunking.
    refusal_threshold: Optional[float] = -2.25
    # Before a refusal by the gate, one short LLM call rewrites the question
    # with the words of the closest passages, then search and rerank again
    # (src/retrieval/second_chance.py). No call when the gate lets it through.
    second_chance: bool = True

    @field_validator("qdrant_url")
    @classmethod
    def _http_url(cls, value: str) -> str:
        if not value.startswith(("http://", "https://")):
            raise ValueError("must start with http:// or https://")
        return value.rstrip("/")

    @field_validator("ollama_base_url")
    @classmethod
    def _ollama_url(cls, value: str) -> str:
        return cls._http_url(value)

    @field_validator("llm_provider")
    @classmethod
    def _known_provider(cls, value: str) -> str:
        if value not in PROVIDERS:
            raise ValueError(f"unknown provider {value!r} (expected one of: {', '.join(PROVIDERS)})")
        return value

    @field_validator("planner_llm", "direct_llm", "tutor_llm", "judge_llm", "injection_classifier_llm")
    @classmethod
    def _model_ref(cls, value: Optional[str]) -> Optional[str]:
        return None if value is None else str(parse_model_ref(value))

    @field_validator("refusal_threshold", "groq_api_key", "openrouter_api_key", "nvidia_api_key",
                     "cerebras_api_key", "sambanova_api_key", "gemini_api_key", "mistral_api_key",
                     "github_models_token",
                     "google_drive_folder_id", "conversations_db", "settings_db", "secret_key_file", "ffmpeg_dir",
                     "accounts_db", "google_oauth_client_id", "google_oauth_client_secret",
                     "smtp_host", "smtp_user", "smtp_password", "mail_from",
                     "planner_llm", "direct_llm", "tutor_llm",
                     mode="before")
    @classmethod
    def _empty_is_none(cls, value):
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("refusal_threshold")
    @classmethod
    def _finite(cls, value: Optional[float]) -> Optional[float]:
        if value is not None and not math.isfinite(value):
            raise ValueError("must be a finite number, or empty to disable the gate")
        return value

    @model_validator(mode="after")
    def _consistent(self) -> "Settings":
        if self.top_k_reranked > self.top_k_retrieval:
            raise ValueError(f"TOP_K_RERANKED ({self.top_k_reranked}) cannot exceed "
                             f"TOP_K_RETRIEVAL ({self.top_k_retrieval})")
        if self.chunk_overlap >= self.chunk_size:
            raise ValueError(f"CHUNK_OVERLAP ({self.chunk_overlap}) must be smaller than CHUNK_SIZE ({self.chunk_size})")
        return self


def load_settings(**overrides) -> Settings:
    """Lit et valide les reglages ; ConfigError lisible si une valeur est invalide."""
    try:
        return Settings(**overrides)
    except ValidationError as e:
        problems = []
        for error in e.errors():
            name = ".".join(str(part) for part in error["loc"]).upper()
            message = error["msg"].removeprefix("Value error, ")
            problems.append(f"  - {name}: {message}" if name else f"  - {message}")
        raise ConfigError(f"Invalid configuration (environment or {ENV_FILE.name}):\n" + "\n".join(problems)) from None


settings = load_settings()


# ─── Noms exportes (interface du reste du code) ──────────
def _secret(value: Optional[SecretStr]) -> Optional[str]:
    return value.get_secret_value() if value else None


GROQ_API_KEY = _secret(settings.groq_api_key)
OPENROUTER_API_KEY = _secret(settings.openrouter_api_key)
NVIDIA_API_KEY = _secret(settings.nvidia_api_key)
CEREBRAS_API_KEY = _secret(settings.cerebras_api_key)
SAMBANOVA_API_KEY = _secret(settings.sambanova_api_key)
GEMINI_API_KEY = _secret(settings.gemini_api_key)
MISTRAL_API_KEY = _secret(settings.mistral_api_key)
GITHUB_MODELS_TOKEN = _secret(settings.github_models_token)
OLLAMA_BASE_URL = settings.ollama_base_url
GOOGLE_DRIVE_FOLDER_ID = settings.google_drive_folder_id

QDRANT_URL = settings.qdrant_url
QDRANT_COLLECTION = settings.qdrant_collection
QDRANT_TIMEOUT = settings.qdrant_timeout
DRIVE_CACHE_DIR = settings.drive_cache_dir
OCR_ENABLED = settings.ocr_enabled
OCR_MIN_CHARS = settings.ocr_min_chars
OCR_MIN_CONFIDENCE = settings.ocr_min_confidence
OCR_MAX_PAGES = settings.ocr_max_pages
CONVERSATIONS_DB = Path(settings.conversations_db) if settings.conversations_db else ROOT_DIR / "data" / "conversations.db"
SETTINGS_DB = Path(settings.settings_db) if settings.settings_db else ROOT_DIR / "data" / "settings.db"
SECRET_KEY_FILE = Path(settings.secret_key_file) if settings.secret_key_file else ROOT_DIR / "data" / "secret.key"
ACCOUNTS_DB = Path(settings.accounts_db) if settings.accounts_db else ROOT_DIR / "data" / "accounts.db"
SESSION_DAYS = settings.session_days
COOKIE_SECURE = settings.cookie_secure
SHARED_KEY_DAILY_REQUESTS = settings.shared_key_daily_requests
GOOGLE_OAUTH_CLIENT_ID = settings.google_oauth_client_id
GOOGLE_OAUTH_CLIENT_SECRET = _secret(settings.google_oauth_client_secret)
FRONTEND_URL = settings.frontend_url.rstrip("/")
SMTP_HOST = settings.smtp_host
SMTP_PORT = settings.smtp_port
SMTP_USER = settings.smtp_user
SMTP_PASSWORD = _secret(settings.smtp_password)
MAIL_FROM = settings.mail_from or settings.smtp_user
MAIL_API = settings.mail_api
MAIL_API_KEY = _secret(settings.mail_api_key)
FFMPEG_DIR = settings.ffmpeg_dir

MAX_UPLOAD_MB = settings.max_upload_mb
MAX_AUDIO_MB = settings.max_audio_mb
MAX_MESSAGE_CHARS = settings.max_message_chars
PRELOAD_MODELS = settings.preload_models
LOG_LEVEL = settings.log_level
LOG_FORMAT = settings.log_format

CHUNK_SIZE = settings.chunk_size
CHUNK_OVERLAP = settings.chunk_overlap
CONTEXTUAL_HEADER = settings.contextual_header
BM25_AVGDL = settings.bm25_avgdl

LLM_PROVIDER = settings.llm_provider
LLM_MODEL = settings.llm_model
# Modele de chaque role, valeurs de repli (src/llm/client.py : model_for ; les
# choix faits dans l'interface passent avant). None = suit le modele de reponse.
RAG_LLM = ModelRef(LLM_PROVIDER, LLM_MODEL)
PLANNER_LLM = parse_model_ref(settings.planner_llm) if settings.planner_llm else None
DIRECT_LLM = parse_model_ref(settings.direct_llm) if settings.direct_llm else None
TUTOR_LLM = parse_model_ref(settings.tutor_llm) if settings.tutor_llm else None
JUDGE_LLM = parse_model_ref(settings.judge_llm)
LLM_TEMPERATURE = settings.llm_temperature
LLM_REASONING_EFFORT = settings.llm_reasoning_effort
ANSWER_MAX_TOKENS = settings.answer_max_tokens
PLANNER_MAX_TOKENS = settings.planner_max_tokens

INJECTION_CLASSIFIER = settings.injection_classifier
INJECTION_CLASSIFIER_LLM = parse_model_ref(settings.injection_classifier_llm)
INJECTION_THRESHOLD = settings.injection_threshold

EMBEDDING_MODEL = settings.embedding_model
RERANKER_MODEL = settings.reranker_model

TOP_K_RETRIEVAL = settings.top_k_retrieval
TOP_K_RERANKED = settings.top_k_reranked
RERANK_MARGIN = settings.rerank_margin

USE_MULTI_QUERY = settings.use_multi_query
USE_HYDE = settings.use_hyde
MULTI_QUERY_COUNT = settings.multi_query_count
USE_DECOMPOSITION = settings.use_decomposition
MAX_SUB_QUESTIONS = settings.max_sub_questions

REFUSAL_THRESHOLD = settings.refusal_threshold
SECOND_CHANCE = settings.second_chance

# ─── Types de fichiers pris en charge ────────────────────
SUPPORTED_MIME_TYPES = {
    "application/pdf": "pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "text/plain": "txt",
    "text/markdown": "md",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": "pptx",
    # Natifs Google : exportes en PDF par gdrive_loader (vrais numeros de page)
    "application/vnd.google-apps.document": "gdoc",
    "application/vnd.google-apps.presentation": "gslides",
}
