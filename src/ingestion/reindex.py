"""
src/ingestion/reindex.py

Reindexation complete : supprime la collection Qdrant puis resynchronise
tout le dossier Drive.

A lancer apres un changement de format d'index (format BM25, modele
d'embedding, chunking...) :

    python -m src.ingestion.reindex

Drive reste la source de verite : la collection est entierement
reconstructible. Avant toute suppression, on verifie l'acces a Drive ET on
fait un essai a blanc complet (telechargement, extraction, chunking) sur un
fichier : une reindexation qui echouerait sur tous les fichiers ne doit pas
commencer par vider l'index.
"""

import logging
import sys

from src.config import GOOGLE_DRIVE_FOLDER_ID, QDRANT_COLLECTION
from src.ingestion.chunker import chunk_pages
from src.ingestion.file_router import extract_text_from_bytes
from src.ingestion.gdrive_loader import download_file, list_files_recursive
from src.ingestion.sync_manager import smart_sync
from src.ingestion import file_registry
from src.retrieval.qdrant_store import drop_collection, get_client


def _preflight(files: list[dict]) -> None:
    """Essai a blanc sur le premier fichier ; leve une exception en cas d'echec."""
    if not files:
        raise RuntimeError("Aucun fichier supporte dans le dossier Drive : reindexation annulee.")
    sample = files[0]
    pages = extract_text_from_bytes(download_file(sample["id"], sample["name"], sample["mimeType"]),
                                    sample["name"], sample["format"])
    chunks = chunk_pages(pages)
    print(f"Essai a blanc OK sur '{sample['name']}' : {len(pages)} pages, {len(chunks)} chunks")


def main() -> int:
    # Console Windows redirigee = cp1252 : ne jamais planter sur un nom de fichier
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    files = list_files_recursive(GOOGLE_DRIVE_FOLDER_ID)
    print(f"Drive accessible : {len(files)} fichiers supportes")
    _preflight(files)

    if get_client().collection_exists(QDRANT_COLLECTION):
        drop_collection()
    file_registry.clear()

    stats = smart_sync(force_all=True)
    print(f"Reindexation terminee : {stats['new']} fichiers indexes, {len(stats['errors'])} erreurs")
    for error in stats["errors"]:
        print(f"  - {error}")
    return 1 if stats["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
