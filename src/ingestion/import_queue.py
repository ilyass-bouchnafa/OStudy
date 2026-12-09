"""
src/ingestion/import_queue.py

Import de fichiers depuis l'interface, plusieurs a la fois :
  1. dans la requete (un fichier par requete, l'interface en envoie deux ou
     trois en parallele) : doublon detecte par l'empreinte SHA-256 du contenu
     (fichiers deja indexes et imports en cours), envoi dans le dossier Drive
     indexe, copie dans le cache local ;
  2. en arriere-plan : indexation, un fichier a la fois, sous le verrou du
     sync (un sync et une indexation d'import ne tournent jamais ensemble ;
     le sync saute les fichiers de la file).

Si le serveur s'arrete avant l'indexation, le fichier est deja sur Drive :
le sync suivant l'indexe. L'etat des imports est garde en memoire (les
derniers), lu par GET /imports et ajoute a GET /files tant qu'il est en cours.
"""

import hashlib
import logging
import queue
import threading
import time
import uuid
from collections import OrderedDict
from typing import Optional

from src import workspace
from src.ingestion import file_registry, ocr, sources, sync_manager

logger = logging.getLogger(__name__)

MAX_PENDING = 50          # fichiers envoyes mais pas encore indexes
KEEP_FINISHED = 100       # imports termines gardes pour l'affichage

UPLOADING, QUEUED, INDEXING = "uploading", "queued", "indexing"
INDEXED, EMPTY, DUPLICATE, ERROR = "indexed", "empty", "duplicate", "error"
_PENDING = (UPLOADING, QUEUED, INDEXING)
_PUBLIC = ("job_id", "file_name", "status", "drive_id", "chunks", "duplicate_of", "error")

INDEXING_FAILED = "Uploaded to Drive, but indexing failed (see the server log). The next sync will retry."

_jobs: "OrderedDict[str, dict]" = OrderedDict()
_lock = threading.Lock()
_queue: "queue.Queue[str]" = queue.Queue()
_worker: Optional[threading.Thread] = None
_hashes_completed: set = set()     # workspaces whose old files got their fingerprint


class QueueFull(RuntimeError):
    """Trop de fichiers attendent leur indexation."""


def _public(job: dict) -> dict:
    return {**{k: job.get(k) for k in _PUBLIC}, "ocr": _ocr(job)}


def _ocr(job: dict):
    """Pages read by OCR so far, while this file is being indexed."""
    return ocr.progress(job["meta"]["name"]) if job["status"] == INDEXING and job.get("meta") else None


def _complete_hashes() -> None:
    """
    Fichiers indexes avant l'empreinte du contenu : empreinte calculee depuis
    le cache local, une fois, pour qu'un doublon de ces fichiers soit reconnu.
    """
    if workspace.current() in _hashes_completed:
        return
    for f in file_registry.missing_hashes():
        path = sync_manager.cache_path(f["drive_id"], f["modified_time"])
        if path is not None and path.exists():
            file_registry.set_hash(f["drive_id"], hashlib.sha256(path.read_bytes()).hexdigest())
    _hashes_completed.add(workspace.current())


def _mine(job: dict) -> bool:
    """An import of the account served now (src/workspace.py)."""
    return job.get("workspace", workspace.LOCAL) == workspace.current()


def _trim() -> None:
    finished = [k for k, j in _jobs.items() if j["status"] not in _PENDING]
    for key in finished[:max(0, len(finished) - KEEP_FINISHED)]:
        del _jobs[key]


def submit(file_bytes: bytes, file_name: str, file_extension: str) -> dict:
    """
    Accepte un fichier : doublon -> statut "duplicate" (rien n'est envoye) ;
    sinon envoi sur Drive puis indexation en file -> statut "queued". Les
    erreurs d'envoi (pas de jeton Drive, refus 403, reseau) remontent telles
    quelles : l'API choisit le code HTTP.
    """
    from src.ingestion.drive_uploader import EXTENSION_TO_MIME, upload_file_to_drive

    content_hash = hashlib.sha256(file_bytes).hexdigest()
    _complete_hashes()
    job = {"job_id": uuid.uuid4().hex, "file_name": file_name, "status": UPLOADING, "drive_id": None,
           "chunks": 0, "duplicate_of": None, "error": None, "hash": content_hash, "created": time.time(),
           "workspace": workspace.current()}

    # Controle et reservation sous verrou : deux envois simultanes du meme
    # contenu ne passent pas tous les deux
    with _lock:
        pending = [j for j in _jobs.values() if j["status"] in _PENDING and _mine(j)]
        same = next((j for j in pending if j["hash"] == content_hash), None)
        existing = None if same else file_registry.find_by_hash(content_hash)
        if same or existing:
            job.update(status=DUPLICATE, duplicate_of=(existing or {}).get("path") or same["file_name"],
                       drive_id=(existing or {}).get("drive_id") or same["drive_id"])
            _jobs[job["job_id"]] = job
            _trim()
            return _public(job)
        if len(pending) >= MAX_PENDING:
            raise QueueFull(f"{MAX_PENDING} files are already waiting to be indexed")
        _jobs[job["job_id"]] = job

    if not workspace.is_local():
        # Another account: kept in its own folder, read from there (no Drive folder of .env)
        try:
            meta = sources.store_import(file_bytes, file_name)
        except Exception:
            with _lock:
                _jobs.pop(job["job_id"], None)
            raise
        return _queue_job(job, meta, None)

    try:
        uploaded = upload_file_to_drive(file_bytes, file_name, file_extension)
    except Exception:
        with _lock:
            _jobs.pop(job["job_id"], None)
        raise

    # Meme chemin qu'un fichier synchronise : le fichier est envoye a la racine
    # du dossier Drive, donc son chemin Drive est son nom
    meta = {"id": uploaded["id"], "name": uploaded["name"], "path": uploaded["name"],
            "format": file_extension.lower().strip("."), "modifiedTime": uploaded.get("modifiedTime", ""),
            "mimeType": EXTENSION_TO_MIME.get(file_extension.lower(), "application/octet-stream"),
            "source_id": file_registry.MAIN_SOURCE}
    # Sans cache local, le contenu reste en memoire jusqu'a l'indexation
    cached = sync_manager.store_in_cache(meta["id"], meta["modifiedTime"], file_bytes)
    return _queue_job(job, meta, None if cached else file_bytes)


def _queue_job(job: dict, meta: dict, data: Optional[bytes]) -> dict:
    with _lock:
        job.update(status=QUEUED, drive_id=meta["id"], meta=meta, data=data)
        reply = _public(job)        # before the worker can take it: the caller is told "queued"
    _queue.put(job["job_id"])
    _ensure_worker()
    logger.info("Import queued: %s (%s)", job["file_name"], meta["id"])
    return reply


def _index(job: dict) -> None:
    meta = job["meta"]
    with sync_manager.lock():           # attend la fin d'un sync en cours (de cet espace)
        with _lock:
            job["status"] = INDEXING
        try:
            data = job.get("data") or sources.read_bytes(meta)   # le disque ou le cache, sinon Drive
            n_chunks = len(sync_manager.ingest_drive_file(meta, data))
            status, error = (INDEXED if n_chunks else EMPTY), None
        except Exception as e:
            logger.exception(f"Import of {meta['name']}: indexing failed")
            file_registry.record_error(meta, str(e))
            n_chunks, status, error = 0, ERROR, INDEXING_FAILED
    with _lock:
        job.update(status=status, chunks=n_chunks, error=error, data=None)
        _trim()


def _run() -> None:
    while True:
        job_id = _queue.get()
        try:
            with _lock:
                job = _jobs.get(job_id)
            if job is not None:
                with workspace.using(job.get("workspace", workspace.LOCAL)):
                    _index(job)
        except Exception:
            logger.exception("Import worker error")
        finally:
            _queue.task_done()


def _ensure_worker() -> None:
    global _worker
    with _lock:
        if _worker is None or not _worker.is_alive():
            _worker = threading.Thread(target=_run, name="import-queue", daemon=True)
            _worker.start()


def list_jobs() -> list[dict]:
    """Imports recents, du plus recent au plus ancien."""
    with _lock:
        return [_public(j) for j in reversed(_jobs.values()) if _mine(j)]


def pending_ids() -> set:
    """Fichiers deja sur Drive mais pas encore indexes par la file : le sync les saute."""
    with _lock:
        return {j["drive_id"] for j in _jobs.values()
                if j["status"] in (QUEUED, INDEXING) and j["drive_id"] and _mine(j)}


def pending_files() -> list[dict]:
    """Imports en cours au format de GET /files, pour qu'ils apparaissent dans DOCUMENTS."""
    with _lock:
        return [{"drive_id": j["drive_id"], "name": j["meta"]["name"], "path": j["meta"]["path"],
                 "format": j["meta"]["format"], "status": j["status"], "n_chunks": 0, "last_error": None,
                 "ocr": _ocr(j)}
                for j in _jobs.values() if j["status"] in (QUEUED, INDEXING) and _mine(j)]


def wait_idle(timeout: float = 10) -> bool:
    """Attend que la file soit vide (tests). False si le delai est depasse."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with _lock:
            if not any(j["status"] in _PENDING for j in _jobs.values()):
                return True
        time.sleep(0.02)
    return False


def reset() -> None:
    """Oublie les imports (tests)."""
    with _lock:
        _jobs.clear()
    _hashes_completed.clear()
