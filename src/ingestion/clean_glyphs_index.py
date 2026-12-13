"""
src/ingestion/clean_glyphs_index.py

Cleans the passages already indexed that hold private-use characters
(src/ingestion/glyphs.py): their text is cleaned and their vectors computed
again, in place. The files are not downloaded or read again (no OCR); the
other passages are not touched.

    python -m src.ingestion.clean_glyphs_index            # every workspace collection
    python -m src.ingestion.clean_glyphs_index --dry-run  # count only

Measured on a copy of the index (82 questions, search only): reranked
Recall@10 0.899 -> 0.918, MRR 0.821 -> 0.835, false refusals 5.6% -> 4.2%.
"""

import argparse
import logging
import sys

from qdrant_client.models import PointStruct, SparseVector

from src.config import QDRANT_COLLECTION
from src.ingestion.glyphs import _PRIVATE_USE, clean_glyphs
from src.retrieval import qdrant_store
from src.retrieval.document_text import retrieval_text
from src.retrieval.embedder import embed_texts
from src.retrieval.sparse_encoder import encode_document_sparse

logger = logging.getLogger(__name__)


def _dirty(payload: dict) -> bool:
    return bool(_PRIVATE_USE.search(payload.get("text") or "") or _PRIVATE_USE.search(payload.get("context_header") or ""))


def _cleaned_chunk(payload: dict) -> dict:
    metadata = {k: v for k, v in payload.items() if k != "text"}
    if metadata.get("context_header"):
        metadata["context_header"] = clean_glyphs(metadata["context_header"])
    return {"text": clean_glyphs(payload.get("text") or ""), "metadata": metadata}


def clean_collection(name: str, dry_run: bool = False, batch: int = 256) -> tuple[int, int]:
    """(passages read, passages cleaned) in one collection."""
    client = qdrant_store.get_client()
    offset, seen, cleaned = None, 0, 0
    while True:
        points, offset = client.scroll(name, limit=batch, offset=offset, with_payload=True, with_vectors=False)
        seen += len(points)
        dirty = [p for p in points if _dirty(p.payload)]
        if dirty and not dry_run:
            chunks = [_cleaned_chunk(p.payload) for p in dirty]
            dense = embed_texts([retrieval_text(c) for c in chunks])
            updated = []
            for point, chunk, vector in zip(dirty, chunks, dense, strict=True):
                indices, values = encode_document_sparse(retrieval_text(chunk))
                updated.append(PointStruct(
                    id=point.id,
                    vector={qdrant_store.DENSE_VECTOR_NAME: vector,
                            qdrant_store.SPARSE_VECTOR_NAME: SparseVector(indices=indices, values=values)},
                    payload={**chunk["metadata"], "text": chunk["text"]}))
            client.upsert(name, points=updated)
        cleaned += len(dirty)
        if offset is None:
            return seen, cleaned


def main() -> int:
    parser = argparse.ArgumentParser(description="Clean the indexed passages that hold private-use characters")
    parser.add_argument("--dry-run", action="store_true", help="count the passages to clean, change nothing")
    args = parser.parse_args()
    client = qdrant_store.get_client()
    names = sorted(c.name for c in client.get_collections().collections
                   if c.name == QDRANT_COLLECTION or c.name.startswith(f"{QDRANT_COLLECTION}__"))
    for name in names:
        seen, cleaned = clean_collection(name, dry_run=args.dry_run)
        logger.info("%s: %d of %d passages %s", name, cleaned, seen, "to clean" if args.dry_run else "cleaned")
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    sys.exit(main())
