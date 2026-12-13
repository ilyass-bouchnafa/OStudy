"""
src/retrieval/reranker.py

Reranks the candidates with a cross-encoder, then filters them with a
threshold RELATIVE to the best score of THIS query.

Why not an absolute threshold (`rerank_score > -5.0`)?
------------------------------------------------------
The score scale of a CrossEncoder depends ENTIRELY on the model: -5.0 can be
"very bad" for one and "average" for another. Two consequences observed:
  - if ALL the retrieved chunks are moderately relevant (around -6 to -8),
    the threshold rejects everything;
  - if a single chunk is very relevant (-1) and the others mediocre (-4.9),
    it keeps borderline chunks that should not have passed.

The chunks kept are those above:
    best_score - margin
It adapts to the scale of the model AND to the difficulty of each question.

When even the best chunk is off topic, the relative threshold means nothing:
the refusal is then decided by the code, before any LLM call, with a threshold
calibrated on unanswerable questions (REFUSAL_THRESHOLD in src/config.py).
"""

import logging
import threading
from sentence_transformers import CrossEncoder
from src.config import RERANK_MARGIN, RERANKER_MODEL, TOP_K_RERANKED
from src.retrieval.document_text import retrieval_text

logger = logging.getLogger(__name__)

_reranker = None
_lock = threading.Lock()

# Relative margin: every chunk whose score is within RELATIVE_MARGIN points of the
# best score of the current query is kept (src/config.py, RERANK_MARGIN).
RELATIVE_MARGIN = RERANK_MARGIN

# Absolute floor: when EVEN the best chunk is below it, the list is considered
# off topic (see the module's docstring). Chosen by eye for
# cross-encoder/mmarco-mMiniLMv2-L12-H384-v1, not calibrated: the refusal
# itself relies on REFUSAL_THRESHOLD, which is.
FLOOR_SCORE = -8.0


def get_reranker() -> CrossEncoder:
    global _reranker
    if _reranker is None:
        with _lock:
            if _reranker is None:
                logger.info(f"reranker: loading the model {RERANKER_MODEL}")
                _reranker = CrossEncoder(RERANKER_MODEL)
    return _reranker


def rerank(question: str, chunks: list[dict], top_k: int = TOP_K_RERANKED, relative: bool = True,
           also: str | None = None) -> list[dict]:
    """
    Reorders the chunks by relevance (question, chunk) with a CrossEncoder,
    then filters with a threshold RELATIVE to the best score of this query (see
    the module's docstring for the reasoning).
    relative=False: no relative filter (a whole topic for the sheets, quizzes...;
    the absolute threshold is applied by the caller).
    also: the question in the language of the documents; each chunk keeps the
    better of its two scores. Arabic and Spanish questions on French courses:
    right pages in the first 10, 0.64 -> 0.82 and 0.61 -> 0.82 (A/B of 2026-12-13).
    """
    if not chunks:
        return []

    reranker = get_reranker()
    texts = [retrieval_text(chunk) for chunk in chunks]
    scores = reranker.predict([(question, text) for text in texts])
    if also:
        scores = [max(a, b) for a, b in zip(scores, reranker.predict([(also, text) for text in texts]), strict=True)]

    for chunk, score in zip(chunks, scores, strict=True):
        chunk["rerank_score"] = float(score)

    sorted_chunks = sorted(chunks, key=lambda x: x["rerank_score"], reverse=True)
    best_score = sorted_chunks[0]["rerank_score"]

    if not relative or best_score < FLOOR_SCORE:
        # The whole list is off topic: no relative filter, the top_k are returned; the
        # code then decides the refusal, from the best score.
        return sorted_chunks[:top_k]

    # Never empty: the best chunk always passes its own threshold
    relative_threshold = best_score - RELATIVE_MARGIN
    good_chunks = [c for c in sorted_chunks if c["rerank_score"] >= relative_threshold]
    return good_chunks[:top_k]