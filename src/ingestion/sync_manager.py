"""
src/ingestion/sync_manager.py

Corrige deux points lies a la migration Qdrant + collision de noms :

1. L'ancien get_indexed_file_timestamps() indexait par `file_name`
   (nom de fichier). C'est exactement la collision documentee : deux
   fichiers Drive de meme nom dans des dossiers differents se
   melangeaient. Desormais on indexe par `drive_id` (identifiant Drive
   stable, jamais reutilise -- voir src/ingestion/chunk_identity.py).

2. Plus aucune statistique BM25 a maintenir : les index sparse sont des
   hachages stables et Qdrant applique l'IDF cote serveur (voir
   src/retrieval/sparse_encoder.py). Un sync se contente d'indexer.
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
    Telechargement Drive avec cache local (DRIVE_CACHE_DIR), cle = drive_id +
    modifiedTime : un fichier inchange n'est jamais retelecharge, meme quand
    on reindexe tout (experiences de chunking ou d'embedder). Les anciennes
    versions d'un fichier sont supprimees du cache.
    """
    path = cache_path(file["id"], file.get("modifiedTime", ""))
    if path is not None and path.exists():
        return path.read_bytes()
    data = download_file(file["id"], file["name"], file["mimeType"], **account_kwargs(file.get("account")))
    store_in_cache(file["id"], file.get("modifiedTime", ""), data)
    return data


def cache_path(drive_id: str, modified_time: str) -> Optional[Path]:
    """Fichier du cache local pour cette version (None si le cache est desactive)."""
    if not DRIVE_CACHE_DIR:
        return None
    version = re.sub(r"[^0-9A-Za-z]", "", modified_time or "")
    return Path(workspace.place(DRIVE_CACHE_DIR)) / f"{drive_id}_{version}.bin"


def store_in_cache(drive_id: str, modified_time: str, data: bytes) -> bool:
    """Met une version en cache (les anciennes versions du fichier sont supprimees). False sans cache."""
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
    Garde le registre de fichiers aligne sur Qdrant (la source de verite
    des chunks) dans les deux cas ou ils divergent :
      - registre vide mais Qdrant rempli (premier lancement apres la mise
        en place du registre) -> reconstruit depuis les payloads, une fois ;
      - registre annoncant des fichiers indexes mais Qdrant vide (collection
        supprimee ou volume perdu) -> registre vide, tout sera reindexe.
    """
    n_points = count_points()
    if n_points and file_registry.is_empty():
        files = scan_file_states()
        for meta in files.values():
            file_registry.record(meta, n_chunks=meta["n_chunks"])
        logger.info(f"Registre reconstruit depuis Qdrant : {len(files)} fichiers")
    elif not n_points and file_registry.count_indexed():
        file_registry.clear()
        logger.warning("Qdrant vide mais registre non vide : registre reinitialise")


def ingest_drive_file(file_meta: dict, file_bytes: bytes, pages: Optional[list] = None) -> list:
    """
    Extraction -> chunking -> indexation Qdrant d'UN fichier Drive.

    Point d'entree unique de l'ingestion, partage par smart_sync() et par
    les imports depuis l'interface (import_queue.py) : un fichier uploade suit
    exactement le meme chemin qu'un fichier synchronise (meme drive_id,
    meme chunk_uid, meme store), donc le sync suivant le reconnait et le
    saute au lieu de le reindexer.

    file_meta doit contenir : id, name, path, format, modifiedTime.
    Le resultat (nombre de chunks, ou fichier vide) est enregistre dans le
    registre de fichiers. Retourne les chunk_uid indexes.
    pages : pages deja extraites (relecture par le sync), sinon extraites ici.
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
    score_chunks(chunks)  # score anti-injection, stocke avec le chunk
    index_chunks(chunks)
    learner_store.record_notions(chunks)    # the notion of each passage, for the student's progress
    file_registry.record(file_meta, n_chunks=len(chunks), content_hash=hashlib.sha256(file_bytes).hexdigest(),
                         extraction_version=EXTRACTION_VERSION)
    return [c["metadata"]["chunk_uid"] for c in chunks]


# Un seul sync a la fois : l'auto-sync, /sync et /upload partagent l'index.
# Deux syncs concurrents reindexaient et supprimaient les memes fichiers en
# parallele.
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
    Synchronisation intelligente avec Google Drive, scopee par drive_id :
    indexe les fichiers nouveaux, reindexe les fichiers modifies (ou tous
    si force_all), saute les autres, et retire de l'index les fichiers qui
    ne sont plus dans le dossier Drive.

    Non bloquant : si un sync tourne deja, retourne immediatement avec
    already_running=True.
    """
    state = _state()
    with _again_lock:
        if not state.lock.acquire(blocking=False):
            logger.info("Sync deja en cours, demande ignoree")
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
    Lance un sync dans un thread et rend la main tout de suite (utilise par
    POST /sync : un sync dure des minutes, une requete HTTP ne doit pas
    l'attendre). Retourne False si un sync tourne deja.

    Le verrou est pris ICI, avant de creer le thread : deux appels
    simultanes ne peuvent pas lancer deux syncs. Si un sync tourne, il est
    relance a sa fin ; source_id (une source qui vient d'etre ajoutee)
    s'affiche alors « en attente » d'ici la.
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
    logger.info("Demarrage de la synchronisation intelligente...")
    stats = {"new": 0, "updated": 0, "skipped": 0, "deleted": 0, "errors": [], "already_running": False}
    _progress_start()
    try:
        try:
            _reconcile_registry()
        except Exception as e:
            logger.error(f"Echec avant synchronisation (Qdrant): {e}")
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
                logger.info(f"{source.name}: {len(listed)} fichiers trouves")
            except Exception as e:
                logger.error(f"Echec du listing de {source.name}: {e}")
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
        logger.info(f"Sync termine: {stats}")
        return stats
    finally:
        _progress_end()


def _plan(listed: list, force_all: bool) -> tuple:
    """([(file, unchanged)] to read, number of files left as they are)."""
    # Fichiers a ne pas retraiter s'ils n'ont pas change (indexes ou vides) ;
    # les fichiers en erreur n'y figurent pas et sont donc retentes.
    up_to_date = file_registry.sync_state()
    excluded = file_registry.excluded_ids()
    from src.ingestion import import_queue
    importing = import_queue.pending_ids()   # envoyes depuis l'interface, indexes par la file d'import
    # PDF lus avant les regles de lecture actuelles (OCR des pages sans texte)
    older_rules = file_registry.read_with_older_rules(EXTRACTION_VERSION, PDF_FORMATS)
    work, skipped = [], 0
    for file in listed:
        drive_id = file["id"]
        if drive_id in excluded or drive_id in importing:   # retire par l'utilisateur, ou import en cours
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
            logger.info(f"{source.name} retiree pendant le sync : arret de sa lecture")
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

            # Indexer d'abord, supprimer ensuite : si le telechargement ou
            # l'extraction echoue, l'ancienne version reste interrogeable.
            if action == "updated":
                delete_stale_chunks(drive_id, keep_uids=chunk_uids)

            stats[action] += 1
            _file_progress(source.id, drive_id, "indexed" if chunk_uids else "empty")
            logger.info(f"{file['name']} indexe ({len(chunk_uids)} chunks)")

        except Exception as e:
            error_msg = f"Erreur sur {file['name']}: {str(e)}"
            logger.error(error_msg)
            stats["errors"].append(error_msg)
            file_registry.record_error(file, str(e))
            _file_progress(source.id, drive_id, "error", error=str(e))

    if source.id in removing_sources():
        return
    # Fichiers supprimes (ou sortis du dossier) : on les retire de l'index,
    # sinon ils restent cites indefiniment. Garde-fou : un listing vide alors
    # que la source avait des fichiers ressemble plus a une erreur
    # (mauvais dossier, droits, disque debranche) qu'a un dossier vide.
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
            logger.error(f"Retrait de la source {source_id} : {e}")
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
    """Un sync est en cours : il pourrait reindexer le fichier pendant sa suppression."""


def exclude_file(drive_id: str) -> bool:
    """
    Retire un fichier de l'index (chunks Qdrant) et l'exclut des syncs
    suivants. Le fichier reste sur Drive. Refuse pendant un sync.
    False si le fichier est inconnu du registre.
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
    """Leve l'exclusion et lance un sync en arriere-plan pour reindexer le fichier."""
    if not file_registry.restore(drive_id):
        return False
    start_background_sync()
    return True


# =========================================================
# AUTO SYNC (THREAD DE FOND)
# =========================================================

_auto_sync_thread: Optional[threading.Thread] = None
_auto_sync_running = False


def start_auto_sync(interval_seconds: int = 1800):
    global _auto_sync_running, _auto_sync_thread

    if _auto_sync_running:
        logger.info("Auto-sync deja en cours")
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
                        smart_sync()  # enregistre lui-meme dernier resultat et heure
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