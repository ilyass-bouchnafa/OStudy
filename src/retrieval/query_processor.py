"""
src/retrieval/query_processor.py

Advanced retrieval: query planning, parallel searches, fusion.

  1. Planning (src/retrieval/query_planner.py, one LLM call at most):
     question made standalone thanks to the history, variants (multi-query),
     hypothetical passage (HyDE).
  2. Searches IN PARALLEL (asyncio.gather + to_thread: qdrant-client is
     synchronous):
       - standalone question and variants: hybrid (dense + BM25);
       - HyDE passage: DENSE only (invented text, useless lexically).
  3. RRF fusion (level 2) of the lists of each variant. Level 1 (dense +
     sparse of one variant) is done in qdrant_store.hybrid_search.

The reranker must receive plan.standalone_question, not the raw question:
a passage cannot be judged against "Et ses inconvenients ?".
"""

import asyncio
import logging
import time
from collections import Counter
from dataclasses import dataclass, field
from typing import Optional

from src.config import TOP_K_RETRIEVAL, USE_DECOMPOSITION
from src.retrieval import qdrant_store
from src.retrieval.qdrant_store import hybrid_search
from src.retrieval.query_planner import QueryPlan, looks_multipart, plan_query, question_language
from src.retrieval.rrf import reciprocal_rank_fusion
from src.retrieval.translate import other_language, translate_for_search

logger = logging.getLogger(__name__)

# The language of the documents, from a sample of passages, kept a few minutes per collection
LANGUAGE_SAMPLE = 200
LANGUAGE_TTL_S = 600
_documents_language: dict[str, tuple[float, Optional[str]]] = {}


def documents_language() -> Optional[str]:
    """The language most passages of the current collection are written in; None when no language has 60%."""
    name = qdrant_store._collection()
    cached = _documents_language.get(name)
    if cached and time.monotonic() - cached[0] < LANGUAGE_TTL_S:
        return cached[1]
    language = None
    try:
        points, _ = qdrant_store.get_client().scroll(name, limit=LANGUAGE_SAMPLE, with_payload=["text"])
        votes = Counter(question_language((p.payload or {}).get("text", "")[:600], lead=2) for p in points)
        votes.pop(None, None)
        if votes:
            top, count = votes.most_common(1)[0]
            language = top if count >= 0.6 * sum(votes.values()) else None
    except Exception as e:  # no index yet, Qdrant stopped: searched as before
        logger.info("language of the documents unknown: %s", e)
    _documents_language[name] = (time.monotonic(), language)
    return language


def _other_language(question: str) -> Optional[str]:
    """The language of the documents, when the question is clearly in another one."""
    asked = question_language(question)
    return other_language(asked, documents_language()) if asked else None


@dataclass
class RetrievalResult:
    chunks: list[dict]
    plan: QueryPlan
    # Multi-part question: (sub-question, its candidates); each group is reranked
    # against ITS sub-question (llm_chain.rerank_retrieval).
    # chunks = union of the groups (metrics of the candidates).
    groups: list[tuple[str, list[dict]]] = field(default_factory=list)
    # The questions searched, in the language of the documents (question -> translation): the reranker
    # scores each passage against both and keeps the better score
    translated: dict[str, str] = field(default_factory=dict)


async def advanced_retrieve_async(
    question: str,
    k: int = TOP_K_RETRIEVAL,
    use_multi_query: bool = True,
    use_hyde: bool = True,
    history=None,
    use_decomposition: bool = USE_DECOMPOSITION,
    drive_ids=None,
    tutor: bool = False,
) -> RetrievalResult:
    """
    history: last messages of the conversation (resolves the references of
    follow-up questions); None = no rewriting.
    use_multi_query / use_hyde: can be disabled for the ablations; without a
    history or an expansion, no LLM call and a single search.
    use_decomposition: question detected as multipart -> sub-questions, one
    search per sub-question.
    drive_ids: scope of the conversation, applied to EVERY search (question,
    variants, HyDE, sub-questions); None = all the documents.
    tutor: Tutor mode (planner on every message, intent of the student).
    """
    decompose = use_decomposition and looks_multipart(question)
    plan = await plan_query(question, history, use_multi_query, use_hyde, decompose, tutor=tutor)
    course_language = _other_language(plan.standalone_question or question)
    translated = (await translate_for_search(plan.sub_questions or [plan.standalone_question], course_language)
                  if course_language else {})
    plan.course_query = translated.get(plan.standalone_question)

    def searched(text: str):
        """A question, and its translation when there is one, merged."""
        if text not in translated:
            return asyncio.to_thread(hybrid_search, text, k, True, drive_ids)

        async def both():
            found = await asyncio.gather(asyncio.to_thread(hybrid_search, text, k, True, drive_ids),
                                         asyncio.to_thread(hybrid_search, translated[text], k, True, drive_ids))
            return reciprocal_rank_fusion(list(found), top_n=k)
        return both()

    if plan.sub_questions:
        per_sub = await asyncio.gather(*(searched(sub) for sub in plan.sub_questions))
        groups = list(zip(plan.sub_questions, per_sub, strict=True))
        fused = reciprocal_rank_fusion(list(per_sub), top_n=k * len(per_sub))
        logger.info(f"advanced_retrieve: {len(groups)} sub-questions, {len(fused)} chunks")
        return RetrievalResult(chunks=fused, plan=plan, groups=groups, translated=translated)

    searches = [asyncio.to_thread(hybrid_search, plan.standalone_question, k, True, drive_ids)]
    searches += [asyncio.to_thread(hybrid_search, query, k, True, drive_ids)
                 for query in [*plan.queries, *([plan.course_query] if plan.course_query else [])]]
    if plan.hypothetical_passage:
        searches.append(asyncio.to_thread(hybrid_search, plan.hypothetical_passage, k, False, drive_ids))
    results_per_variant = await asyncio.gather(*searches)

    fused = reciprocal_rank_fusion(list(results_per_variant), top_n=k)
    logger.info(f"advanced_retrieve: {len(searches)} searches, {len(fused)} chunks merged"
                f"{' (question rewritten)' if plan.rewritten else ''}")
    return RetrievalResult(chunks=fused, plan=plan, translated=translated)
