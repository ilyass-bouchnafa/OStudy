"""
src/retrieval/query_processor.py

Retrieval avance : planification de la requete, recherches paralleles,
fusion.

  1. Planification (src/retrieval/query_planner.py, un appel LLM au plus) :
     question rendue autonome grace a l'historique, reformulations
     (multi-query), passage hypothetique (HyDE).
  2. Recherches EN PARALLELE (asyncio.gather + to_thread : qdrant-client est
     synchrone) :
       - question autonome et reformulations : hybride (dense + BM25) ;
       - passage HyDE : DENSE seulement (texte invente, inutile en lexical).
  3. Fusion RRF (niveau 2) des listes de chaque variante. Le niveau 1
     (dense + sparse d'une meme variante) est fait dans
     qdrant_store.hybrid_search.

Le reranker doit recevoir plan.standalone_question, pas la question brute :
"Et ses inconvenients ?" ne permet pas de juger un passage.
"""

import asyncio
import logging
from dataclasses import dataclass

from src.config import TOP_K_RETRIEVAL
from src.retrieval.qdrant_store import hybrid_search
from src.retrieval.query_planner import QueryPlan, plan_query
from src.retrieval.rrf import reciprocal_rank_fusion

logger = logging.getLogger(__name__)


@dataclass
class RetrievalResult:
    chunks: list[dict]
    plan: QueryPlan


async def advanced_retrieve_async(
    question: str,
    k: int = TOP_K_RETRIEVAL,
    use_multi_query: bool = True,
    use_hyde: bool = True,
    history=None,
) -> RetrievalResult:
    """
    history : derniers messages de la conversation (resolution des
    references dans les questions de suivi) ; None = pas de reecriture.
    use_multi_query / use_hyde : desactivables pour les ablations ; sans
    historique ni expansion, aucun appel LLM et une seule recherche.
    """
    plan = await plan_query(question, history, use_multi_query, use_hyde)

    searches = [asyncio.to_thread(hybrid_search, plan.standalone_question, k)]
    searches += [asyncio.to_thread(hybrid_search, query, k) for query in plan.queries]
    if plan.hypothetical_passage:
        searches.append(asyncio.to_thread(hybrid_search, plan.hypothetical_passage, k, False))
    results_per_variant = await asyncio.gather(*searches)

    fused = reciprocal_rank_fusion(list(results_per_variant), top_n=k)
    logger.info(f"advanced_retrieve: {len(searches)} recherches, {len(fused)} chunks fusionnes"
                f"{' (question reecrite)' if plan.rewritten else ''}")
    return RetrievalResult(chunks=fused, plan=plan)
