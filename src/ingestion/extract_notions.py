"""
src/ingestion/extract_notions.py

The notions of the documents indexed before they were named by a model
(src/notions.py): a new document gets them when it is indexed; this reads the
others once, from the index (no download, no OCR).

    python -m src.ingestion.extract_notions            # every document not named by a model yet
    python -m src.ingestion.extract_notions --limit 20

One model call per document. When the model cannot be reached (the limit per
minute), it waits a minute and tries the same document again, WAITS times; then
it stops (quota of the day used up, no key): running it again goes on from there.
"""

import argparse
import logging
import sys
import time

from src import learner_store
from src.ingestion import file_registry
from src.retrieval import qdrant_store

logger = logging.getLogger(__name__)

WAITS, WAIT_SECONDS = 3, 60


def pending() -> list[dict]:
    """Indexed documents whose notions were not named by a model, in the order of their path."""
    done = learner_store.documents_with_notions("model") | learner_store.documents_with_notions("empty")
    return [f for f in file_registry.list_files() if f["status"] == "indexed" and f["drive_id"] not in done]


def extract(limit: int | None = None) -> tuple[int, int]:
    """(documents named, documents left)."""
    todo = pending()
    named = 0
    for file in todo[:limit] if limit else todo:
        chunks = qdrant_store.get_file_chunks([file["drive_id"]])
        if not chunks:
            continue
        for wait in range(WAITS + 1):
            method = learner_store.record_notions(chunks, use_model=True).get(file["drive_id"])
            if method != "headings" or wait == WAITS:
                break
            logger.warning("the model did not answer for %s: trying again in %d s (%d of %d)",
                           file["name"], WAIT_SECONDS, wait + 1, WAITS)
            time.sleep(WAIT_SECONDS)
        if method == "headings":
            logger.warning("stopped at %s: the model could not name its notions (quota of the day, key); "
                           "run again later", file["name"])
            break
        named += 1
        logger.info("%s: %s", file["name"], ", ".join(learner_store.notions_of(file["drive_id"])))
    return named, len(pending())


def main() -> int:
    parser = argparse.ArgumentParser(description="Name the notions of the documents already indexed")
    parser.add_argument("--limit", type=int, help="at most this many documents")
    args = parser.parse_args()
    named, left = extract(args.limit)
    logger.info("%d documents named, %d left", named, left)
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    sys.exit(main())
