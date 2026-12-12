"""
src/retrieval/rrf.py

Reciprocal Rank Fusion (RRF), used at two levels of the pipeline:

  Level 1 (per query variant): sparse (BM25) + dense fusion
  Level 2 (across variants)  : fusion of the results of
            [original question, multi-query variants, HyDE]

Why RRF rather than a weighted sum (alpha)?
-------------------------------------------
- An alpha score mixes two totally different scales (raw BM25 and cosine
  similarity), normalized by hand: fragile, sensitive to the corpus, and
  alpha has to be tuned for each dataset.
- RRF ONLY looks at the rank of each document in each list, not at the raw
  score. A document ranked 1st in dense AND 3rd in sparse rises naturally,
  without comparing scales that cannot be compared.
- It is what most hybrid search engines use in production (Elasticsearch RRF,
  Qdrant's native fusion, etc.).
"""

from collections import defaultdict
from typing import Dict, List


def _chunk_key(chunk: dict) -> str:
    """Unique and stable identifier of a chunk (see chunk_identity.py)."""
    meta = chunk["metadata"]
    return meta.get("chunk_uid") or (
        f"{meta.get('drive_id', meta.get('source'))}_"
        f"p{meta.get('page', 0)}_c{meta.get('chunk_index', 0)}"
    )


def reciprocal_rank_fusion(
    results_list: List[List[dict]],
    k: int = 60,
    top_n: int = 20,
) -> List[dict]:
    """
    Merges several ranked lists of chunks into one, by Reciprocal Rank Fusion.

    Parameters
    ----------
    results_list: list of lists of chunks, each one ALREADY sorted by
        decreasing relevance (rank 1 = the most relevant).
    k: RRF smoothing constant (60 is the standard value in the literature; the
        larger k is, the more the low ranks count).
    top_n: number of chunks kept after the fusion.

    Returns
    -------
    List of chunks sorted by RRF score, in the input format (dict with
    "metadata", "text", ...), with a "score" field added.
    """
    score_dict: Dict[str, float] = defaultdict(float)
    chunk_dict: Dict[str, dict] = {}

    for ranked_list in results_list:
        for rank, chunk in enumerate(ranked_list, start=1):
            key = _chunk_key(chunk)
            score_dict[key] += 1.0 / (k + rank)
            if key not in chunk_dict:
                chunk_dict[key] = chunk

    # Ties are frequent in RRF (ranks (2, 5) and (5, 2) -> same score): broken by
    # key, for an order that can be reproduced from one run to the next (otherwise
    # the evaluation metrics vary for no reason).
    sorted_items = sorted(score_dict.items(), key=lambda x: (-x[1], x[0]))

    final_results = []
    for key, rrf_score in sorted_items[:top_n]:
        chunk = dict(chunk_dict[key])
        chunk["score"] = round(rrf_score, 5)
        final_results.append(chunk)

    return final_results