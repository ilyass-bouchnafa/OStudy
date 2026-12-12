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
from dataclasses import dataclass, field

from src.config import TOP_K_RETRIEVAL, USE_DECOMPOSITION
from src.retrieval.qdrant_store import hybrid_search
from src.retrieval.query_planner import QueryPlan, looks_multipart, plan_query
from src.retrieval.rrf import reciprocal_rank_fusion

logger = logging.getLogger(__name__)


@dataclass
class RetrievalResult:
    chunks: list[dict]
    plan: QueryPlan
    # Multi-part question: (sub-question, its candidates); each group is reranked
    # against ITS sub-question (llm_chain.rerank_retrieval).
    # chunks = union of the groups (metrics of the candidates).
    groups: list[tuple[str, list[dict]]] = field(default_factory=list)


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

    if plan.sub_questions:
        per_sub = await asyncio.gather(*(asyncio.to_thread(hybrid_search, sub, k, True, drive_ids) for sub in plan.sub_questions))
        groups = list(zip(plan.sub_questions, per_sub, strict=True))
        fused = reciprocal_rank_fusion(list(per_sub), top_n=k * len(per_sub))
        logger.info(f"advanced_retrieve: {len(groups)} sous-questions, {len(fused)} chunks")
        return RetrievalResult(chunks=fused, plan=plan, groups=groups)

    searches = [asyncio.to_thread(hybrid_search, plan.standalone_question, k, True, drive_ids)]
    searches += [asyncio.to_thread(hybrid_search, query, k, True, drive_ids) for query in plan.queries]
    if plan.hypothetical_passage:
        searches.append(asyncio.to_thread(hybrid_search, plan.hypothetical_passage, k, False, drive_ids))
    results_per_variant = await asyncio.gather(*searches)

    fused = reciprocal_rank_fusion(list(results_per_variant), top_n=k)
    logger.info(f"advanced_retrieve: {len(searches)} recherches, {len(fused)} chunks fusionnes"
                f"{' (question reecrite)' if plan.rewritten else ''}")
    return RetrievalResult(chunks=fused, plan=plan)
