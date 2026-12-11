"""
backend/main.py

API FastAPI de OStudy. Modeles de requete et de reponse : backend/schemas.py.

Concurrence : FastAPI execute les `async def` SUR la boucle d'evenements.
Tout appel bloquant (Drive, Whisper, extraction, cross-encoder) y gele
TOUTES les requetes, /health compris. Regle suivie ici :
  - routes purement bloquantes -> `def` (FastAPI les execute dans un
    threadpool) : /upload, /transcribe, /files, /health...
  - /chat reste async ; le travail CPU y passe par asyncio.to_thread et
    les appels LLM sont async ;
  - /sync lance le sync dans un thread et repond 202 tout de suite ; la
    progression se lit sur GET /sync/status.
"""

import asyncio
import json
import logging
import os
import sys
import threading
import time
import uuid
from urllib.parse import quote
from contextlib import asynccontextmanager
from pathlib import Path

import openai
from googleapiclient.errors import HttpError
from fastapi import Depends, FastAPI, File, HTTPException, Request, UploadFile
from fastapi import Path as PathParam
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response, StreamingResponse
from qdrant_client.http.exceptions import ResponseHandlingException

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from backend.accounts_routes import bind_account, current_user
from backend.accounts_routes import router as accounts_router
from backend.learner_routes import router as learner_router
from backend.settings_routes import router as settings_router
from backend.skills_routes import router as skills_router
from backend.schemas import (
    ChatRequest,
    FlashcardMarkRequest,
    FlashcardMarkResponse,
    QuizAnswerRequest,
    QuizAnswerResponse,
    ChatResponse,
    ClearRequest,
    ClearResponse,
    DeleteMessagesRequest,
    DeleteMessagesResponse,
    DocumentView,
    DriveConnect,
    Feedback,
    FeedbackRequest,
    ImportJob,
    ScopeRequest,
    ScopeView,
    SkillTry,
    ReadingPlan,
    ReadingPlanRequest,
    ReadPiece,
    ReadPieceRequest,
    StudyRequest,
    StudyResponse,
    ErrorResponse,
    CourseSuggestion,
    ExamCourse,
    ExamMark,
    ExportRequest,
    DriveSourceRequest,
    FileAction,
    FolderBrowse,
    FolderPicked,
    GoogleAccounts,
    AccountRemoved,
    DriveFolders,
    LocalSourceRequest,
    SourceInfo,
    SourceRemoved,
    FileEntry,
    Health,
    HistoryMessage,
    SyncStarted,
    SyncStatus,
    ThreadSummary,
    Transcription,
)
from src import logging_setup, workspace
from src.config import (FFMPEG_DIR, LOG_FORMAT, LOG_LEVEL, MAX_AUDIO_MB, MAX_UPLOAD_MB, PRELOAD_MODELS,
                        SUPPORTED_MIME_TYPES)

logging_setup.configure(LOG_LEVEL, LOG_FORMAT)
from src.document_view import build_view
from src.generation.conversation_store import (answer_quiz, append_message, delete_messages, mark_flashcard, get_messages, get_scope, list_threads, set_feedback,
                                                  set_scope)
from src.generation.llm_chain import ask_async, clear_memory
from src.generation.llm_direct import ask_direct
from src.export_docx import markdown_to_docx
from src.generation.study import StudyError, full_plan, make_study, read_piece
from src import skills as skill_library
from src.ingestion import auth as drive_auth
from src.ingestion import file_registry, gdrive_loader, google_accounts, import_queue, sources, sync_manager
from src.ingestion.gdrive_loader import DriveAuthRequired
from src.ingestion.sync_manager import (
    SyncInProgress,
    exclude_file,
    get_auto_sync_status,
    restore_file,
    start_auto_sync,
    remove_source,
    start_background_sync,
    stop_auto_sync,
)
from src.llm import client as llm_client
from src.llm.client import ProviderNotConfigured, QuotaExhausted, SharedQuotaUsed
from src.llm.providers import PROVIDERS, parse_model_ref
from src.retrieval.embedder import get_embedder
from src.retrieval.reranker import get_reranker
from src.retrieval.exam_course import suggest_course
from src.retrieval.scope import InvalidScope, folders_of
from src.retrieval.scope import resolve as resolve_scope
from src.retrieval.scope import validate as validate_scope
from src.transcription.whisper_service import transcribe_audio

logger = logging.getLogger("ostudy.api")

# Whisper appelle ffmpeg par le PATH
if FFMPEG_DIR and os.path.isdir(FFMPEG_DIR):
    os.environ["PATH"] = FFMPEG_DIR + os.pathsep + os.environ.get("PATH", "")


# ─── Erreurs ─────────────────────────────────────────────
# Le client ne recoit jamais le texte d'une exception (chemins, URL internes,
# details des fournisseurs) : un message stable, et pour une erreur inconnue
# un identifiant a retrouver dans le journal du serveur.

def _http_error(action: str, exc: Exception) -> HTTPException:
    """A appeler dans un bloc except. Erreurs connues -> code et message utiles."""
    if isinstance(exc, DriveAuthRequired):
        return HTTPException(503, detail=str(exc))   # message ecrit par nous : la commande a lancer
    if isinstance(exc, PermissionError):
        return HTTPException(403, detail=str(exc))
    if isinstance(exc, ProviderNotConfigured):
        return HTTPException(503, detail=str(exc))   # message ecrit par nous : la variable a definir
    if isinstance(exc, SharedQuotaUsed):
        return HTTPException(429, detail="Your account used its share of the server's keys for today. Add your "
                                         "own key in Settings → Models, or try again tomorrow.")
    if isinstance(exc, QuotaExhausted):
        return HTTPException(429, detail="The daily quota of the language model is used up and no other provider "
                                         "answered. Add a key for another provider in Settings, or try tomorrow.")
    if isinstance(exc, openai.RateLimitError):
        return HTTPException(429, detail="The language model's rate limit is reached. "
                                         "Try again in a minute, or tomorrow if the daily quota is used up.")
    if isinstance(exc, openai.AuthenticationError):
        return HTTPException(503, detail="The language model provider rejected the API key. Check the key "
                                         "of the configured provider.")
    if isinstance(exc, openai.APIConnectionError):
        return HTTPException(503, detail="The language model provider cannot be reached.")
    if isinstance(exc, ResponseHandlingException):
        return HTTPException(503, detail="The search index (Qdrant) cannot be reached. Is it running?")
    error_id = uuid.uuid4().hex[:8]
    logger.exception("%s failed [error %s]", action, error_id)
    return HTTPException(500, detail=f"{action} failed. See the server log (error {error_id}).")


# ─── Demarrage ───────────────────────────────────────────

def _preload_models() -> None:
    """Embedder et reranker charges avant la premiere question (quelques secondes sur CPU)."""
    try:
        get_embedder()
        get_reranker()
        logger.info("Embedder and reranker loaded")
    except Exception:
        logger.exception("Model preloading failed; models will load on the first question")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # No data without an account: a route that forgot the session fails instead of reading another's
    workspace.set_strict(True)
    start_auto_sync(interval_seconds=1800)
    if PRELOAD_MODELS:
        # Thread : le serveur repond (/health) pendant le chargement
        threading.Thread(target=_preload_models, name="preload-models", daemon=True).start()
    yield
    stop_auto_sync()
    workspace.set_strict(False)



# Every route goes through bind_account: a session, and the workspace of its account (src/workspace.py)
app = FastAPI(title="OStudy API", version="2.0.0", lifespan=lifespan, dependencies=[Depends(bind_account)])
app.include_router(accounts_router)
app.include_router(settings_router)
app.include_router(skills_router)
app.include_router(learner_router)

MAX_UPLOAD_BYTES = MAX_UPLOAD_MB * 1024 * 1024
MAX_AUDIO_BYTES = MAX_AUDIO_MB * 1024 * 1024
# Le corps multipart contient, en plus du fichier, la frontiere et les en-tetes
_MULTIPART_OVERHEAD = 64 * 1024


def _body_limit(path: str):
    return {"/upload": MAX_UPLOAD_BYTES, "/transcribe": MAX_AUDIO_BYTES}.get(path)


@app.middleware("http")
async def limit_body_size(request: Request, call_next):
    """
    Refuse un fichier trop gros AVANT que le serveur lise le corps : sans
    cela, Starlette ecrit tout le fichier sur disque puis le handler le lit
    en memoire, quelle que soit sa taille.
    """
    limit = _body_limit(request.url.path)
    if limit is not None and request.method == "POST":
        length = request.headers.get("content-length")
        if length is None:
            return JSONResponse({"detail": "Content-Length header required"}, status_code=411)
        if not length.isdigit() or int(length) > limit + _MULTIPART_OVERHEAD:
            return JSONResponse({"detail": _too_large(limit)}, status_code=413)
    return await call_next(request)


def _too_large(limit: int) -> str:
    return f"File too large (maximum {limit // (1024 * 1024)} MB)"


def _read_limited(upload: UploadFile, limit: int) -> bytes:
    """Lit au plus limit + 1 octets : un fichier plus gros est refuse sans etre charge en entier."""
    data = upload.file.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(status_code=413, detail=_too_large(limit))
    return data


# Asked every second or so by the interface: logged only when they fail (or at DEBUG)
_POLLED = ("/health", "/files", "/sources", "/sync/status", "/accounts", "/settings/local", "/imports")


@app.middleware("http")
async def request_context(request: Request, call_next):
    """
    Each request gets an id (the caller's X-Request-ID, or a new one): every
    log line written while serving it carries it, and so does the response.
    One line per request: method, path, status, duration.
    """
    rid = logging_setup.new_request_id(request.headers.get("x-request-id"))
    token = logging_setup.request_id.set(rid)
    start = time.perf_counter()
    try:
        response = await call_next(request)
        duration_ms = round((time.perf_counter() - start) * 1000)
        response.headers["X-Request-ID"] = rid
        quiet = request.url.path.startswith(_POLLED) and response.status_code < 400
        logger.log(logging.DEBUG if quiet else logging.INFO, "%s %s %d %d ms", request.method, request.url.path,
                   response.status_code, duration_ms,
                   extra={"method": request.method, "path": request.url.path, "status": response.status_code,
                          "duration_ms": duration_ms})
        return response
    except Exception:
        logger.exception("%s %s failed", request.method, request.url.path)
        raise
    finally:
        logging_setup.request_id.reset(token)


# Ajoute APRES les autres : le dernier middleware ajoute est le plus externe,
# et une reponse 413 doit elle aussi porter les en-tetes CORS.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID"],
)


# ─── Routes ──────────────────────────────────────────────

@app.get("/health", response_model=Health)
def health(request: Request):
    """Public (the interface's "offline" notice); the account's state only with a session."""
    if current_user(request) is None:
        return {"status": "ok"}
    return {
        "status": "ok",
        "signed_in": True,
        "sync": get_auto_sync_status(),
        "indexed_files": file_registry.count_indexed(),
        "drive": drive_auth.drive_status(),
        "llm": llm_client.quota_status(),
    }


@app.post("/drive/connect", response_model=DriveConnect, status_code=202, responses={503: {"model": ErrorResponse}})
def drive_connect():
    """
    "Reconnect Google Drive" : la page de consentement de Google s'ouvre dans le
    navigateur de cette machine (meme autorisation que la commande
    `python -m src.ingestion.auth`) ; l'etat se lit ensuite dans /health (drive).
    """
    if not os.path.exists(drive_auth.CREDENTIALS_FILE):
        raise HTTPException(503, detail=f"No OAuth client: save it as {drive_auth.CREDENTIALS_FILE} first.")
    return {"started": drive_auth.start_connect()}


@app.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest):
    """
    thread_id : genere par le frontend a chaque nouvelle conversation et
    garde ensuite ; l'historique vit dans SQLite, scope par thread_id, donc
    une conversation se retrouve apres un refresh ou un redemarrage. En
    mono-utilisateur local, il suffit comme cle d'isolation ; en
    multi-utilisateur, il devra etre lie a l'utilisateur.
    """
    thread_id = req.thread_id or str(uuid.uuid4())
    try:
        result = await _answer(req, thread_id)
    except Exception as e:
        raise _http_error("Answering", e) from e
    return _chat_payload(req, thread_id, result)


DISCONNECT_CHECK_S = 0.3


@app.post("/chat/stream", responses={200: {"content": {"application/x-ndjson": {}},
                                           "description": "One JSON object per line"}})
async def chat_stream(req: ChatRequest, request: Request):
    """
    Meme reponse que /chat, suivie pendant qu'elle se fait, une ligne JSON par
    evenement : {"type": "stage", "stage": ...} (searching, ranking,
    second_chance, writing), {"type": "text", "text": ...} (toute la reponse
    jusque-la, citations deja resolues), puis {"type": "done", ...} (les champs
    de /chat) ou {"type": "error", "status": ..., "message": ...}. Le client
    qui se deconnecte arrete la reponse : rien n'est enregistre.
    """
    thread_id = req.thread_id or str(uuid.uuid4())
    events: asyncio.Queue = asyncio.Queue()

    async def run():
        try:
            result = await _answer(req, thread_id, on_event=events.put_nowait)
            events.put_nowait({"type": "done", **_chat_payload(req, thread_id, result)})
        except Exception as e:
            error = _http_error("Answering", e)
            events.put_nowait({"type": "error", "status": error.status_code, "message": error.detail})
        finally:
            events.put_nowait(None)

    task = asyncio.create_task(run())

    async def watch():
        # The server only notices a closed page when it next writes: watched here,
        # so a stopped answer ends at once and is never saved
        while not task.done():
            if await request.is_disconnected():
                task.cancel()
                return
            await asyncio.sleep(DISCONNECT_CHECK_S)

    watcher = asyncio.create_task(watch())

    async def lines():
        try:
            while (event := await events.get()) is not None:
                yield json.dumps(event, ensure_ascii=False) + "\n"
        finally:
            task.cancel()
            watcher.cancel()

    return StreamingResponse(lines(), media_type="application/x-ndjson")


async def _answer(req: ChatRequest, thread_id: str, on_event=None) -> dict:
    followed = {"on_event": on_event} if on_event else {}
    token = llm_client.prefer(parse_model_ref(req.model) if req.model else None)  # checked by ChatRequest
    try:
        if req.mode in ("rag", "tutor"):
            scope = None if req.search_all else resolve_scope(get_scope(thread_id))
            if req.mode == "tutor":
                followed["explain_anyway"] = req.explain_anyway
                followed["move"] = req.move
                followed["in_course"] = req.in_course
                followed["learn"] = True            # what the student says of themself may be deduced
            return await ask_async(question=req.message, thread_id=thread_id, scope=scope, mode=req.mode, **followed)
        if req.mode == "direct":
            return await ask_direct(req.message, thread_id=thread_id, **followed)
        raise ValueError(f"unknown answer mode {req.mode!r}")
    finally:
        llm_client.reset_preferred(token)


def _chat_payload(req: ChatRequest, thread_id: str, result: dict) -> dict:
    usage = result.get("usage") or {}
    return {
        "answer": result.get("answer", ""),
        "sources": result.get("sources", []),
        "refused": result.get("refused", False),   # porte de refus ou NO_ANSWER
        "unsourced": result.get("unsourced", False),
        "message_ids": result.get("message_ids", []),
        "mode": req.mode,
        "thread_id": thread_id,
        "model": usage.get("model"),
        "notice": _fallback_notice(usage),
        "truncated": bool(usage.get("truncated")),
        "scope": result.get("scope"),
        "suggestions": result.get("suggestions", []),
        "verdict": result.get("verdict"),
        "policy": result.get("policy"),
        "segments": result.get("segments"),
        "tutor_state": result.get("tutor_state"),
        "study": result.get("study"),
        "learned": result.get("learned"),
        "suggest_test": bool(result.get("suggest_test")),
    }


async def _run_skill(skill, thread_id: str, topic, count, save: bool, part=None, depth=None) -> dict:
    scope = resolve_scope(get_scope(thread_id))
    try:
        result = await make_study(skill, topic, scope, count, part=part, depth=depth)
    except StudyError as e:
        raise HTTPException(422, detail=str(e)) from e
    except Exception as e:
        raise _http_error("Running the skill", e) from e
    topic = (topic or "").strip() or None
    study_data = result.study(topic)
    scope_summary = scope.summary() if not topic or scope.active else None
    message_ids = [append_message(thread_id, "human", result.title, mode="study"),
                   append_message(thread_id, "ai", result.content, mode="study", sources=result.sources,
                                  scope=scope_summary, study=study_data)] if save else []
    usage = result.usage or {}
    return {"title": result.title, "answer": result.content, "sources": result.sources, "study": study_data,
            "message_ids": message_ids, "thread_id": thread_id, "model": usage.get("model"),
            "notice": _fallback_notice(usage), "scope": scope_summary}


DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


@app.post("/export/docx", responses={200: {"content": {DOCX_TYPE: {}}, "description": "The Word document"}})
def export_docx(req: ExportRequest):
    """Un resultat (reponse, fiche, tableau...) en document Word : titres, listes, tableaux et pages citees."""
    data = markdown_to_docx(req.title, req.content, [s.model_dump() for s in req.sources])
    name = " ".join("".join(c if c.isalnum() or c in "-_" else " " for c in req.title).split())[:80] or "OStudy"
    return Response(content=data, media_type=DOCX_TYPE,
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}.docx"})


@app.post("/study", response_model=StudyResponse, responses={404: {"model": ErrorResponse}, 422: {"model": ErrorResponse}})
async def study(req: StudyRequest):
    """
    Lance une skill (quiz, fiche, resume, ou une skill de l'utilisateur) sur
    ce qui est tape apres son etiquette ou sur les documents de la
    conversation ; chaque element cite sa page. Enregistre dans la
    conversation (mode "study", jamais relu comme historique RAG).
    """
    skill = skill_library.get_skill(req.skill or req.kind)
    if skill is None:
        raise HTTPException(404, detail="Unknown skill.")
    return await _run_skill(skill, req.thread_id, req.topic, req.count, save=True, part=req.part, depth=req.depth)


@app.post("/study/answer", response_model=QuizAnswerResponse, responses={404: {"model": ErrorResponse}})
def study_answer(req: QuizAnswerRequest):
    """
    The student's answer to a question of the tutor's "test me" quiz,
    checked here (the answers never leave the server before). The first
    answer is kept; the same request again gives the same result.
    """
    result = answer_quiz(req.thread_id, req.message_id, req.question, req.choice)
    if result is None:
        raise HTTPException(404, detail="No such question to answer in this conversation.")
    return result


@app.post("/study/flashcard", response_model=FlashcardMarkResponse, responses={404: {"model": ErrorResponse}})
def study_flashcard(req: FlashcardMarkRequest):
    """"I knew it" / "To review" on a card, kept with the conversation (a signal of the student's progress)."""
    if not mark_flashcard(req.thread_id, req.message_id, req.card, req.mark):
        raise HTTPException(404, detail="No such card in this conversation.")
    return {"card": req.card, "mark": req.mark}


@app.post("/study/plan", response_model=ReadingPlan, responses={422: {"model": ErrorResponse}})
async def study_reading_plan(req: ReadingPlanRequest):
    """Les morceaux qu'une lecture complete (resume, fiche, carte) prend en notes, et ceux deja lus."""
    scope = resolve_scope(get_scope(req.thread_id))
    try:
        return await full_plan((req.topic or "").strip() or None, scope)
    except StudyError as e:
        raise HTTPException(422, detail=str(e)) from e


@app.post("/study/read", response_model=ReadPiece, responses={422: {"model": ErrorResponse}})
async def study_read_piece(req: ReadPieceRequest):
    """Prend les notes d'un morceau du plan (un appel au modele), gardees pour les lectures suivantes."""
    scope = resolve_scope(get_scope(req.thread_id))
    try:
        return await read_piece((req.topic or "").strip() or None, scope, req.key)
    except StudyError as e:
        raise HTTPException(422, detail=str(e)) from e
    except Exception as e:
        raise _http_error("Reading the documents", e) from e


@app.post("/skills/try", response_model=StudyResponse, responses={422: {"model": ErrorResponse}})
async def try_skill(req: SkillTry):
    """Essai d'une skill avant de l'enregistrer, dans la conversation ouverte ; rien n'est enregistre."""
    try:
        draft = skill_library.draft_skill(req.name, req.description, req.instructions, req.input_mode, req.length)
    except skill_library.SkillError as e:
        raise HTTPException(422, detail=str(e)) from e
    return await _run_skill(draft, req.thread_id, req.topic, None, save=False)


_FALLBACK_REASONS = {
    "daily": "{wanted} has used up its daily quota",
    "rate": "{wanted} is at its per-minute limit",
    "too_long": "This conversation is too long for {wanted}",
    "unavailable": "{wanted} did not answer",
    "retired": "{wanted} no longer offers this model",
    "payment": "{wanted} now asks for a payment",
    "shared": "Your share of this server's {wanted} key is used up for today",
}


def _fallback_notice(usage: dict):
    """Reponse servie par un autre fournisseur que celui choisi (quota, limite, panne) : on le dit, avec la cause."""
    if not usage.get("fallback_from"):
        return None
    used, wanted = parse_model_ref(usage["model"]), parse_model_ref(usage["fallback_from"])
    cause = _FALLBACK_REASONS.get(usage.get("fallback_reason") or "daily", "{wanted} did not answer")
    return (f"{cause.format(wanted=PROVIDERS[wanted.provider].label)}: this answer comes from "
            f"{PROVIDERS[used.provider].label} ({used.model}).")


@app.get("/files", response_model=list[FileEntry])
def get_files():
    """Fichiers connus : imports en cours (queued / indexing), puis le registre : indexed / empty (aucun texte) / error (+ last_error) / excluded."""
    removing = sync_manager.removing_sources()      # removed during a sync, purged when it ends
    return import_queue.pending_files() + [f for f in file_registry.list_files() if f.get("source_id") not in removing]


@app.post("/sync", response_model=SyncStarted, status_code=202)
def sync_drive():
    """
    Lance un sync manuel en arriere-plan et repond immediatement (202).
    Resultat et progression : GET /sync/status (champs syncing,
    last_result, last_time).
    """
    started = start_background_sync()
    return SyncStarted(started=started, already_running=not started)


# ─── Sources ─────────────────────────────────────────────
# Les dossiers lus en plus du dossier Drive principal (src/ingestion/sources.py).
# Un ajout lance un sync en arriere-plan : les fichiers arrivent dans /files.

def _source_view(source: sources.Source, counts: dict, progress: dict | None = None) -> dict:
    return {**source.to_dict(), "files": counts.get(source.id, 0), "progress": (progress or {}).get(source.id),
            "account_email": google_accounts.email(source.account) if source.kind == sources.DRIVE else None}


@app.get("/sources", response_model=list[SourceInfo])
def list_sources():
    """Les sources, et pendant un sync ce qu'il fait pour chacune (fichier en cours, en attente, faits)."""
    counts, progress = file_registry.source_counts(), sync_manager.progress()
    return [_source_view(s, counts, progress) for s in sources.all_sources()]


@app.post("/sources/drive", response_model=SourceInfo, status_code=201,
          responses={400: {"model": ErrorResponse}, 503: {"model": ErrorResponse}})
def add_drive_source(req: DriveSourceRequest):
    """Un dossier Google Drive (lien ou identifiant), lu avec le compte connecte."""
    try:
        source = sources.add_drive_folder(req.link, req.name, req.account)
    except sources.SourceError as e:
        raise HTTPException(400, detail=str(e)) from e
    except Exception as e:
        raise _http_error("add a Drive folder", e) from e
    start_background_sync(source_id=source.id)
    return _source_view(source, {})


@app.post("/sources/local", response_model=SourceInfo, status_code=201, responses={400: {"model": ErrorResponse}})
def add_local_source(req: LocalSourceRequest):
    """Un dossier de l'ordinateur ou tourne le serveur, lu sur place (rien n'est copie)."""
    try:
        source = sources.add_local_folder(req.path, req.name)
    except sources.ComputerOwnerOnly as e:
        raise HTTPException(403, detail=str(e)) from e
    except sources.SourceError as e:
        raise HTTPException(400, detail=str(e)) from e
    start_background_sync(source_id=source.id)
    return _source_view(source, {})


# ─── Google accounts ─────────────────────────────────────
# Plusieurs comptes Google (ecole, personnel) : chaque dossier Drive est lu avec
# le sien. Le compte principal est celui du dossier du .env (token.json).

@app.get("/accounts", response_model=GoogleAccounts)
def list_google_accounts():
    used: dict = {}
    for source in sources.all_sources():
        if source.kind == sources.DRIVE:
            used.setdefault(source.account, []).append(source.name)
    accounts = [{**a, "sources": used.get(a["id"], [])} for a in google_accounts.all_accounts()]
    return {"accounts": accounts, **drive_auth.accounts_connect_status()}


@app.post("/accounts/connect", response_model=DriveConnect, status_code=202, responses={503: {"model": ErrorResponse}})
def connect_google_account():
    """
    "Connecter un autre compte Google" : la page de Google s'ouvre dans le
    navigateur de cette machine et demande quel compte ; suivi par GET /accounts.
    """
    if not os.path.exists(drive_auth.CREDENTIALS_FILE):
        raise HTTPException(503, detail=f"No OAuth client: save it as {drive_auth.CREDENTIALS_FILE} first.")
    return {"started": drive_auth.start_connect(another=True)}


@app.delete("/accounts/{account}", response_model=AccountRemoved,
            responses={400: {"model": ErrorResponse}, 404: {"model": ErrorResponse}, 409: {"model": ErrorResponse}})
def remove_google_account(account: str):
    """Retire un compte (son jeton est efface) ; refuse tant que des dossiers Drive sont lus avec lui."""
    if account == "main":
        raise HTTPException(400, detail="The main account is the one of the Drive folder set in .env.")
    if not any(a["id"] == account for a in google_accounts.all_accounts()):
        raise HTTPException(404, detail="Unknown account.")
    used = [s.name for s in sources.all_sources() if s.kind == sources.DRIVE and s.account == account]
    if used:
        raise HTTPException(409, detail="Remove its Drive folders first: " + ", ".join(used) + ".")
    google_accounts.remove(account)
    return {"id": account}


@app.get("/accounts/{account}/folders", response_model=DriveFolders,
         responses={400: {"model": ErrorResponse}, 404: {"model": ErrorResponse}, 503: {"model": ErrorResponse}})
def list_drive_folders(account: str, parent: str = "root"):
    """Les dossiers d'un compte pour en choisir un : root (Mon Drive), shared (partages avec moi) ou un id."""
    if not google_accounts.exists(account):
        raise HTTPException(404, detail="Unknown account.")
    try:
        return {"folders": gdrive_loader.list_folders(parent, account)}
    except ValueError as e:
        raise HTTPException(400, detail=str(e)) from e
    except HttpError as e:
        if e.resp.status in (403, 404):
            raise HTTPException(400, detail="This folder cannot be opened with this account.") from e
        raise _http_error("list Drive folders", e) from e
    except Exception as e:
        raise _http_error("list Drive folders", e) from e


@app.get("/sources/browse", response_model=FolderBrowse, responses={400: {"model": ErrorResponse}})
def browse_folders(path: str | None = None):
    """Les sous-dossiers d'un dossier de l'ordinateur du serveur (le dossier personnel par defaut)."""
    try:
        return sources.browse(path)
    except sources.ComputerOwnerOnly as e:
        raise HTTPException(403, detail=str(e)) from e
    except sources.SourceError as e:
        raise HTTPException(400, detail=str(e)) from e


@app.delete("/sources/{source_id}", response_model=SourceRemoved,
            responses={400: {"model": ErrorResponse}, 404: {"model": ErrorResponse}})
def delete_source(source_id: str):
    """
    Retire une source ajoutee et ses passages de l'index (le dossier lui-meme
    n'est pas touche). Pendant un sync : retiree de la liste tout de suite,
    ses passages a la fin du sync (later).
    """
    if sources.get_source(source_id) is None:
        raise HTTPException(404, detail="Unknown source.")
    try:
        removed = remove_source(source_id)
    except sources.SourceError as e:
        raise HTTPException(400, detail=str(e)) from e
    return {"id": source_id, **removed}


@app.post("/sources/pick-folder", response_model=FolderPicked, responses={400: {"model": ErrorResponse}})
def pick_local_folder():
    """
    Ouvre la fenetre "Choisir un dossier" du systeme sur l'ordinateur du
    serveur et attend le choix. available False : pas de fenetre possible
    (Docker, serveur distant), l'interface propose son navigateur de dossiers.
    """
    try:
        return {"available": True, "path": sources.pick_folder()}
    except sources.NoFolderDialog:
        return {"available": False, "path": None}
    except sources.ComputerOwnerOnly as e:
        raise HTTPException(403, detail=str(e)) from e
    except sources.SourceError as e:
        raise HTTPException(400, detail=str(e)) from e


@app.get("/sync/status", response_model=SyncStatus)
def sync_status():
    return get_auto_sync_status()


ALLOWED_UPLOADS = (".pdf", ".docx", ".txt", ".md", ".pptx")


@app.post("/upload", response_model=ImportJob,
          responses={400: {"model": ErrorResponse}, 403: {"model": ErrorResponse}, 413: {"model": ErrorResponse},
                     429: {"model": ErrorResponse}})
def upload_file(file: UploadFile = File(...)):
    """
    Importe UN fichier (l'interface en envoie plusieurs en parallele) : meme
    contenu deja present -> "duplicate", rien n'est envoye ; sinon envoi dans
    le dossier Drive indexe et indexation en arriere-plan ("queued", suivre
    GET /imports).
    """
    file_name = Path(file.filename or "").name
    file_extension = Path(file_name).suffix.lower()
    if file_extension not in ALLOWED_UPLOADS:
        raise HTTPException(400, detail=f"Unsupported format: {file_extension or 'none'}. "
                                        f"Accepted: {', '.join(ALLOWED_UPLOADS)}")
    file_bytes = _read_limited(file, MAX_UPLOAD_BYTES)
    try:
        return import_queue.submit(file_bytes, file_name, file_extension)
    except import_queue.QueueFull as e:
        raise HTTPException(429, detail=f"Too many files waiting: {e}. Try again in a moment.") from e
    except Exception as e:
        raise _http_error("Upload", e) from e


@app.get("/imports", response_model=list[ImportJob])
def list_imports():
    """Imports recents (les plus recents d'abord) et leur etat."""
    return import_queue.list_jobs()


@app.post("/clear", response_model=ClearResponse)
def clear_conversation(req: ClearRequest):
    """Efface l'historique d'un seul thread."""
    try:
        clear_memory(req.thread_id)
    except Exception as e:
        raise _http_error("Clearing the conversation", e) from e
    return {"status": "cleared", "thread_id": req.thread_id}


@app.post("/transcribe", response_model=Transcription, responses={413: {"model": ErrorResponse}})
def transcribe(audio: UploadFile = File(...)):
    """
    Transcription avec auto-detection de langue (biais FR/EN en cas
    d'ambiguite, voir whisper_service.py). Le modele Whisper est mis en
    cache : seul le premier appel le charge.
    """
    data = _read_limited(audio, MAX_AUDIO_BYTES)
    try:
        return transcribe_audio(data)
    except Exception as e:
        raise _http_error("Transcription", e) from e


@app.get("/threads", response_model=list[ThreadSummary])
def list_conversation_threads():
    """Conversations passees, les plus recentes d'abord."""
    return list_threads()


@app.get("/history/{thread_id}", response_model=list[HistoryMessage])
def get_thread_history(thread_id: str):
    """
    Tout le fil (pas la limite LLM), les deux modes, avec l'id de chaque
    message (suppression), et pour les reponses leur mode, leurs sources et
    leurs indicateurs : une conversation rouverte s'affiche comme a l'origine.
    """
    return [{**m, "role": "user" if m["role"] == "human" else "assistant"} for m in get_messages(thread_id)]


def _scope_view(items: list) -> dict:
    resolved = resolve_scope(items)
    return {"items": resolved.items, "searched_all": not resolved.active, "notice": resolved.notice,
            "file_count": len(resolved.drive_ids) if resolved.active else file_registry.count_indexed()}


@app.get("/threads/{thread_id}/scope", response_model=ScopeView)
def get_thread_scope(thread_id: str = PathParam(min_length=1, max_length=100)):
    """Documents choisis pour une conversation, et ce qui peut servir maintenant (items vide = tous)."""
    return _scope_view(get_scope(thread_id))


@app.put("/threads/{thread_id}/scope", response_model=ScopeView, responses={422: {"model": ErrorResponse}})
def set_thread_scope(req: ScopeRequest, thread_id: str = PathParam(min_length=1, max_length=100)):
    """
    Limite la recherche de la conversation a ces documents ou dossiers
    (items vide = tous les documents). S'applique a la question suivante.
    """
    try:
        items = validate_scope([item.model_dump() for item in req.items])
    except InvalidScope as e:
        raise HTTPException(422, detail=str(e)) from e
    set_scope(thread_id, items)
    return _scope_view(items)


@app.post("/messages/delete", response_model=DeleteMessagesResponse)
def delete_conversation_messages(req: DeleteMessagesRequest):
    """
    Supprime des messages d'une conversation (l'interface envoie une
    question et sa reponse) : ils ne sont plus renvoyes au LLM comme historique.
    """
    return {"deleted": delete_messages(req.thread_id, req.ids)}


@app.put("/messages/{message_id}/feedback", response_model=Feedback, responses={404: {"model": ErrorResponse}})
def rate_answer(message_id: int, req: FeedbackRequest):
    """
    Avis sur une reponse (up / down, commentaire facultatif ; rating null le
    retire). Les avis negatifs deviennent des questions candidates au jeu de
    test (python -m evaluation.candidates), relues avant d'y entrer.
    """
    saved = set_feedback(req.thread_id, message_id, req.rating, req.comment)
    if saved is None:
        raise HTTPException(404, detail="Unknown answer.")
    return saved


@app.delete("/files/{drive_id}", response_model=FileAction,
            responses={404: {"model": ErrorResponse}, 409: {"model": ErrorResponse}})
def exclude_indexed_file(drive_id: str):
    """
    Retire un fichier de l'index et l'exclut des syncs suivants (il reste
    sur Drive). 409 pendant un sync, 404 si le fichier est inconnu.
    """
    try:
        if not exclude_file(drive_id):
            raise HTTPException(status_code=404, detail="Unknown file")
    except SyncInProgress as e:
        raise HTTPException(status_code=409, detail="A sync is running, try again when it is done") from e
    return {"status": "excluded", "drive_id": drive_id}


# Formats servis en PDF a la visionneuse : les PDF et les documents Google, que
# Drive exporte en PDF (c'est ce PDF qui est indexe et mis en cache). Les autres
# formats passent par /files/{id}/view (src/document_view.py).
VIEWABLE_FORMATS = {"pdf", "gdoc", "gslides"}
_MIME_OF_FORMAT = {fmt: mime for mime, fmt in SUPPORTED_MIME_TYPES.items()}
_VIEW_CACHE: dict = {}          # (drive_id, modified_time) -> vue ; quelques documents recents
_VIEW_CACHE_SIZE = 8


def _registered_file(drive_id: str) -> dict:
    meta = file_registry.get_file(drive_id)
    if meta is None:
        raise HTTPException(404, detail="Unknown file.")
    return meta


def _file_bytes(drive_id: str, meta: dict) -> bytes:
    """From the disk for a folder of this computer, else from Drive through the cache."""
    return sources.read_bytes({"id": drive_id, "name": meta["name"], "path": meta["path"],
                               "mimeType": _MIME_OF_FORMAT[meta["format"]], "modifiedTime": meta["modified_time"],
                               "source_id": meta.get("source_id")})


@app.get("/files/{drive_id}/view", response_model=DocumentView,
         responses={404: {"model": ErrorResponse}, 415: {"model": ErrorResponse}})
def file_view(drive_id: str):
    """
    Contenu d'un fichier pour la visionneuse : HTML filtre (DOCX), diapositives
    (PPTX), texte (TXT, MD) ; pour un PDF, kind "pdf" (le fichier est lu par
    /files/{id}/content).
    """
    meta = _registered_file(drive_id)
    if meta["format"] not in _MIME_OF_FORMAT:
        raise HTTPException(415, detail="This format cannot be shown in the viewer.")
    key = (drive_id, meta["modified_time"])
    view = _VIEW_CACHE.get(key)
    if view is None:
        try:
            data = b"" if meta["format"] in VIEWABLE_FORMATS else _file_bytes(drive_id, meta)
            view = build_view(data, meta["format"])
        except Exception as e:
            raise _http_error("Opening the file", e) from e
        _VIEW_CACHE[key] = view
        while len(_VIEW_CACHE) > _VIEW_CACHE_SIZE:
            _VIEW_CACHE.pop(next(iter(_VIEW_CACHE)))
    return {**view, "name": meta["name"], "format": meta["format"]}


@app.get("/files/{drive_id}/content", response_class=Response,
         responses={200: {"content": {"application/pdf": {}}, "description": "The file as PDF"},
                    404: {"model": ErrorResponse}, 415: {"model": ErrorResponse}})
def file_content(drive_id: str):
    """
    Le fichier, en PDF, pour la visionneuse integree. Seulement un fichier
    connu du registre (jamais un chemin), lu dans le cache local du Drive ;
    telecharge une fois s'il n'y est pas encore.
    """
    meta = _registered_file(drive_id)
    if meta["format"] not in VIEWABLE_FORMATS:
        raise HTTPException(415, detail="Only PDF files and Google documents are served as PDF; "
                                        "use /files/{id}/view for this format.")
    try:
        data = _file_bytes(drive_id, meta)
    except Exception as e:
        raise _http_error("Opening the file", e) from e
    name = meta["name"] if meta["format"] == "pdf" else f"{meta['name']}.pdf"
    return Response(data, media_type="application/pdf", headers={
        "Content-Disposition": f"inline; filename*=UTF-8''{quote(name)}",
        "Cache-Control": "private, max-age=3600",
        "X-Content-Type-Options": "nosniff",
    })


@app.put("/files/{drive_id}/exam", response_model=FileEntry, responses={404: {"model": ErrorResponse}})
def mark_exam(drive_id: str, req: ExamMark):
    """Marque un fichier comme ancien examen (ou non) ; None : d'apres son nom ou son dossier."""
    if file_registry.get_file(drive_id) is None:
        raise HTTPException(status_code=404, detail="Unknown file")
    file_registry.set_exam(drive_id, req.exam)
    return next(f for f in file_registry.list_files() if f["drive_id"] == drive_id)


@app.put("/files/{drive_id}/exam-course", response_model=FileEntry, responses={404: {"model": ErrorResponse}})
def link_exam_course(drive_id: str, req: ExamCourse):
    """Le cours d'un examen : un dossier, un fichier, aucun, ou "auto" (le dossier ou il est range)."""
    files = file_registry.list_files()
    if not any(f["drive_id"] == drive_id for f in files):
        raise HTTPException(status_code=404, detail="Unknown file")
    if req.type == "folder" and req.id not in folders_of(files):
        raise HTTPException(status_code=404, detail="Unknown folder")
    if req.type == "file" and not any(f["drive_id"] == req.id for f in files):
        raise HTTPException(status_code=404, detail="Unknown course file")
    file_registry.set_exam_course(drive_id, None if req.type == "auto" else req.type, req.id)
    return next(f for f in file_registry.list_files() if f["drive_id"] == drive_id)


@app.get("/files/{drive_id}/exam-course/suggestion", response_model=CourseSuggestion,
         responses={404: {"model": ErrorResponse}})
async def suggest_exam_course(drive_id: str):
    """Le dossier dont le vocabulaire est le plus proche de celui de l'examen (une suggestion)."""
    if file_registry.get_file(drive_id) is None:
        raise HTTPException(status_code=404, detail="Unknown file")
    found = await asyncio.to_thread(suggest_course, drive_id)
    return {"suggestion": {k: found[k] for k in ("type", "id", "name")} if found else None}


@app.post("/files/{drive_id}/restore", response_model=FileAction, responses={404: {"model": ErrorResponse}})
def restore_indexed_file(drive_id: str):
    """Leve l'exclusion ; un sync en arriere-plan reindexe le fichier."""
    if not restore_file(drive_id):
        raise HTTPException(status_code=404, detail="File is not excluded")
    return {"status": "restored", "drive_id": drive_id}
