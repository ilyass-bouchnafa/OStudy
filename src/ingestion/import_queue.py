"""
src/ingestion/import_queue.py

Import of files from the interface, several at a time:
  1. in the request (one file per request, the interface sends two or three in
     parallel): duplicate detected by the SHA-256 fingerprint of the content
     (files already indexed and imports in progress), sent to the indexed Drive
     folder, copied to the local cache;
  2. in the background: indexing, one file at a time, under the lock of the
     sync (a sync and the indexing of an import never run together; the sync
     skips the files of the queue).

If the server stops before the indexing, the file is already on Drive: the next
sync indexes it. The state of the imports is kept in memory (the last ones),
read by GET /imports and added to GET /files as long as they are in progress.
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

MAX_PENDING = 50          # files sent but not indexed yet
KEEP_FINISHED = 100       # finished imports kept for the display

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
    """Too many files are waiting to be indexed."""


def _public(job: dict) -> dict:
    return {**{k: job.get(k) for k in _PUBLIC}, "ocr": _ocr(job)}


def _ocr(job: dict):
    """Pages read by OCR so far, while this file is being indexed."""
    return ocr.progress(job["meta"]["name"]) if job["status"] == INDEXING and job.get("meta") else None


def _complete_hashes() -> None:
    """
    Files indexed before the content fingerprint existed: fingerprint computed from
    the local cache, once, so that a duplicate of these files is recognized.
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
    Accepts a file: duplicate -> status "duplicate" (nothing is sent); otherwise
    sent to Drive, then queued for indexing -> status "queued". Sending errors (no
    Drive token, 403, network) go up as they are: the API chooses the HTTP status.
    """
    from src.ingestion.drive_uploader import EXTENSION_TO_MIME, upload_file_to_drive

    content_hash = hashlib.sha256(file_bytes).hexdigest()
    _complete_hashes()
    job = {"job_id": uuid.uuid4().hex, "file_name": file_name, "status": UPLOADING, "drive_id": None,
           "chunks": 0, "duplicate_of": None, "error": None, "hash": content_hash, "created": time.time(),
           "workspace": workspace.current()}

    # Check and reservation under a lock: two simultaneous uploads of the same content
    # do not both pass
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

    # Same path as a synchronized file: the file is sent to the root of the Drive
    # folder, so its Drive path is its name
    meta = {"id": uploaded["id"], "name": uploaded["name"], "path": uploaded["name"],
            "format": file_extension.lower().strip("."), "modifiedTime": uploaded.get("modifiedTime", ""),
            "mimeType": EXTENSION_TO_MIME.get(file_extension.lower(), "application/octet-stream"),
            "source_id": file_registry.MAIN_SOURCE}
    # Without a local cache, the content stays in memory until the indexing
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
    with sync_manager.lock():           # waits for the end of a sync in progress (of this space)
        with _lock:
            job["status"] = INDEXING
        try:
            data = job.get("data") or sources.read_bytes(meta)   # the disk or the cache, else Drive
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
    """Recent imports, from the most recent to the oldest."""
    with _lock:
        return [_public(j) for j in reversed(_jobs.values()) if _mine(j)]


def pending_ids() -> set:
    """Files already on Drive but not indexed yet by the queue: the sync skips them."""
    with _lock:
        return {j["drive_id"] for j in _jobs.values()
                if j["status"] in (QUEUED, INDEXING) and j["drive_id"] and _mine(j)}


def pending_files() -> list[dict]:
    """Imports in progress in the format of GET /files, so that they appear in DOCUMENTS."""
    with _lock:
        return [{"drive_id": j["drive_id"], "name": j["meta"]["name"], "path": j["meta"]["path"],
                 "format": j["meta"]["format"], "status": j["status"], "n_chunks": 0, "last_error": None,
                 "ocr": _ocr(j)}
                for j in _jobs.values() if j["status"] in (QUEUED, INDEXING) and _mine(j)]


def wait_idle(timeout: float = 10) -> bool:
    """Waits until the queue is empty (tests). False if the delay is exceeded."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with _lock:
            if not any(j["status"] in _PENDING for j in _jobs.values()):
                return True
        time.sleep(0.02)
    return False


def reset() -> None:
    """Forgets the imports (tests)."""
    with _lock:
        _jobs.clear()
    _hashes_completed.clear()
