"""
src/generation/llm_chain.py

Assemble toutes les corrections :
  - Retrieval via Qdrant hybride (sparse+dense natif, plus de BM25
    recalcule a la requete)
  - Recherche parallele des variantes multi-query/HyDE (asyncio)
  - Reranking a seuil relatif (reranker.py)
  - Citations forcees par ID [Cx] -> remap vers [Fichier, Page] apres
    generation, avec filet de securite anti-hallucination d'ID
  - Historique de conversation scope par thread_id (SQLite, plus de
    fuite entre sessions)
  - Prompt systeme restructure : memes regles strictes, mais identite
    de produit explicite (assistant academique nomme, pas un LLM nu)
"""

import asyncio
import logging
import time

from langchain_groq import ChatGroq
from langsmith import traceable

from src.config import GROQ_API_KEY, LLM_MODEL, REFUSAL_THRESHOLD, TOP_K_RERANKED, TOP_K_RETRIEVAL
from src.retrieval.query_processor import advanced_retrieve_async
from src.retrieval.reranker import rerank
from src.generation.citation_guard import resolve_citations, detect_dominant_language
from src.generation.conversation_store import get_history, append_message, init_db
from src.generation.prompts import build_messages, is_no_answer

logger = logging.getLogger(__name__)
init_db()

# Refus decide par le code (TODO 3.6) : message dans la langue de la question
# (detectee par le planificateur), francais par defaut.
REFUSAL_MESSAGES = {
    "fr": "Je ne trouve pas cette information dans tes documents.",
    "en": "I cannot find this information in your documents.",
    "ar": "لا أجد هذه المعلومة في مستنداتك.",
}


def refusal_message(language: str | None) -> str:
    return REFUSAL_MESSAGES.get((language or "fr")[:2].lower(), REFUSAL_MESSAGES["fr"])


@traceable(run_type="chain", name="RAG Query")
def _chunk_ref(chunk: dict) -> dict:
    """Reference compacte d'un chunk pour la trace d'evaluation (sans le texte)."""
    meta = chunk["metadata"]
    return {
        "chunk_uid": meta.get("chunk_uid"),
        "drive_id": meta.get("drive_id"),
        "page": meta.get("page"),
        "score": chunk.get("score"),
        "rerank_score": chunk.get("rerank_score"),
    }


async def ask_async(
    question: str,
    thread_id: str,
    *,
    use_multi_query: bool = True,
    use_hyde: bool = True,
    use_rewrite: bool = True,
    with_trace: bool = False,
) -> dict:
    """
    Pipeline RAG complet, version async (utilisee par le backend FastAPI
    qui est lui-meme async — pas de asyncio.run() imbrique necessaire).

    Parameters
    ----------
    thread_id : identifiant de conversation, utilise pour scoper
        l'historique dans SQLite (corrige la fuite entre sessions).
    use_multi_query, use_hyde : etapes d'expansion de requete (ablations).
    use_rewrite : reecriture de la question avec l'historique avant la
        recherche (questions de suivi) ; desactivable pour les ablations.
    with_trace : ajoute une cle "trace" pour l'evaluation : plan de requete,
        candidats classes, chunks retenus, reponse brute du LLM, duree de
        chaque etape (ms) et tokens de l'appel de generation.

    Returns
    -------
    dict avec TOUJOURS les memes cles (y compris sans document trouve) :
    answer, answer_for_eval, sources, raw_contexts, dominant_doc_language,
    refused_by_gate
    (+ trace si with_trace).
    """
    timings = {}
    start = time.perf_counter()

    # Historique lu AVANT la recherche : il sert a rendre la question
    # autonome ("Et ses inconvenients ?") avant de chercher, pas seulement a
    # la generation.
    history = get_history(thread_id)

    # ETAPE 1 : planification (reecriture, multi-query, HyDE) puis recherches paralleles
    retrieval = await advanced_retrieve_async(
        question, k=TOP_K_RETRIEVAL, use_multi_query=use_multi_query, use_hyde=use_hyde,
        history=history if use_rewrite else None,
    )
    candidates, plan = retrieval.chunks, retrieval.plan
    timings["retrieval_ms"] = _elapsed_ms(start)

    if not candidates:
        # Index vide : pas d'appel LLM, et le meme format de resultat que le
        # cas nominal (l'evaluation levait KeyError sur answer_for_eval).
        message = "Aucun document indexe trouve. Lancez d'abord une synchronisation."
        result = {
            "answer": message,
            "answer_for_eval": message,
            "sources": [],
            "raw_contexts": [],
            "dominant_doc_language": "unknown",
            "refused_by_gate": False,
        }
        if with_trace:
            result["trace"] = {"plan": plan.to_dict(), "candidates": [], "final_chunks": [], "raw_answer": None,
                               "timings_ms": timings, "usage": None}
        return result

    # ETAPE 2 : reranking a seuil relatif, par rapport a la question AUTONOME
    # (le cross-encoder ne peut pas juger un passage contre "Et ses
    # inconvenients ?"). Cross-encoder sur CPU : dans un thread, sinon il
    # gele la boucle d'evenements (toutes les autres requetes attendent).
    step = time.perf_counter()
    final_chunks = await asyncio.to_thread(rerank, plan.standalone_question, candidates, TOP_K_RERANKED)
    timings["rerank_ms"] = _elapsed_ms(step)

    # ETAPE 2 bis : refus decide par le code. Si meme le meilleur passage est
    # sous le seuil calibre, aucun n'est pertinent : refus localise SANS
    # appel au LLM (deterministe, instantane, gratuit) au lieu d'esperer que
    # le prompt le fasse refuser.
    best_score = final_chunks[0].get("rerank_score") if final_chunks else None
    if REFUSAL_THRESHOLD is not None and best_score is not None and best_score < REFUSAL_THRESHOLD:
        message = refusal_message(plan.language)
        append_message(thread_id, "human", question)
        append_message(thread_id, "ai", message)
        result = {
            "answer": message,
            "answer_for_eval": message,
            "sources": [],
            "raw_contexts": [c["text"] for c in final_chunks],
            "dominant_doc_language": detect_dominant_language(final_chunks),
            "refused_by_gate": True,
        }
        if with_trace:
            timings["total_ms"] = _elapsed_ms(start)
            result["trace"] = {"plan": plan.to_dict(), "candidates": [_chunk_ref(c) for c in candidates],
                               "final_chunks": [_chunk_ref(c) for c in final_chunks], "raw_answer": None,
                               "context_ids": [], "timings_ms": timings, "usage": None}
        return result

    # ETAPE 3 : messages (prompt, contexte etiquete C1, C2..., historique,
    # langue de reponse imposee) -- voir src/generation/prompts.py
    messages, id_to_chunk = build_messages(question, final_chunks, history, plan.language)

    # ETAPE 4 : appel LLM (question d'origine + historique : le LLM voit la
    # conversation telle qu'elle a eu lieu)
    llm = ChatGroq(model=LLM_MODEL, api_key=GROQ_API_KEY, temperature=0.1)
    step = time.perf_counter()
    response = await llm.ainvoke(messages)
    timings["generation_ms"] = _elapsed_ms(step)

    # ETAPE 5 : "NO_ANSWER" (rien dans les extraits) -> refus localise par le
    # code ; sinon resolution des citations [Cx] -> [Fichier, Page] reels,
    # avec rejet silencieux des IDs hallucines (filet de securite)
    if is_no_answer(response.content):
        clean_answer, cited_sources = refusal_message(plan.language), []
        answer_for_eval = clean_answer
    else:
        clean_answer, cited_sources = resolve_citations(response.content, id_to_chunk)
        from src.generation.citation_guard import strip_cx_for_eval
        answer_for_eval = strip_cx_for_eval(response.content)

    # ETAPE 6 : persistance de l'historique (scope par thread_id)
    append_message(thread_id, "human", question)
    append_message(thread_id, "ai", clean_answer)

    result = {
        "answer": clean_answer,
        "answer_for_eval": answer_for_eval,
        "sources": cited_sources,
        "raw_contexts": [c["text"] for c in final_chunks],
        "dominant_doc_language": detect_dominant_language(final_chunks),
        "refused_by_gate": False,
    }
    if with_trace:
        timings["total_ms"] = _elapsed_ms(start)
        result["trace"] = {
            "plan": plan.to_dict(),
            "candidates": [_chunk_ref(c) for c in candidates],
            "final_chunks": [_chunk_ref(c) for c in final_chunks],
            "raw_answer": response.content,
            "context_ids": list(id_to_chunk),
            "timings_ms": timings,
            # Tokens de l'appel de generation (multi-query / HyDE non comptes)
            "usage": getattr(response, "usage_metadata", None),
        }
    return result


def _elapsed_ms(since: float) -> int:
    return round((time.perf_counter() - since) * 1000)


def clear_memory(thread_id: str):
    """Efface l'historique d'UN thread specifique (pas tous les threads
    -- corrige clear_memory() qui effacait l'historique global avant)."""
    from src.generation.conversation_store import clear_thread
    clear_thread(thread_id)