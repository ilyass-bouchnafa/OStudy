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
    Retourne le nombre de chunks indexes.
    """
    pages = extract_text_from_bytes(file_bytes, file_meta["name"], file_meta["format"])

    for page in pages:
        page["drive_id"] = file_meta["id"]
        page["drive_path"] = file_meta["path"]
        page["file_format"] = file_meta["format"]
        page["drive_modified_time"] = file_meta.get("modifiedTime", "")

    chunks = chunk_pages(pages)
    index_chunks(chunks)
    return len(chunks)


def smart_sync(force_all: bool = False) -> dict:
    """
    Synchronisation intelligente avec Google Drive, scopee par drive_id :
    indexe les fichiers nouveaux, reindexe les fichiers modifies, saute
    les autres.
    """
    logger.info("Demarrage de la synchronisation intelligente...")

    stats = {"new": 0, "updated": 0, "skipped": 0, "errors": []}

    indexed_state = {} if force_all else get_indexed_file_state()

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
            delete_chunks_by_drive_id(drive_id)  # scope par drive_id, pas par nom
        else:
            action = "new"

        try:
            file_bytes = download_file(drive_id, file["name"], file["mimeType"])
            n_chunks = ingest_drive_file(file, file_bytes)

            stats[action] += 1
            logger.info(f"{file['name']} indexe ({n_chunks} chunks)")

        except Exception as e:
            error_msg = f"Erreur sur {file['name']}: {str(e)}"
            logger.error(error_msg)
            stats["errors"].append(error_msg)

    logger.info(f"Sync termine: {stats}")
    return stats


# =========================================================
# AUTO SYNC (THREAD DE FOND) -- inchangé dans sa logique
# =========================================================

_auto_sync_thread: Optional[threading.Thread] = None
_auto_sync_running = False
_last_sync_result = None
_last_sync_time = None


def start_auto_sync(interval_seconds: int = 1800):
    global _auto_sync_running, _auto_sync_thread

    if _auto_sync_running:
        logger.info("Auto-sync deja en cours")
        return

    _auto_sync_running = True

    def _sync_loop():
        global _last_sync_result, _last_sync_time
        logger.info(f"Auto-sync demarre (intervalle={interval_seconds}s)")
        while _auto_sync_running:
            time.sleep(interval_seconds)
            if not _auto_sync_running:
                break
            try:
                _last_sync_result = smart_sync()
                _last_sync_time = datetime.now().strftime("%H:%M:%S")
            except Exception as e:
                logger.error(f"Erreur auto-sync: {e}")
                _last_sync_result = {"error": str(e)}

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
        "last_result": _last_sync_result,
        "last_time": _last_sync_time,
    }