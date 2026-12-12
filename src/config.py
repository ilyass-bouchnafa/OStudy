"""
src/config.py

Settings of the application, read and VALIDATED once at startup
(pydantic-settings) from the environment variables and the .env file at the
root. An invalid value stops the startup with a message naming the variable,
instead of an error in the middle of a request.

Three families:
  - environment: where the application runs (URLs, paths, secrets, limits);
  - calibrated: values MEASURED on the evaluation set; changing one is a new
    experiment (and often a reindexing), never a mere preference;
  - user's choices: free to change without measuring again. They can also be
    set in the interface (settings database), which wins over .env.

The UPPERCASE names exported at the bottom of the file are the interface for
the rest of the code (from src.config import TOP_K_RETRIEVAL).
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

# Third-party libraries (LangSmith, Hugging Face) read their own variables in
# os.environ: .env is loaded there without overwriting the environment.
# No default value is written there from here.
load_dotenv(ENV_FILE)


class ConfigError(ValueError):
    """Invalid configuration: the message lists every faulty variable."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ENV_FILE, env_file_encoding="utf-8",
                                      extra="ignore", case_sensitive=False)

    # ─── Environment ─────────────────────────────────────
    # Keys of the LLM providers (src/llm/providers.py); only the one of the
    # provider in use is needed. Ollama asks for none.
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
    # VERSIONED collections: a change of chunking or embedder creates a new
    # collection (full indexing) instead of overwriting the old one; going back =
    # changing this value. History:
    #   driverag     chunker v1 + MiniLM (first baseline)
    #   driverag_v2  chunker v2 + multilingual-e5-small (adopted on 2026-10-31)
    qdrant_collection: str = Field("driverag_v2", min_length=1)
    # Seconds. The client's default (5 s) is too short for heavy writes to Qdrant
    # under Docker Desktop / Windows (upsert of large files).
    qdrant_timeout: int = Field(60, ge=1)

    # Local copy of each Drive file, key = (drive_id, modifiedTime): a reindexing
    # only downloads the modified files again. Empty = disabled.
    drive_cache_dir: str = "data/drive_cache"
    # OCR of PDF pages without text (scans, photos of slides), local with
    # RapidOCR (src/ingestion/ocr.py). Only pages under ocr_min_chars are read;
    # lines read with less confidence are dropped. Engine chosen by measure:
    # evaluation/ocr_bench.py.
    ocr_enabled: bool = True
    ocr_min_chars: int = Field(20, ge=0)
    ocr_min_confidence: float = Field(0.5, ge=0, le=1)
    ocr_max_pages: int = Field(300, ge=1)   # per file: beyond, pages stay unread (a book takes ~1 h)
    # Conversations database; empty = data/conversations.db. The evaluation and
    # the tests use their own.
    conversations_db: Optional[str] = None
    # Settings entered in the interface (encrypted API keys, model per role);
    # empty = data/settings.db. Encryption key: a local file created on first use
    # (empty = data/secret.key), outside the repository; losing it makes the saved
    # keys unreadable (they only have to be entered again).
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
    # ffmpeg folder (Whisper), added to the PATH if it exists; empty = ffmpeg already in the PATH
    ffmpeg_dir: Optional[str] = None

    # Maximum size of a file sent to /upload and of a recording sent to
    # /transcribe; beyond it, 413 before the request body is read at all.
    max_upload_mb: int = Field(50, ge=1)
    max_audio_mb: int = Field(25, ge=1)
    # Maximum length of a question sent to /chat (characters); beyond it, 422.
    max_message_chars: int = Field(8000, ge=1)
    # Loads the embedder and the reranker when the server starts, in the
    # background: the first question no longer waits for them.
    preload_models: bool = True
    # Server logs: level, and "json" (one object per line) for Docker or a log collector
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_format: Literal["text", "json"] = "text"

    # ─── User's choices ──────────────────────────────────
    # Answer model (RAG mode): provider + its name at that provider.
    llm_provider: str = "groq"
    llm_model: str = Field("openai/gpt-oss-20b", min_length=1)
    # One model per role, written "provider:model"; empty = the answer model.
    planner_llm: Optional[str] = None   # rewriting of the questions, sub-questions
    direct_llm: Optional[str] = None    # Direct mode (without documents)
    tutor_llm: Optional[str] = None     # Tutor mode (the course first, then a general explanation)
    # Judge and test set generation (evaluation/llm.py): a stronger model than the
    # one evaluated, with its own quota.
    judge_llm: str = "groq:openai/gpt-oss-120b"

    # ─── Calibrated (measured; a change = a new experiment) ───
    # Chunking. A change requires reindexing.
    chunk_size: int = Field(1000, ge=100)
    chunk_overlap: int = Field(200, ge=0)
    # "folder/file — section" header added to the text seen by the embedding, BM25
    # and the reranker (src/retrieval/document_text.py). Changing it => reindex.
    contextual_header: bool = False

    # Average length of a chunk in tokens, for the BM25 normalization.
    # Fixed value (measured: 64 tokens with chunker v1, 76.5 with v2): a small
    # error breaks nothing, unlike an out-of-sync vocabulary.
    # Kept at 64: the adopted configuration was evaluated with it; adjusting it is
    # a new experiment (the sparse vectors have to be reindexed).
    bm25_avgdl: float = Field(64.0, gt=0)

    # gpt-oss is a reasoning model: its model card recommends temperature 1.0;
    # reasoning_effort low / medium / high sets how many reasoning tokens are
    # billed. 0.1 + medium were measured.
    llm_temperature: float = Field(0.1, ge=0, le=2)
    llm_reasoning_effort: Literal["low", "medium", "high"] = "medium"
    # Output caps, reasoning included. Longest answers seen: ~1 600 tokens of
    # text, ~1 900 with the reasoning. OpenRouter reserves the credit of the cap
    # before the call (without one, the whole context: 402 on a low balance).
    answer_max_tokens: int = Field(4096, ge=256)
    planner_max_tokens: int = Field(2048, ge=256)

    # Prompt Guard 2 classifier (Groq, separate quota: 14,400 requests/day,
    # 15,000 tokens/min): when enabled, each chunk is scored AT INGESTION (score
    # stored in the Qdrant payload, no call at query time) and the chunks at the
    # threshold are dropped. DISABLED by default: 5/10 jailbreaks detected, but 11
    # of the 1,555 real chunks (0.7%) above the threshold, all of them real course
    # content (PL/SQL syntax, shell commands, noisy OCR; 4 of them > 0.99, so no
    # threshold separates them); and ~30 min more ingestion per reindexing.
    injection_classifier: bool = False
    injection_classifier_llm: str = "groq:meta-llama/llama-prompt-guard-2-86m"
    injection_threshold: float = Field(0.5, ge=0, le=1)

    # multilingual-e5-small: multilingual FR/EN/AR, 384 dimensions, window of 512
    # tokens (MiniLM, the previous model, truncated 42 to 50% of the chunks at 128
    # tokens). Measured: Recall@10 before the rerank 0.806 -> 0.894, MRR 0.592 -> 0.748.
    # Another model => a new collection (the dimension is checked at opening).
    embedding_model: str = "intfloat/multilingual-e5-small"
    # Multilingual cross-encoder trained on mMARCO, light, free
    reranker_model: str = "cross-encoder/mmarco-mMiniLMv2-L12-H384-v1"

    # Candidates sent to the reranker: its cost (CPU) is proportional to this number.
    top_k_retrieval: int = Field(30, ge=1)
    # Chunks kept after the rerank (the LLM's context)
    top_k_reranked: int = Field(10, ge=1)
    # Margin of the relative filter after the rerank (src/retrieval/reranker.py):
    # the chunks within RERANK_MARGIN points of the best score are kept. "inf" =
    # the TOP_K_RERANKED best, unfiltered. Scale specific to the reranker.
    # 4 (2026-12-01): 2.5 dropped pages that had been found (54% of the questions
    # left with a single page, 10/50 pages lost on questions with several pages);
    # Recall@10 after rerank 0.912 -> 0.928 (6: identical, 1.7 more pages);
    # faithfulness 0.88 -> 0.94, 13% more tokens.
    rerank_margin: float = Field(4.0, gt=0)

    # Query expansion, disabled. Ablation on 82 items (2026-10-31): after the
    # rerank, MRR 0.906 (rewriting only) / 0.918 (+ multi-query + HyDE) / 0.911
    # (without HyDE) / 0.901 (without multi-query), Recall@10 0.912 / 0.896 /
    # 0.891 / 0.890: differences of 1 or 2 questions, the reranker absorbs the
    # gain. Multi-query alone DEGRADES the candidates (MRR 0.798 -> 0.723). The
    # expansion costs one LLM call per question (100% against 11%: only questions
    # with a history call the planner) and ~0.5-0.8 s of search.
    # Rewriting follow-up questions stays enabled.
    use_multi_query: bool = False
    use_hyde: bool = False
    multi_query_count: int = Field(3, ge=1, le=10)
    # Multi-part questions: sub-questions from the planner, search and rerank PER
    # sub-question. The planner is only called when query_planner.looks_multipart()
    # matches.
    use_decomposition: bool = True
    max_sub_questions: int = Field(4, ge=2, le=10)

    # Refusal decided by the code: when the reranker's best score is below this
    # threshold, no passage is judged relevant: localized refusal WITHOUT an LLM
    # call (more reliable than a prompt instruction, and free). Value calibrated
    # by evaluation/calibrate_refusal.py on the questions with / without an answer
    # in the test set; empty = gate disabled (the prompt alone decides).
    # Calibrated on 2026-10-31 on driverag_v2 + e5-small + rewriting, reranker
    # mmarco-mMiniLMv2: 82% of the unanswerable questions refused, 0 false refusal
    # (evaluation/runs/2026-10-31_0151_retrieval_rewrite.json). To calibrate again
    # whenever the reranker, the embedder or the chunking changes.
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
    """Reads and validates the settings; a readable ConfigError if a value is invalid."""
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


# ─── Exported names (interface for the rest of the code) ─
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
# Model of each role, fallback values (src/llm/client.py: model_for; the
# choices made in the interface come first). None = follows the answer model.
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

# ─── Supported file types ────────────────────────────────
SUPPORTED_MIME_TYPES = {
    "application/pdf": "pdf",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "docx",
    "text/plain": "txt",
    "text/markdown": "md",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": "pptx",
    # Google native files: exported to PDF by gdrive_loader (real page numbers)
    "application/vnd.google-apps.document": "gdoc",
    "application/vnd.google-apps.presentation": "gslides",
}
