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

import logging
import threading
import time
from datetime import datetime
from typing import Optional

from src.ingestion.gdrive_loader import list_files_recursive, download_file
from src.ingestion.file_router import extract_text_from_bytes
from src.ingestion.chunker import chunk_pages

from src.retrieval.qdrant_store import (
    index_chunks,
    get_all_chunks,
    delete_chunks_by_drive_id,
    delete_stale_chunks,
)

from src.config import GOOGLE_DRIVE_FOLDER_ID

logger = logging.getLogger(__name__)


def get_indexed_file_state() -> dict:
    """
    Retourne {drive_id: drive_modified_time} pour tous les fichiers
    indexes -- scope par drive_id, PAS par nom de fichier (fix de la
    collision). Deux fichiers de meme nom dans des dossiers differents
    ont des drive_id distincts et ne se melangent plus jamais.
    """
    try:
        all_chunks = get_all_chunks()
        state = {}
        for chunk in all_chunks:
            meta = chunk.get("metadata", {})
            drive_id = meta.get("drive_id")
            mod_time = meta.get("drive_modified_time", "")
            if drive_id and drive_id not in state:
                state[drive_id] = mod_time
        logger.info(f"{len(state)} fichiers indexes (scope par drive_id)")
        return state
    except Exception as e:
        logger.warning(f"Echec recuperation etat indexe: {e}")
        return {}


def ingest_drive_file(file_meta: dict, file_bytes: bytes) -> int:
    """
    Extraction -> chunking -> indexation Qdrant d'UN fichier Drive.

    Point d'entree unique de l'ingestion, partage par smart_sync() et par
    l'upload depuis l'UI (drive_uploader.py) : un fichier uploade suit
    exactement le meme chemin qu'un fichier synchronise (meme drive_id,
    meme chunk_uid, meme store), donc le sync suivant le reconnait et le
    saute au lieu de le reindexer.

    file_meta doit contenir : id, name, path, format, modifiedTime.
    Retourne les chunk_uid indexes.
    """
    pages = extract_text_from_bytes(file_bytes, file_meta["name"], file_meta["format"])

    for page in pages:
        page["drive_id"] = file_meta["id"]
        page["drive_path"] = file_meta["path"]
        page["file_format"] = file_meta["format"]
        page["drive_modified_time"] = file_meta.get("modifiedTime", "")

    chunks = chunk_pages(pages)
    index_chunks(chunks)
    return [c["metadata"]["chunk_uid"] for c in chunks]


# Un seul sync a la fois : l'auto-sync, /sync et /upload partagent l'index.
# Deux syncs concurrents reindexaient et supprimaient les memes fichiers en
# parallele.
_sync_lock = threading.Lock()
_last_sync_result = None
_last_sync_time = None


def smart_sync(force_all: bool = False) -> dict:
    """
    Synchronisation intelligente avec Google Drive, scopee par drive_id :
    indexe les fichiers nouveaux, reindexe les fichiers modifies (ou tous
    si force_all), saute les autres, et retire de l'index les fichiers qui
    ne sont plus dans le dossier Drive.

    Non bloquant : si un sync tourne deja, retourne immediatement avec
    already_running=True.
    """
    if not _sync_lock.acquire(blocking=False):
        logger.info("Sync deja en cours, demande ignoree")
        return {"new": 0, "updated": 0, "skipped": 0, "deleted": 0, "errors": [], "already_running": True}
    try:
        stats = _run_sync(force_all)
    finally:
        _sync_lock.release()

    _record_result(stats)
    return stats


def start_background_sync(force_all: bool = False) -> bool:
    """
    Lance un sync dans un thread et rend la main tout de suite (utilise par
    POST /sync : un sync dure des minutes, une requete HTTP ne doit pas
    l'attendre). Retourne False si un sync tourne deja.

    Le verrou est pris ICI, avant de creer le thread : deux appels
    simultanes ne peuvent pas lancer deux syncs.
    """
    if not _sync_lock.acquire(blocking=False):
        return False

    def _target():
        try:
            _record_result(_run_sync(force_all))
        except Exception as e:
            logger.error(f"Erreur sync en arriere-plan: {e}")
            _record_result({"new": 0, "updated": 0, "skipped": 0, "deleted": 0,
                            "errors": [str(e)], "already_running": False})
        finally:
            _sync_lock.release()

    threading.Thread(target=_target, daemon=True, name="drive-sync").start()
    return True


def _record_result(stats: dict) -> None:
    global _last_sync_result, _last_sync_time
    _last_sync_result = stats
    _last_sync_time = datetime.now().strftime("%H:%M:%S")


def _run_sync(force_all: bool) -> dict:
    logger.info("Demarrage de la synchronisation intelligente...")

    stats = {"new": 0, "updated": 0, "skipped": 0, "deleted": 0, "errors": [], "already_running": False}

    indexed_state = get_indexed_file_state()

    try:
        drive_files = list_files_recursive(GOOGLE_DRIVE_FOLDER_ID)
        logger.info(f"{len(drive_files)} fichiers trouves sur Drive")
    except Exception as e:
        logger.error(f"Echec de listing Drive: {e}")
        stats["errors"].append(str(e))
        return stats

    for file in drive_files:
        drive_id = file["id"]
        drive_mod_time = file.get("modifiedTime", "")

        if drive_id in indexed_state:
            stored_timestamp = indexed_state[drive_id]
            if stored_timestamp and stored_timestamp == drive_mod_time and not force_all:
                stats["skipped"] += 1
                continue
            action = "updated"
        else:
            action = "new"

        try:
            file_bytes = download_file(drive_id, file["name"], file["mimeType"])
            chunk_uids = ingest_drive_file(file, file_bytes)

            # Indexer d'abord, supprimer ensuite : si le telechargement ou
            # l'extraction echoue, l'ancienne version reste interrogeable.
            if action == "updated":
                delete_stale_chunks(drive_id, keep_uids=chunk_uids)

            stats[action] += 1
            logger.info(f"{file['name']} indexe ({len(chunk_uids)} chunks)")

        except Exception as e:
            error_msg = f"Erreur sur {file['name']}: {str(e)}"
            logger.error(error_msg)
            stats["errors"].append(error_msg)

    # Fichiers supprimes (ou sortis du dossier) sur Drive : on les retire de
    # l'index, sinon ils restent cites indefiniment. Garde-fou : un listing
    # vide alors que l'index ne l'est pas ressemble plus a une erreur de
    # configuration (mauvais dossier, droits) qu'a un Drive vide.
    removed = indexed_state.keys() - {f["id"] for f in drive_files}
    if removed and not drive_files:
        msg = f"Listing Drive vide : suppression de {len(removed)} fichiers indexes annulee par securite"
        logger.error(msg)
        stats["errors"].append(msg)
    else:
        for drive_id in removed:
            delete_chunks_by_drive_id(drive_id)
            stats["deleted"] += 1

    logger.info(f"Sync termine: {stats}")
    return stats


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
            try:
                smart_sync()  # enregistre lui-meme dernier resultat et heure
            except Exception as e:
                logger.error(f"Erreur auto-sync: {e}")

    _auto_sync_thread = threading.Thread(target=_sync_loop, daemon=True)
    _auto_sync_thread.start()
    logger.info("Thread auto-sync demarre")


def stop_auto_sync():
    global _auto_sync_running
    _auto_sync_running = False
    logger.info("Auto-sync arrete")


def get_auto_sync_status() -> dict:
    return {
        "running": _auto_sync_running,
        "syncing": _sync_lock.locked(),
        "last_result": _last_sync_result,
        "last_time": _last_sync_time,
    }