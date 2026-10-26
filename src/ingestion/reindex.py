"""
src/ingestion/reindex.py

Reindexation complete : supprime la collection Qdrant puis resynchronise
tout le dossier Drive.

A lancer apres un changement de format d'index (format BM25, modele
d'embedding, chunking...) :

    python -m src.ingestion.reindex

Drive reste la source de verite : la collection est entierement
reconstructible. L'acces a Drive est verifie AVANT la suppression, pour ne
pas se retrouver avec un index vide si l'authentification echoue.
"""

import logging
import sys

from src.config import GOOGLE_DRIVE_FOLDER_ID, QDRANT_COLLECTION
from src.ingestion.gdrive_loader import list_files_recursive
from src.ingestion.sync_manager import smart_sync
from src.retrieval.qdrant_store import drop_collection, get_client


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    files = list_files_recursive(GOOGLE_DRIVE_FOLDER_ID)
    print(f"Drive accessible : {len(files)} fichiers supportes")

    if get_client().collection_exists(QDRANT_COLLECTION):
        drop_collection()

    stats = smart_sync(force_all=True)
    print(f"Reindexation terminee : {stats['new']} fichiers indexes, {len(stats['errors'])} erreurs")
    for error in stats["errors"]:
        print(f"  - {error}")
    return 1 if stats["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
