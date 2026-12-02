"""
backend/main.py

Corrections appliquees par rapport a l'original :
  - /chat utilise desormais reellement thread_id pour scoper l'historique
    (avant: thread_id etait genere/recu mais jamais utilise pour le
    stockage, qui passait par une liste globale unique).
  - /transcribe utilise le service Whisper corrige (modele en cache,
    langue auto-detectee avec biais FR/EN en cas d'ambiguite -- voir
    src/transcription/whisper_service.py).
  - /clear prend desormais un thread_id et n'efface QUE ce thread.

Concurrence : FastAPI execute les `async def` SUR la boucle d'evenements.
Tout appel bloquant (Drive, Whisper, extraction, cross-encoder, LLM
synchrone) y gele TOUTES les requetes, /health compris. Regle suivie ici :
  - endpoints purement bloquants -> `def` (FastAPI les execute dans un
    threadpool) : /upload, /transcribe, /files, /health...
  - /chat reste async ; le travail CPU y passe par asyncio.to_thread et
    les appels LLM par ainvoke ;
  - /sync lance le sync dans un thread et repond 202 tout de suite ; la
    progression se lit sur GET /sync/status.
"""

from fastapi import FastAPI, HTTPException, Request, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from typing import Optional
import os
import sys
import uuid
from pathlib import Path

ffmpeg_path = r"C:\ffmpeg-8.1\bin"
if os.path.exists(ffmpeg_path):
    os.environ["PATH"] = ffmpeg_path + os.pathsep + os.environ.get("PATH", "")

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))

from src.config import MAX_AUDIO_MB, MAX_UPLOAD_MB
from src.generation.llm_chain import ask_async, clear_memory
from src.generation.llm_direct import ask_direct
from src.ingestion import file_registry
from src.ingestion.sync_manager import (
    SyncInProgress,
    exclude_file,
    restore_file,
    start_auto_sync,
    get_auto_sync_status,
    start_background_sync,
)
from src.transcription.whisper_service import transcribe_audio

app = FastAPI(title="DriveRAG API", version="2.0.0")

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


# Ajoute APRES le limiteur de taille : le dernier middleware ajoute est le plus
# externe, et une reponse 413 doit elle aussi porter les en-tetes CORS.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class ChatRequest(BaseModel):
    message: str
    mode: str = "rag"
    thread_id: Optional[str] = None


class ClearRequest(BaseModel):
    thread_id: str


class SyncStarted(BaseModel):
    started: bool
    already_running: bool


@app.on_event("startup")
def startup_event():
    """
    Au demarrage : lance l'auto-sync en arriere-plan.
    """
    start_auto_sync(interval_seconds=1800)


@app.get("/health")
def health():
    return {
        "status": "ok",
        "sync": get_auto_sync_status(),
        "indexed_files": file_registry.count_indexed(),
    }


@app.post("/chat")
async def chat(req: ChatRequest):
    """
    NOTE IMPORTANTE sur thread_id :
    ---------------------------------
    En mono-utilisateur local, un thread_id stable et persistant cote
    FRONTEND (genere une fois au lancement d'une nouvelle conversation,
    stocke par le frontend, PAS regenere a chaque message) est suffisant
    et necessaire : c'est lui qui permet de retrouver l'historique de
    CETTE conversation specifique apres un refresh de page ou un
    redemarrage du serveur (l'historique vit dans SQLite, scope par
    thread_id -- voir conversation_store.py).

    Si ce projet passait un jour en multi-utilisateur (plusieurs
    etudiants, plusieurs Drive), thread_id devrait alors etre couple a
    un user_id (ex: thread_id = f"{user_id}:{conversation_uuid}") pour
    eviter qu'un utilisateur puisse, via un thread_id devine ou reutilise,
    lire l'historique de conversation d'un autre utilisateur. Ce n'est
    pas le cas ici (mono-utilisateur, un Drive par instance), donc le
    thread_id seul suffit comme cle d'isolation.
    """
    thread_id = req.thread_id or str(uuid.uuid4())

    try:
        if req.mode == "rag":
            result = await ask_async(question=req.message, thread_id=thread_id)
        else:
            result = await ask_direct(req.message, thread_id=thread_id)
            # plus besoin de calculer has_rag_history ici, ask_direct() s'en occupe

        return {
            "answer": result.get("answer", ""),
            "sources": result.get("sources", []),
            "refused": result.get("refused", False),   # porte de refus ou NO_ANSWER
            "unsourced": result.get("unsourced", False),
            "message_ids": result.get("message_ids", []),
            "mode": req.mode,
            "thread_id": thread_id,
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)) from e


@app.get("/files")
def get_files():
    """Fichiers connus (registre) : status indexed / empty (aucun texte) / error (+ last_error)."""
    return file_registry.list_files()


@app.post("/sync", response_model=SyncStarted, status_code=202)
def sync_drive():
    """
    Lance un sync manuel en arriere-plan et repond immediatement (202).
    Resultat et progression : GET /sync/status (champs syncing,
    last_result, last_time).
    """
    started = start_background_sync()
    return SyncStarted(started=started, already_running=not started)


@app.get("/sync/status")
def sync_status():
    return get_auto_sync_status()


@app.post("/upload")
def upload_file(file: UploadFile = File(...)):
    try:
        from src.ingestion.drive_uploader import upload_and_ingest
        file_bytes = _read_limited(file, MAX_UPLOAD_BYTES)
        file_name = file.filename
        file_extension = Path(file_name).suffix.lower()
        ALLOWED = {".pdf", ".docx", ".txt", ".md", ".pptx"}
        if file_extension not in ALLOWED:
            raise HTTPException(
                status_code=400,
                detail=f"Format non supporte: {file_extension}. Accepte: {', '.join(ALLOWED)}",
            )
        result = upload_and_ingest(file_bytes, file_name, file_extension)
        if result.get("error") and not result.get("upload"):
            raise HTTPException(status_code=500, detail=result["error"])
        return {
            "success": True,
            "file_name": file_name,
            "drive_id": result.get("upload", {}).get("id"),
            "drive_link": result.get("upload", {}).get("webViewLink"),
            "chunks": result.get("chunks", 0),
            "warning": result.get("error"),
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)) from e


@app.post("/clear")
def clear_conversation(req: ClearRequest):
    """
    Efface l'historique d'UN SEUL thread (avant : effacait TOUTE la
    memoire globale partagee entre toutes les conversations).
    """
    try:
        clear_memory(req.thread_id)
        return {"status": "cleared", "thread_id": req.thread_id}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)) from e


@app.post("/transcribe")
def transcribe(audio: UploadFile = File(...)):
    """
    Transcription avec auto-detection de langue (biais FR/EN en cas
    d'ambiguite, voir whisper_service.py). Le modele Whisper est mis en
    cache (singleton), donc seul le PREMIER appel le charge depuis le
    disque -- avant, il etait recharge a chaque requete.
    """
    data = _read_limited(audio, MAX_AUDIO_BYTES)
    try:
        result = transcribe_audio(data)
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e)) from e


@app.get("/threads")
def list_conversation_threads():
    """Liste les conversations RAG passées (mode direct exclu : préfixe 'direct:')."""
    from src.generation.conversation_store import list_threads
    threads = list_threads()
    # On exclut les threads du mode direct de la liste affichée (pas pertinent
    # pour une sidebar "historique de conversation RAG")
    return [t for t in threads if not t["thread_id"].startswith("direct:")]


@app.get("/history/{thread_id}")
def get_thread_history(thread_id: str):
    """Tout l'historique (pas la limite LLM), avec l'id de chaque message pour la suppression."""
    from src.generation.conversation_store import get_messages
    return [
        {"id": m["id"], "role": "user" if m["role"] == "human" else "assistant", "content": m["content"]}
        for m in get_messages(thread_id)
    ]


class DeleteMessagesRequest(BaseModel):
    thread_id: str
    ids: list[int]


@app.post("/messages/delete")
def delete_conversation_messages(req: DeleteMessagesRequest):
    """
    Supprime des messages d'une conversation (l'interface envoie une
    question et sa reponse) : ils ne sont plus renvoyes au LLM comme historique.
    """
    from src.generation.conversation_store import delete_messages
    return {"deleted": delete_messages(req.thread_id, req.ids)}


@app.delete("/files/{drive_id}")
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


@app.post("/files/{drive_id}/restore")
def restore_indexed_file(drive_id: str):
    """Leve l'exclusion ; un sync en arriere-plan reindexe le fichier."""
    if not restore_file(drive_id):
        raise HTTPException(status_code=404, detail="File is not excluded")
    return {"status": "restored", "drive_id": drive_id}