"""
src/ingestion/reindex.py

Full reindexing: deletes the Qdrant collection, then synchronizes the whole
Drive folder again.

To run after a change of index format (BM25 format, embedding model,
chunking...):

    python -m src.ingestion.reindex

Drive stays the source of truth: the collection can be rebuilt entirely. Before
any deletion, the access to Drive is checked AND a complete dry run (download,
extraction, chunking) is done on one file: a reindexing that would fail on
every file must not start by emptying the index.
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
    """Dry run on the first file; raises an exception on failure."""
    if not files:
        raise RuntimeError("No supported file in the Drive folder: reindexing cancelled.")
    sample = files[0]
    pages = extract_text_from_bytes(download_file(sample["id"], sample["name"], sample["mimeType"]),
                                    sample["name"], sample["format"])
    chunks = chunk_pages(pages)
    print(f"Dry run OK on '{sample['name']}': {len(pages)} pages, {len(chunks)} chunks")


def main() -> int:
    # Redirected Windows console = cp1252: never crash on a file name
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    files = list_files_recursive(GOOGLE_DRIVE_FOLDER_ID)
    print(f"Drive reachable: {len(files)} supported files")
    _preflight(files)

    if get_client().collection_exists(QDRANT_COLLECTION):
        drop_collection()
    file_registry.clear()

    stats = smart_sync(force_all=True)
    print(f"Reindexing done: {stats['new']} files indexed, {len(stats['errors'])} errors")
    for error in stats["errors"]:
        print(f"  - {error}")
    return 1 if stats["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
