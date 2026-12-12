"""
src/retrieval/sparse_encoder.py

BM25 -> sparse vector, compatible with Qdrant's SparseVector.

Why not an off-the-shelf BM25 (fastembed)?
------------------------------------------
To keep full control over the tokenization: fastembed's stemmer is tied to one
language, while this tokenizer stays language-agnostic (FR/EN/AR mixed in one
corpus).

Principle (no state to synchronize):
------------------------------------
1. Index of a token = stable hash of the token (crc32). A token always gets the
   same index, whatever the indexing order, the process or the sync: there is
   no vocabulary to build, persist or rebuild.
2. Each chunk is encoded with the saturated TF part of BM25 (normalized by the
   length of the document). The IDF is NOT stored in the vector.
3. The Qdrant collection is created with Modifier.IDF: Qdrant applies the IDF
   on the server, computed on the current corpus, hence always up to date with
   no recomputation on our side.
4. The query is encoded with a weight of 1 per distinct token; the final score
   is sum(idf(t) * saturated_tf(t, d)), i.e. BM25.

History: an earlier version assigned the indices through a vocabulary rebuilt
after each sync, while the documents had been encoded in another order. The
indices of the query no longer matched those of the documents (5.6% agreement
measured on the real database). See tests/test_sparse_search.py.
"""

import re
import zlib
from collections import Counter

from src.config import BM25_AVGDL

# Standard BM25 (Robertson/Sparck Jones), usual parameters
K1 = 1.5
B = 0.75

# Simple but multilingual tokenizer: unicode letters (French accents, Arabic,
# etc.) and digits are kept, punctuation is ignored. No stemming, to stay
# language-agnostic (French stemming would break English, and vice versa).
_TOKEN_RE = re.compile(r"[^\W\d_]+|\d+", re.UNICODE)


def tokenize(text: str) -> list[str]:
    """Tokenizes a lowercased text, multilingual (FR/EN/AR/...)."""
    return _TOKEN_RE.findall(text.lower())


def token_index(token: str) -> int:
    """
    Stable sparse index of a token: crc32 (unsigned 32 bits, like Qdrant's
    indices). Above all not hash(): it is randomly salted each time Python
    starts.
    """
    return zlib.crc32(token.encode("utf-8"))


def encode_document_sparse(text: str, avgdl: float = BM25_AVGDL) -> tuple[list[int], list[float]]:
    """
    Encodes a document as a sparse vector: saturated TF part of BM25,
        tf(t,d) * (k1+1) / ( tf(t,d) + k1*(1 - b + b*|d|/avgdl) )
    The IDF is applied by Qdrant (Modifier.IDF), not here.
    """
    tokens = tokenize(text)
    if not tokens:
        return [], []

    doc_len = len(tokens)
    norm = K1 * (1 - B + B * doc_len / avgdl)
    weights: dict[int, float] = {}
    for token, freq in Counter(tokens).items():
        # In the (very rare) case of a crc32 collision, the weights add up
        idx = token_index(token)
        weights[idx] = weights.get(idx, 0.0) + freq * (K1 + 1) / (freq + norm)

    return list(weights), list(weights.values())


def encode_query_sparse(query: str) -> tuple[list[int], list[float]]:
    """
    Encodes the query: weight 1 per distinct token (the IDF comes from Qdrant).
    A token absent from the corpus simply matches no document.
    """
    indices = list(dict.fromkeys(token_index(t) for t in tokenize(query)))
    return indices, [1.0] * len(indices)
