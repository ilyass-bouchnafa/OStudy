"""
src/retrieval/document_text.py

Text of a chunk as the search models SEE it (dense embedding, BM25,
cross-encoder), as opposed to the text displayed and sent to the LLM, which
stays the raw text of the chunk.

With CONTEXTUAL_HEADER enabled, the contextual header produced by the chunker
is prepended ("SE/Chap2_SGF — 3. Allocation"): a short or
ambiguous chunk ("Il contient 13 adresses...") can then be tied to its
document and its section. Same idea as contextual retrieval, without the LLM
call that usually writes this context. Enabled by an environment variable so
that its effect can be measured on its own.

The same flag must hold at indexing time AND at query time (reranker):
changing CONTEXTUAL_HEADER requires a reindexing.
"""

from src.config import CONTEXTUAL_HEADER


def retrieval_text(chunk: dict) -> str:
    header = chunk["metadata"].get("context_header")
    if CONTEXTUAL_HEADER and header:
        return f"{header}\n{chunk['text']}"
    return chunk["text"]
