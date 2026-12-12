"""
src/ingestion/sync_manager.py

Keeps the index aligned with the sources of the user (Google Drive folders and
folders of the computer).

1. Files are indexed by `drive_id` (stable Drive identifier, never reused, see
   src/ingestion/chunk_identity.py), not by name: two files with the same name in
   different folders are never mixed up.

2. No BM25 statistics to maintain: the sparse indices are stable hashes and
   Qdrant applies the IDF on the server side (see
   src/retrieval/sparse_encoder.py). A sync only has to index.
"""

import hashlib
import itertools
import logging
import re
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

from src.ingestion import file_registry, ocr, sources
from src.ingestion.gdrive_loader import account_kwargs, download_file
from src.ingestion.file_router import EXTRACTION_VERSION, PDF_FORMATS, extract_text_from_bytes
from src.ingestion.chunker import chunk_pages
from src.generation.injection_guard import score_chunks

from src.retrieval.qdrant_store import (
    index_chunks,
    count_points,
    scan_file_states,
    delete_chunks_by_drive_id,
    delete_stale_chunks,
)

from src import learner_store, workspace
from src.config import DRIVE_CACHE_DIR

logger = logging.getLogger(__name__)


def download_cached(file: dict) -> bytes:
    """
    Drive download with a local cache (DRIVE_CACHE_DIR), key = drive_id +
    modifiedTime: an unchanged file is never downloaded again, even when
    everything is reindexed (chunking or embedder experiments). The old versions
    of a file are deleted from the cache.
    """
    path = cache_path(file["id"], file.get("modifiedTime", ""))
    if path is not None and path.exists():
        return path.read_bytes()
    data = download_file(file["id"], file["name"], file["mimeType"], **account_kwargs(file.get("account")))
    store_in_cache(file["id"], file.get("modifiedTime", ""), data)
    return data


def cache_path(drive_id: str, modified_time: str) -> Optional[Path]:
    """File of the local cache for this version (None if the cache is disabled)."""
    if not DRIVE_CACHE_DIR:
        return None
    version = re.sub(r"[^0-9A-Za-z]", "", modified_time or "")
    return Path(workspace.place(DRIVE_CACHE_DIR)) / f"{drive_id}_{version}.bin"


def store_in_cache(drive_id: str, modified_time: str, data: bytes) -> bool:
    """Caches a version (the old versions of the file are deleted). False without a cache."""
    path = cache_path(drive_id, modified_time)
    if path is None:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    for old in path.parent.glob(f"{drive_id}_*.bin"):
        if old != path:
            old.unlink()
    path.write_bytes(data)
    return True


def _reconcile_registry() -> None:
    """
    Keeps the file registry aligned with Qdrant (the source of truth of the
    chunks) in the two cases where they diverge:
      - empty registry but filled Qdrant (first start after the registry was
        introduced) -> rebuilt from the payloads, once;
      - registry announcing indexed files but empty Qdrant (collection deleted or
        volume lost) -> registry emptied, everything will be indexed again.
    """
    n_points = count_points()
    if n_points and file_registry.is_empty():
        files = scan_file_states()
        for meta in files.values():
            file_registry.record(meta, n_chunks=meta["n_chunks"])
        logger.info(f"Registry rebuilt from Qdrant: {len(files)} files")
    elif not n_points and file_registry.count_indexed():
        file_registry.clear()
        logger.warning("Qdrant vide mais registre non vide : registre reinitialise")


def ingest_drive_file(file_meta: dict, file_bytes: bytes, pages: Optional[list] = None) -> list:
    """
    Extraction -> chunking -> Qdrant indexing of ONE Drive file.

    Single entry point of the ingestion, shared by smart_sync() and by the
    imports from the interface (import_queue.py): an uploaded file follows
    exactly the same path as a synchronized one (same drive_id, same chunk_uid,
    same store), so the next sync recognizes it and skips it instead of indexing
    it again.

    file_meta must contain: id, name, path, format, modifiedTime.
    The result (number of chunks, or empty file) is saved in the file registry.
    Returns the indexed chunk_uid.
    pages: pages already extracted (read again by the sync), else extracted here.
    """
    if pages is None:
        pages = extract_text_from_bytes(file_bytes, file_meta["name"], file_meta["format"])

    for page in pages:
        page["drive_id"] = file_meta["id"]
        page["drive_path"] = file_meta["path"]
        page["file_format"] = file_meta["format"]
        page["drive_modified_time"] = file_meta.get("modifiedTime", "")
        if file_meta.get("source_id") not in (None, file_registry.MAIN_SOURCE):
            page["source_id"] = file_meta["source_id"]

    chunks = chunk_pages(pages)
    score_chunks(chunks)  # anti-injection score, stored with the chunk
    index_chunks(chunks)
    learner_store.record_notions(chunks)    # the notion of each passage, for the student's progress
    file_registry.record(file_meta, n_chunks=len(chunks), content_hash=hashlib.sha256(file_bytes).hexdigest(),
                         extraction_version=EXTRACTION_VERSION)
    return [c["metadata"]["chunk_uid"] for c in chunks]


# One sync at a time: the auto-sync, /sync and /upload share the index. Two
# concurrent syncs reindexed and deleted the same files in parallel.
# Each account (src/workspace.py) has its own: two accounts sync at the same time,
# each in its own collection. _sync_lock is the local workspace's.
_sync_lock = threading.Lock()


class _SyncState:
    """What a workspace's syncs share: the lock, the last result, the progress, the sources being removed."""

    def __init__(self, lock: threading.Lock):
        self.lock = lock
        self.last_result = None
        self.last_time = None
        self.progress: dict = {}       # source_id -> {state, total, done, errors, up_to_date, error, files}
        self.running = False
        self.finished_at: Optional[float] = None
        self.removing: set = set()
        self.again = False             # a sync was asked while one ran: run again when it ends


_states: dict = {}
# Taking or giving back a workspace's sync lock and reading its "again" flag happen together:
# a sync asked just as the running one ends is never lost.
_again_lock = threading.Lock()
_states_lock = threading.Lock()


def lock() -> threading.Lock:
    """The sync lock of the current workspace (an import waits for its sync)."""
    return _state().lock


def _state() -> _SyncState:
    ws = workspace.current()
    with _states_lock:
        state = _states.get(ws)
        if state is None or (ws == workspace.LOCAL and state.lock is not _sync_lock):
            state = _states[ws] = _SyncState(_sync_lock if ws == workspace.LOCAL else threading.Lock())
        return state


def smart_sync(force_all: bool = False) -> dict:
    """
    Smart synchronization with Google Drive, scoped by drive_id: indexes the new
    files, reindexes the modified ones (or all of them with force_all), skips the
    others, and removes from the index the files that are no longer in the Drive
    folder.

    Non-blocking: if a sync is already running, returns immediately with
    already_running=True.
    """
    state = _state()
    with _again_lock:
        if not state.lock.acquire(blocking=False):
            logger.info("Sync already running, request ignored")
            return {"new": 0, "updated": 0, "skipped": 0, "deleted": 0, "errors": [], "already_running": True}
    return _sync_until_done(state, force_all)


def _sync_until_done(state: _SyncState, force_all: bool) -> dict:
    """With the lock held: sync, then again as long as a sync was asked meanwhile (a source
    added during the sync is read right after it, not at the next automatic sync)."""
    released = False
    try:
        while True:
            stats = _run_sync(force_all)
            _record_result(stats)
            with _again_lock:
                if not state.again:
                    state.lock.release()
                    released = True
                    return stats
                state.again = False
    finally:
        if not released:
            state.lock.release()


def start_background_sync(force_all: bool = False, source_id: Optional[str] = None) -> bool:
    """
    Starts a sync in a thread and returns right away (used by POST /sync: a sync
    takes minutes, an HTTP request must not wait for it). Returns False if a sync
    is already running.

    The lock is taken HERE, before creating the thread: two simultaneous calls
    cannot start two syncs. If a sync is running, it is started again when it
    ends; source_id (a source just added) is then shown as "waiting" until then.
    """
    state = _state()
    with _again_lock:
        if not state.lock.acquire(blocking=False):
            state.again = True
            if source_id:
                _source_progress(source_id, state="queued")
            return False

    def _target():
        try:
            _sync_until_done(state, force_all)
        except Exception as e:
            logger.error(f"Erreur sync en arriere-plan: {e}")
            _record_result({"new": 0, "updated": 0, "skipped": 0, "deleted": 0,
                            "errors": [str(e)], "already_running": False})

    # The thread works in the workspace of the account that asked
    threading.Thread(target=workspace.bound(_target), daemon=True, name="drive-sync").start()
    return True


def _record_result(stats: dict) -> None:
    state = _state()
    state.last_result = stats
    state.last_time = datetime.now().strftime("%H:%M:%S")


def _run_sync(force_all: bool) -> dict:
    """
    Every source (src/ingestion/sources.py): all are listed first, so the
    work of the whole sync is known (and shown) before the first file is
    read; then each source is read in turn. A source that cannot be read
    does not stop the others.
    """
    logger.info("Smart sync starting...")
    stats = {"new": 0, "updated": 0, "skipped": 0, "deleted": 0, "errors": [], "already_running": False}
    _progress_start()
    try:
        try:
            _reconcile_registry()
        except Exception as e:
            logger.error(f"Failure before the sync (Qdrant): {e}")
            stats["errors"].append(str(e))
            return stats

        all_sources = [s for s in sources.all_sources() if s.id not in removing_sources()]
        for source in all_sources:
            _source_progress(source.id, state="listing")
        planned = []
        claimed: set = set()     # a file in two sources (a Drive folder inside another) is read once
        for source in all_sources:
            try:
                listed = [f for f in sources.list_files(source) if f["id"] not in claimed]
                logger.info(f"{source.name}: {len(listed)} files found")
            except Exception as e:
                logger.error(f"Listing of {source.name} failed: {e}")
                message = str(e) if source.main else f"{source.name}: {e}"
                stats["errors"].append(message)
                _source_progress(source.id, state="error", error=str(e))
                continue
            claimed |= {f["id"] for f in listed}
            work, skipped = _plan(listed, force_all)
            stats["skipped"] += skipped
            _source_progress(source.id, state="waiting", total=len(work), up_to_date=skipped,
                             files=[(f, "waiting") for f, _ in work])
            planned.append((source, listed, work))

        for source, listed, work in planned:
            _sync_source(source, listed, work, stats)

        _purge_removed()
        logger.info(f"Sync done: {stats}")
        return stats
    finally:
        _progress_end()


def _plan(listed: list, force_all: bool) -> tuple:
    """([(file, unchanged)] to read, number of files left as they are)."""
    # Files not to process again if they have not changed (indexed or empty); the
    # files in error are not among them, and are therefore tried again.
    up_to_date = file_registry.sync_state()
    excluded = file_registry.excluded_ids()
    from src.ingestion import import_queue
    importing = import_queue.pending_ids()   # sent from the interface, indexed by the import queue
    # PDFs read before the current reading rules (OCR of the pages without text)
    older_rules = file_registry.read_with_older_rules(EXTRACTION_VERSION, PDF_FORMATS)
    work, skipped = [], 0
    for file in listed:
        drive_id = file["id"]
        if drive_id in excluded or drive_id in importing:   # removed by the user, or being imported
            skipped += 1
            continue
        stored_timestamp = up_to_date.get(drive_id)
        unchanged = bool(stored_timestamp) and stored_timestamp == file.get("modifiedTime", "") and not force_all
        if unchanged and drive_id not in older_rules:
            skipped += 1
            continue
        work.append((file, unchanged))
    return work, skipped


def _sync_source(source, listed: list, work: list, stats: dict) -> None:
    known = file_registry.known_ids(source.id)
    if work:
        _source_progress(source.id, state="reading")
    for file, unchanged in work:
        if source.id in removing_sources():          # removed by the user during this sync
            logger.info(f"{source.name} removed during the sync: no longer read")
            return
        drive_id = file["id"]
        action = "updated" if drive_id in file_registry.known_ids() else "new"
        _file_progress(source.id, drive_id, "reading")

        try:
            file_bytes = sources.read_bytes(file)
            pages = None
            if unchanged:
                # Same file, read again with the current rules: re-indexed only
                # if a page is now read by OCR (no needless re-embedding)
                pages = extract_text_from_bytes(file_bytes, file["name"], file["format"])
                if not any(page.get("ocr") for page in pages):
                    file_registry.set_extraction_version(drive_id, EXTRACTION_VERSION)
                    stats["skipped"] += 1
                    _file_progress(source.id, drive_id, "unchanged")
                    continue
            chunk_uids = ingest_drive_file(file, file_bytes, pages=pages)

            # Index first, delete afterwards: if the download or the extraction fails, the
            # previous version can still be searched.
            if action == "updated":
                delete_stale_chunks(drive_id, keep_uids=chunk_uids)

            stats[action] += 1
            _file_progress(source.id, drive_id, "indexed" if chunk_uids else "empty")
            logger.info(f"{file['name']} indexed ({len(chunk_uids)} chunks)")

        except Exception as e:
            error_msg = f"Erreur sur {file['name']}: {str(e)}"
            logger.error(error_msg)
            stats["errors"].append(error_msg)
            file_registry.record_error(file, str(e))
            _file_progress(source.id, drive_id, "error", error=str(e))

    if source.id in removing_sources():
        return
    # Files deleted (or moved out of the folder): removed from the index, otherwise
    # they would be cited forever. Safeguard: an empty listing while the source had
    # files looks more like an error (wrong folder, permissions, disk unplugged) than
    # like an empty folder.
    removed = known - {f["id"] for f in listed}
    if removed and not listed:
        msg = (f"{source.name}: listing vide, suppression de {len(removed)} fichiers indexes annulee par securite"
               if not source.main else
               f"Listing Drive vide : suppression de {len(removed)} fichiers indexes annulee par securite")
        logger.error(msg)
        stats["errors"].append(msg)
        _source_progress(source.id, state="error", error=msg)
        return
    for drive_id in removed:
        delete_chunks_by_drive_id(drive_id)
        file_registry.remove(drive_id)
        stats["deleted"] += 1
    _source_progress(source.id, state="done")


# ─── Progress of the running sync, per source and per file ──
# Read by GET /sources every second while a sync runs: the files waiting, the
# one being read (with its OCR page), the ones done. Kept a few seconds after
# the end, so the bar is seen full before it goes.

SHOW_FINISHED_S = 8
MAX_WAITING_SHOWN = 50       # a first sync of a big folder: the next ones only
MAX_FINISHED_SHOWN = 100     # the last ones done
_progress_lock = threading.Lock()   # the progress of every workspace (_SyncState.progress)
_FINISHED = {"indexed", "empty", "unchanged", "error"}
_order = itertools.count(1)  # order in which the files were done (the clock can give two the same time)


def _progress_start() -> None:
    state = _state()
    with _progress_lock:
        state.progress.clear()
        state.running = True


def _progress_end() -> None:
    state = _state()
    with _progress_lock:
        state.running = False
        state.finished_at = time.time()


def _source_progress(source_id: str, files: Optional[list] = None, **fields) -> None:
    sync = _state()
    with _progress_lock:
        entry = sync.progress.setdefault(source_id, {"state": "listing", "total": 0, "done": 0, "errors": 0,
                                                "up_to_date": 0, "error": None, "files": {}})
        entry.update(fields)
        for f, state in files or []:
            entry["files"][f["id"]] = {"id": f["id"], "name": f["name"], "path": f["path"], "state": state,
                                       "error": None, "at": 0}


def _file_progress(source_id: str, file_id: str, state: str, error: Optional[str] = None) -> None:
    sync = _state()
    with _progress_lock:
        entry = sync.progress.get(source_id)
        if entry is None or file_id not in entry["files"]:
            return
        f = entry["files"][file_id]
        f.update(state=state, error=error, at=next(_order))
        if state in _FINISHED:
            entry["done"] += 1
            entry["errors"] += state == "error"


def progress() -> dict:
    """
    {source_id: {state, total, done, errors, up_to_date, error, files, more_waiting}} while a sync runs
    (and a few seconds after); files: the one being read (with its OCR page), the next ones waiting,
    then the last ones done, most recent first. {} otherwise.
    """
    state = _state()
    with _progress_lock:
        if not state.running and (state.finished_at is None
                                  or time.time() - state.finished_at >= SHOW_FINISHED_S):
            return {}
        result = {}
        for source_id, entry in state.progress.items():
            files = list(entry["files"].values())
            reading = [f for f in files if f["state"] == "reading"]
            waiting = [f for f in files if f["state"] == "waiting"]
            finished = sorted((f for f in files if f["state"] in _FINISHED), key=lambda f: f["at"], reverse=True)
            shown = reading + waiting[:MAX_WAITING_SHOWN] + finished[:MAX_FINISHED_SHOWN]
            result[source_id] = {**{k: v for k, v in entry.items() if k != "files"},
                                 "files": [{k: v for k, v in f.items() if k != "at"} for f in shown],
                                 "more_waiting": max(0, len(waiting) - MAX_WAITING_SHOWN)}
    for entry in result.values():
        for f in entry["files"]:
            if f["state"] == "reading":
                f["ocr"] = ocr.progress(f["name"])
    return result


# Sources removed while a sync runs: the sync stops reading them, and their
# files leave the index when it ends (it holds the lock)
_removing_lock = threading.Lock()   # _SyncState.removing of every workspace


def removing_sources() -> set:
    state = _state()
    with _removing_lock:
        return set(state.removing)


def _purge_removed() -> None:
    """With the sync lock held: the files of the sources removed meanwhile leave the index."""
    state = _state()
    with _removing_lock:
        pending = list(state.removing)
    for source_id in pending:
        try:
            sources.purge(source_id)
        except Exception as e:
            logger.error(f"Removal of the source {source_id}: {e}")
            continue
        with _removing_lock:
            state.removing.discard(source_id)


def remove_source(source_id: str) -> dict:
    """
    Removes an added source. Without a sync, its files leave the index at
    once; during a sync, the source leaves the list at once, the sync stops
    reading it before its next file and removes its files when it ends.
    {"files": removed now, "later": True if removed at the end of the sync}
    """
    sources.detach(source_id)
    state = _state()
    with _removing_lock:
        state.removing.add(source_id)
    if not state.lock.acquire(blocking=False):
        return {"files": 0, "later": True}
    try:
        n = sources.purge(source_id)
        with _removing_lock:
            state.removing.discard(source_id)
        return {"files": n, "later": False}
    finally:
        state.lock.release()


class SyncInProgress(RuntimeError):
    """A sync is running: it could index the file again while it is being removed."""


def exclude_file(drive_id: str) -> bool:
    """
    Removes a file from the index (Qdrant chunks) and excludes it from the next
    syncs. The file stays on Drive. Refused during a sync. False if the file is
    unknown to the registry.
    """
    lock = _state().lock
    if not lock.acquire(blocking=False):
        raise SyncInProgress("synchronisation en cours")
    try:
        if not file_registry.exclude(drive_id):
            return False
        delete_chunks_by_drive_id(drive_id)
        return True
    finally:
        lock.release()


def restore_file(drive_id: str) -> bool:
    """Lifts the exclusion and starts a sync in the background to index the file again."""
    if not file_registry.restore(drive_id):
        return False
    start_background_sync()
    return True


# =========================================================
# AUTO SYNC (BACKGROUND THREAD)
# =========================================================

_auto_sync_thread: Optional[threading.Thread] = None
_auto_sync_running = False


def start_auto_sync(interval_seconds: int = 1800):
    global _auto_sync_running, _auto_sync_thread

    if _auto_sync_running:
        logger.info("Auto-sync already running")
        return

    _auto_sync_running = True

    def _sync_loop():
        logger.info(f"Auto-sync demarre (intervalle={interval_seconds}s)")
        while _auto_sync_running:
            time.sleep(interval_seconds)
            if not _auto_sync_running:
                break
            for ws in workspace.known():       # every account's sources, each in its workspace
                try:
                    with workspace.using(ws):
                        smart_sync()  # saves its last result and time itself
                except Exception as e:
                    logger.error(f"Erreur auto-sync ({ws}): {e}")

    _auto_sync_thread = threading.Thread(target=_sync_loop, daemon=True)
    _auto_sync_thread.start()
    logger.info("Thread auto-sync demarre")


def stop_auto_sync():
    global _auto_sync_running
    _auto_sync_running = False
    logger.info("Auto-sync arrete")


def get_auto_sync_status() -> dict:
    state = _state()
    return {
        "running": _auto_sync_running,
        "syncing": state.lock.locked(),
        "last_result": state.last_result,
        "last_time": state.last_time,
        # Scanned pages being read (a sync or an import): the slowest step, shown page by page
        "ocr": ocr.progress(),
    }