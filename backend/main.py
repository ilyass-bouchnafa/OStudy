"""
backend/main.py

FastAPI API of OStudy. Request and response models: backend/schemas.py.

Concurrency: FastAPI runs `async def` handlers ON the event loop. Any
blocking call (Drive, Whisper, extraction, cross-encoder) freezes ALL the
requests there, /health included. Rule followed here:
  - purely blocking routes -> `def` (FastAPI runs them in a threadpool):
    /upload, /transcribe, /files, /health...
  - /chat stays async; its CPU work goes through asyncio.to_thread and the
    LLM calls are async;
  - /sync starts the sync in a thread and answers 202 right away; the
    progress is read on GET /sync/status.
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
    ExamAnswerRequest,
    ExamCorrection,
    HintRequest,
    HintResponse,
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
from src import logging_setup, observer, student_memory, workspace
from src.config import (FFMPEG_DIR, LOG_FORMAT, LOG_LEVEL, MAX_AUDIO_MB, MAX_UPLOAD_MB, PRELOAD_MODELS,
                        SUPPORTED_MIME_TYPES)

logging_setup.configure(LOG_LEVEL, LOG_FORMAT)
from src.document_view import build_view
from src.generation import practice
from src.generation.conversation_store import (answer_quiz, append_message, delete_messages, get_messages, get_scope, hints_of,
                                               list_threads, mark_flashcard, practice_question, public_study, save_exam_answer,
                                               save_hint, set_feedback, set_scope)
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

# Whisper calls ffmpeg through the PATH
if FFMPEG_DIR and os.path.isdir(FFMPEG_DIR):
    os.environ["PATH"] = FFMPEG_DIR + os.pathsep + os.environ.get("PATH", "")


# ─── Errors ──────────────────────────────────────────────
# The client never receives the text of an exception (paths, internal URLs,
# provider details): a stable message, and for an unknown error an identifier
# to look up in the server's log.

def _http_error(action: str, exc: Exception) -> HTTPException:
    """To be called in an except block. Known errors -> a useful status and message."""
    if isinstance(exc, DriveAuthRequired):
        return HTTPException(503, detail=str(exc))   # our own message: the command to run
    if isinstance(exc, PermissionError):
        return HTTPException(403, detail=str(exc))
    if isinstance(exc, ProviderNotConfigured):
        return HTTPException(503, detail=str(exc))   # our own message: the variable to define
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


# ─── Startup ─────────────────────────────────────────────

def _preload_models() -> None:
    """Embedder and reranker loaded before the first question (a few seconds on CPU)."""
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
        # Thread: the server answers (/health) while they load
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
# Besides the file, the multipart body holds the boundary and the headers
_MULTIPART_OVERHEAD = 64 * 1024


def _body_limit(path: str):
    return {"/upload": MAX_UPLOAD_BYTES, "/transcribe": MAX_AUDIO_BYTES}.get(path)


@app.middleware("http")
async def limit_body_size(request: Request, call_next):
    """
    Refuses a file that is too large BEFORE the server reads the body:
    otherwise Starlette writes the whole file to disk, then the handler reads
    it into memory, whatever its size.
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
    """Reads at most limit + 1 bytes: a larger file is refused without being loaded entirely."""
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


# Added AFTER the others: the last middleware added is the outermost one, and
# a 413 response must carry the CORS headers too.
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
    "Reconnect Google Drive": Google's consent page opens in this computer's
    browser (same authorization as the command `python -m src.ingestion.auth`);
    the state is then read in /health (drive).
    """
    if not os.path.exists(drive_auth.CREDENTIALS_FILE):
        raise HTTPException(503, detail=f"No OAuth client: save it as {drive_auth.CREDENTIALS_FILE} first.")
    return {"started": drive_auth.start_connect()}


@app.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest):
    """
    thread_id: generated by the frontend for each new conversation and kept
    afterwards; the history lives in SQLite, scoped by thread_id, so a
    conversation is found again after a refresh or a restart.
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
    Same answer as /chat, followed while it is being written, one JSON line per
    event: {"type": "stage", "stage": ...} (searching, ranking, second_chance,
    writing), {"type": "text", "text": ...} (the whole answer so far, citations
    already resolved), then {"type": "done", ...} (the fields of /chat) or
    {"type": "error", "status": ..., "message": ...}. A client that disconnects
    stops the answer: nothing is saved.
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


def _remember(record, *args, **kwargs) -> None:
    """The trace of what the student just did, then the observer when it is due: never at the cost of the answer."""
    try:
        record(*args, **kwargs)
        observer.schedule()
    except Exception:
        logger.warning("trace not recorded", exc_info=True)


async def _answer(req: ChatRequest, thread_id: str, on_event=None) -> dict:
    result = await _ask(req, thread_id, on_event)
    _remember(student_memory.record_answer, thread_id, req.mode, result, req.move)
    return result


async def _ask(req: ChatRequest, thread_id: str, on_event=None) -> dict:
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
        "refused": result.get("refused", False),   # refusal gate or NO_ANSWER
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
    if save and study_data.get("kind") == "quiz":
        study_data["graded"] = True             # answered here: each first answer counts in what the student knows
    scope_summary = scope.summary() if not topic or scope.active else None
    message_ids = [append_message(thread_id, "human", result.title, mode="study"),
                   append_message(thread_id, "ai", result.content, mode="study", sources=result.sources,
                                  scope=scope_summary, study=study_data)] if save else []
    if message_ids and not part:
        _remember(student_memory.record_trace, "study", thread_id=thread_id, message_id=message_ids[0],
                  source=(result.sources or [None])[0], detail={"skill": skill.id})
    usage = result.usage or {}
    return {"title": result.title, "answer": result.content, "sources": result.sources, "study": public_study(study_data),
            "message_ids": message_ids, "thread_id": thread_id, "model": usage.get("model"),
            "notice": _fallback_notice(usage), "scope": scope_summary}


DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


@app.post("/export/docx", responses={200: {"content": {DOCX_TYPE: {}}, "description": "The Word document"}})
def export_docx(req: ExportRequest):
    """A result (answer, sheet, table...) as a Word document: headings, lists, tables and cited pages."""
    data = markdown_to_docx(req.title, req.content, [s.model_dump() for s in req.sources])
    name = " ".join("".join(c if c.isalnum() or c in "-_" else " " for c in req.title).split())[:80] or "OStudy"
    return Response(content=data, media_type=DOCX_TYPE,
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}.docx"})


@app.post("/study", response_model=StudyResponse, responses={404: {"model": ErrorResponse}, 422: {"model": ErrorResponse}})
async def study(req: StudyRequest):
    """
    Runs a skill (quiz, sheet, summary, or one of the user's) on what is typed
    after its label or on the conversation's documents; every item cites its
    page. Saved in the conversation (mode "study", never read back as RAG
    history).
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


@app.post("/study/hint", response_model=HintResponse, responses={404: {"model": ErrorResponse}})
async def study_hint(req: HintRequest):
    """A hint on a question of a quiz or of an exam, when the student asks for one; it never gives the answer."""
    found = practice_question(req.thread_id, req.message_id, req.question)
    if found is None:
        raise HTTPException(404, detail="No such question in this conversation.")
    kind, question = found
    hints, most = hints_of(req.thread_id, req.message_id, req.question), practice.HINTS_MAX[kind]
    if len(hints) < most and (hint := await practice.write_hint(kind, question, len(hints), hints)) is None:
        most = len(hints)                       # nothing more to say without giving the answer
    elif len(hints) < most:
        hints = save_hint(req.thread_id, req.message_id, req.question, len(hints), hint)
        _remember(student_memory.record_trace, "hint", thread_id=req.thread_id, message_id=req.message_id,
                  source=question.get("source"), detail={"skill": kind, "rung": len(hints), "button": "hint"})
    return {"question": req.question, "hints": hints, "more": len(hints) < most}


@app.post("/study/exam/answer", response_model=ExamCorrection,
          responses={404: {"model": ErrorResponse}, 422: {"model": ErrorResponse}})
async def study_exam_answer(req: ExamAnswerRequest):
    """The student's own answer to an exam question, corrected point by point (src/generation/practice.py)."""
    found = practice_question(req.thread_id, req.message_id, req.question)
    if found is None or found[0] != "exam":
        raise HTTPException(404, detail="No such question to answer in this conversation.")
    question = found[1]
    if not req.answer.strip():
        raise HTTPException(422, detail="Write your answer first.")
    try:
        correction = await practice.correct(question, req.answer)
    except StudyError as e:
        raise HTTPException(422, detail=str(e)) from e
    except Exception as e:
        raise _http_error("Correcting the answer", e) from e
    saved = save_exam_answer(req.thread_id, req.message_id, req.question, question.get("source"), req.answer, correction,
                             req.answer_seen)
    detail = {"correct": None if saved["verdict"] == "partial" else saved["verdict"] == "correct",
              "marks": f"{saved['score']}/{saved['out_of']}" if saved["out_of"] else None,
              "hints": len(hints_of(req.thread_id, req.message_id, req.question)) or None,
              "missing": "; ".join(p["text"] for p in saved["points"] if not p["got"])[:200] or None}
    _remember(student_memory.record_trace, "exam", thread_id=req.thread_id, message_id=req.message_id,
              source=question.get("source"), detail={k: v for k, v in detail.items() if v is not None})
    return saved


@app.post("/study/flashcard", response_model=FlashcardMarkResponse, responses={404: {"model": ErrorResponse}})
def study_flashcard(req: FlashcardMarkRequest):
    """"I knew it" / "To review" on a card, kept with the conversation (a signal of the student's progress)."""
    if not mark_flashcard(req.thread_id, req.message_id, req.card, req.mark):
        raise HTTPException(404, detail="No such card in this conversation.")
    return {"card": req.card, "mark": req.mark}


@app.post("/study/plan", response_model=ReadingPlan, responses={422: {"model": ErrorResponse}})
async def study_reading_plan(req: ReadingPlanRequest):
    """The pieces a full reading (summary, sheet, map) takes notes on, and the ones already read."""
    scope = resolve_scope(get_scope(req.thread_id))
    try:
        return await full_plan((req.topic or "").strip() or None, scope)
    except StudyError as e:
        raise HTTPException(422, detail=str(e)) from e


@app.post("/study/read", response_model=ReadPiece, responses={422: {"model": ErrorResponse}})
async def study_read_piece(req: ReadPieceRequest):
    """Takes the notes of one piece of the plan (one model call), kept for later readings."""
    scope = resolve_scope(get_scope(req.thread_id))
    try:
        return await read_piece((req.topic or "").strip() or None, scope, req.key)
    except StudyError as e:
        raise HTTPException(422, detail=str(e)) from e
    except Exception as e:
        raise _http_error("Reading the documents", e) from e


@app.post("/skills/try", response_model=StudyResponse, responses={422: {"model": ErrorResponse}})
async def try_skill(req: SkillTry):
    """Tries a skill before saving it, in the open conversation; nothing is saved."""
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
    """Answer served by another provider than the chosen one (quota, limit, outage): said, with the cause."""
    if not usage.get("fallback_from"):
        return None
    used, wanted = parse_model_ref(usage["model"]), parse_model_ref(usage["fallback_from"])
    cause = _FALLBACK_REASONS.get(usage.get("fallback_reason") or "daily", "{wanted} did not answer")
    return (f"{cause.format(wanted=PROVIDERS[wanted.provider].label)}: this answer comes from "
            f"{PROVIDERS[used.provider].label} ({used.model}).")


@app.get("/files", response_model=list[FileEntry])
def get_files():
    """
    Known files: imports in progress (queued / indexing), then the registry: indexed / empty (no text) / error (+
    last_error) / excluded.
    """
    removing = sync_manager.removing_sources()      # removed during a sync, purged when it ends
    return import_queue.pending_files() + [f for f in file_registry.list_files() if f.get("source_id") not in removing]


@app.post("/sync", response_model=SyncStarted, status_code=202)
def sync_drive():
    """
    Starts a manual sync in the background and answers immediately (202).
    Result and progress: GET /sync/status (fields syncing, last_result,
    last_time).
    """
    started = start_background_sync()
    return SyncStarted(started=started, already_running=not started)


# ─── Sources ─────────────────────────────────────────────
# The folders read besides the main Drive folder (src/ingestion/sources.py).
# Adding one starts a sync in the background: the files show up in /files.

def _source_view(source: sources.Source, counts: dict, progress: dict | None = None) -> dict:
    return {**source.to_dict(), "files": counts.get(source.id, 0), "progress": (progress or {}).get(source.id),
            "account_email": google_accounts.email(source.account) if source.kind == sources.DRIVE else None}


@app.get("/sources", response_model=list[SourceInfo])
def list_sources():
    """The sources, and during a sync what it does for each one (current file, waiting, done)."""
    counts, progress = file_registry.source_counts(), sync_manager.progress()
    return [_source_view(s, counts, progress) for s in sources.all_sources()]


@app.post("/sources/drive", response_model=SourceInfo, status_code=201,
          responses={400: {"model": ErrorResponse}, 503: {"model": ErrorResponse}})
def add_drive_source(req: DriveSourceRequest):
    """A Google Drive folder (link or identifier), read with the connected account."""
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
    """A folder of the computer the server runs on, read in place (nothing is copied)."""
    try:
        source = sources.add_local_folder(req.path, req.name)
    except sources.ComputerOwnerOnly as e:
        raise HTTPException(403, detail=str(e)) from e
    except sources.SourceError as e:
        raise HTTPException(400, detail=str(e)) from e
    start_background_sync(source_id=source.id)
    return _source_view(source, {})


# ─── Google accounts ─────────────────────────────────────
# Several Google accounts (school, personal): each Drive folder is read with
# its own. The main account is the one of the .env folder (token.json).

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
    "Connect another Google account": Google's page opens in this computer's
    browser and asks which account; followed through GET /accounts.
    """
    if not os.path.exists(drive_auth.CREDENTIALS_FILE):
        raise HTTPException(503, detail=f"No OAuth client: save it as {drive_auth.CREDENTIALS_FILE} first.")
    return {"started": drive_auth.start_connect(another=True)}


@app.delete("/accounts/{account}", response_model=AccountRemoved,
            responses={400: {"model": ErrorResponse}, 404: {"model": ErrorResponse}, 409: {"model": ErrorResponse}})
def remove_google_account(account: str):
    """Removes an account (its token is deleted); refused while Drive folders are read with it."""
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
    """The folders of an account, to choose one: root (My Drive), shared (shared with me) or an id."""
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
    """The subfolders of a folder on the server's computer (the home folder by default)."""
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
    Removes an added source and its passages from the index (the folder itself
    is not touched). During a sync: removed from the list right away, its
    passages at the end of the sync (later).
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
    Opens the system's "Choose a folder" window on the server's computer and
    waits for the choice. available False: no window possible (Docker, remote
    server), the interface offers its own folder browser.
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
    Imports ONE file (the interface sends several in parallel): same content
    already there -> "duplicate", nothing is sent; otherwise sent to the
    indexed Drive folder and indexed in the background ("queued", follow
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
    """Recent imports (most recent first) and their state."""
    return import_queue.list_jobs()


@app.post("/clear", response_model=ClearResponse)
def clear_conversation(req: ClearRequest):
    """Deletes the history of a single thread."""
    try:
        clear_memory(req.thread_id)
    except Exception as e:
        raise _http_error("Clearing the conversation", e) from e
    return {"status": "cleared", "thread_id": req.thread_id}


@app.post("/transcribe", response_model=Transcription, responses={413: {"model": ErrorResponse}})
def transcribe(audio: UploadFile = File(...)):
    """
    Transcription with language auto-detection (FR/EN bias when ambiguous, see
    whisper_service.py). The Whisper model is cached: only the first call
    loads it.
    """
    data = _read_limited(audio, MAX_AUDIO_BYTES)
    try:
        return transcribe_audio(data)
    except Exception as e:
        raise _http_error("Transcription", e) from e


@app.get("/threads", response_model=list[ThreadSummary])
def list_conversation_threads():
    """Past conversations, most recent first."""
    return list_threads()


@app.get("/history/{thread_id}", response_model=list[HistoryMessage])
def get_thread_history(thread_id: str):
    """
    The whole thread (not the LLM's limit), every mode, with the id of each
    message (deletion), and for the answers their mode, their sources and their
    indicators: a reopened conversation looks as it did originally.
    """
    return [{**m, "role": "user" if m["role"] == "human" else "assistant"} for m in get_messages(thread_id)]


def _scope_view(items: list) -> dict:
    resolved = resolve_scope(items)
    return {"items": resolved.items, "searched_all": not resolved.active, "notice": resolved.notice,
            "file_count": len(resolved.drive_ids) if resolved.active else file_registry.count_indexed()}


@app.get("/threads/{thread_id}/scope", response_model=ScopeView)
def get_thread_scope(thread_id: str = PathParam(min_length=1, max_length=100)):
    """Documents chosen for a conversation, and what can be used now (items empty = all)."""
    return _scope_view(get_scope(thread_id))


@app.put("/threads/{thread_id}/scope", response_model=ScopeView, responses={422: {"model": ErrorResponse}})
def set_thread_scope(req: ScopeRequest, thread_id: str = PathParam(min_length=1, max_length=100)):
    """
    Limits the conversation's search to these documents or folders (items
    empty = all the documents). Applies from the next question.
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
    Deletes messages of a conversation (the interface sends a question and its
    answer): they are no longer sent to the LLM as history.
    """
    return {"deleted": delete_messages(req.thread_id, req.ids)}


@app.put("/messages/{message_id}/feedback", response_model=Feedback, responses={404: {"model": ErrorResponse}})
def rate_answer(message_id: int, req: FeedbackRequest):
    """
    Feedback on an answer (up / down, optional comment; rating null removes
    it). Negative feedback becomes candidate questions for the test set
    (python -m evaluation.candidates), reviewed before joining it.
    """
    saved = set_feedback(req.thread_id, message_id, req.rating, req.comment)
    if saved is None:
        raise HTTPException(404, detail="Unknown answer.")
    return saved


@app.delete("/files/{drive_id}", response_model=FileAction,
            responses={404: {"model": ErrorResponse}, 409: {"model": ErrorResponse}})
def exclude_indexed_file(drive_id: str):
    """
    Removes a file from the index and excludes it from the next syncs (it stays
    on Drive). 409 during a sync, 404 if the file is unknown.
    """
    try:
        if not exclude_file(drive_id):
            raise HTTPException(status_code=404, detail="Unknown file")
    except SyncInProgress as e:
        raise HTTPException(status_code=409, detail="A sync is running, try again when it is done") from e
    return {"status": "excluded", "drive_id": drive_id}


# Formats served as PDF to the viewer: the PDFs and the Google documents, which
# Drive exports to PDF (that PDF is what is indexed and cached). The other
# formats go through /files/{id}/view (src/document_view.py).
VIEWABLE_FORMATS = {"pdf", "gdoc", "gslides"}
_MIME_OF_FORMAT = {fmt: mime for mime, fmt in SUPPORTED_MIME_TYPES.items()}
_VIEW_CACHE: dict = {}          # (drive_id, modified_time) -> view; a few recent documents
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
    Content of a file for the viewer: filtered HTML (DOCX), slides (PPTX), text
    (TXT, MD); for a PDF, kind "pdf" (the file is read through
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
    The file, as PDF, for the built-in viewer. Only a file known to the registry
    (never a path), read in the local Drive cache; downloaded once if it is not
    there yet.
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
    """Marks a file as a past exam (or not); None: from its name or its folder."""
    if file_registry.get_file(drive_id) is None:
        raise HTTPException(status_code=404, detail="Unknown file")
    file_registry.set_exam(drive_id, req.exam)
    return next(f for f in file_registry.list_files() if f["drive_id"] == drive_id)


@app.put("/files/{drive_id}/exam-course", response_model=FileEntry, responses={404: {"model": ErrorResponse}})
def link_exam_course(drive_id: str, req: ExamCourse):
    """The course of an exam: a folder, a file, none, or "auto" (the folder it is in)."""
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
    """The folder whose vocabulary is the closest to the exam's (a suggestion)."""
    if file_registry.get_file(drive_id) is None:
        raise HTTPException(status_code=404, detail="Unknown file")
    found = await asyncio.to_thread(suggest_course, drive_id)
    return {"suggestion": {k: found[k] for k in ("type", "id", "name")} if found else None}


@app.post("/files/{drive_id}/restore", response_model=FileAction, responses={404: {"model": ErrorResponse}})
def restore_indexed_file(drive_id: str):
    """Lifts the exclusion; a sync in the background reindexes the file."""
    if not restore_file(drive_id):
        raise HTTPException(status_code=404, detail="File is not excluded")
    return {"status": "restored", "drive_id": drive_id}
