"""
src/retrieval/embedder.py

Dense embeddings (sentence-transformers), model loaded only once per process
(thread-safe singleton).

The model is configurable (EMBEDDING_MODEL) for the evaluation experiments.
Two traps are handled here rather than left to the caller:
  - some families need different PREFIXES for the query and for the document
    (e5: "query: " / "passage: "); without them the quality drops with no
    error at all;
  - the dimension of the vectors depends on the model: it is read from the
    model (embedding_dimension) instead of a constant kept up to date by hand.
"""

import logging
import threading

from sentence_transformers import SentenceTransformer

from src.config import EMBEDDING_MODEL

logger = logging.getLogger(__name__)

# (query prefix, document prefix) per model family
_PREFIXES = {
    "intfloat/multilingual-e5": ("query: ", "passage: "),
    "intfloat/e5": ("query: ", "passage: "),
}

_model = None
_lock = threading.Lock()


def _prefixes(model_name: str) -> tuple[str, str]:
    for family, prefixes in _PREFIXES.items():
        if model_name.startswith(family):
            return prefixes
    return "", ""


QUERY_PREFIX, DOCUMENT_PREFIX = _prefixes(EMBEDDING_MODEL)


def get_embedder() -> SentenceTransformer:
    """Model loaded only once (several hundred MB)."""
    global _model
    if _model is None:
        with _lock:
            if _model is None:
                logger.info(f"Loading embedder: {EMBEDDING_MODEL}")
                _model = SentenceTransformer(EMBEDDING_MODEL)
    return _model


def embedding_dimension() -> int:
    model = get_embedder()
    # Renamed in recent versions of sentence-transformers
    getter = getattr(model, "get_embedding_dimension", None) or model.get_sentence_embedding_dimension
    return getter()


def max_tokens() -> int:
    """Window of the model: beyond it, the text is silently truncated."""
    return get_embedder().max_seq_length


def embed_texts(texts: list[str]) -> list[list[float]]:
    """Encodes documents (chunks) in batches of 32 (speed / memory balance on CPU)."""
    return get_embedder().encode([DOCUMENT_PREFIX + t for t in texts],
                                 show_progress_bar=False, batch_size=32).tolist()


def embed_query(query: str) -> list[float]:
    """Encodes a query in the same space as the documents."""
    return get_embedder().encode(QUERY_PREFIX + query).tolist()
