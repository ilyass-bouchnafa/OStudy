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
    # Question a plusieurs parties : (sous-question, ses candidats) ; chaque
    # groupe est reranke contre SA sous-question (llm_chain.rerank_retrieval).
    # chunks = union des groupes (metriques de candidats).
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
    history : derniers messages de la conversation (resolution des
    references dans les questions de suivi) ; None = pas de reecriture.
    use_multi_query / use_hyde : desactivables pour les ablations ; sans
    historique ni expansion, aucun appel LLM et une seule recherche.
    use_decomposition : question detectee multi-parties -> sous-questions,
    une recherche par sous-question.
    drive_ids : perimetre de la conversation, applique a CHAQUE recherche
    (question, reformulations, HyDE, sous-questions) ; None = tous les documents.
    tutor : mode Tuteur (planificateur a chaque message, intention de l'eleve).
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
