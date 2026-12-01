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
from dataclasses import dataclass
from typing import Optional

from groq import AsyncGroq
from langsmith import traceable

from src.config import (GROQ_API_KEY, LLM_MODEL, LLM_REASONING_EFFORT, LLM_TEMPERATURE, REFUSAL_THRESHOLD,
                        TOP_K_RERANKED, TOP_K_RETRIEVAL, USE_HYDE, USE_MULTI_QUERY)
from src.retrieval.query_processor import advanced_retrieve_async
from src.retrieval.reranker import rerank
from src.generation.citation_guard import resolve_citations, detect_dominant_language, strip_cx_for_eval
from src.generation.conversation_store import get_history, append_message, init_db
from src.generation.injection_guard import filter_chunks, strip_untrusted_urls
from src.generation.prompts import build_messages, is_no_answer, replace_inline_no_answer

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


# Partie non couverte d'une reponse partielle (remplace un NO_ANSWER en
# ligne). Volontairement differente des REFUSAL_MESSAGES : une reponse
# partielle n'est pas un refus.
PARTIAL_MESSAGES = {
    "fr": "Tes documents ne couvrent pas cette partie.",
    "en": "Your documents do not cover this part.",
    "ar": "مستنداتك لا تغطي هذا الجزء.",
}


def partial_message(language: str | None) -> str:
    return PARTIAL_MESSAGES.get((language or "fr")[:2].lower(), PARTIAL_MESSAGES["fr"])


_ROLES = {"system": "system", "human": "user", "ai": "assistant"}
_client = None


async def call_llm(messages: list) -> tuple[str, dict]:
    """
    Appel de generation par le SDK groq (TODO 3.10) : langchain-groq 0.2.0,
    anterieur a gpt-oss, ne transmettait pas reasoning_effort. Retourne le
    texte et l'usage, tokens de raisonnement compris (factures en sortie).
    """
    global _client
    if _client is None:
        _client = AsyncGroq(api_key=GROQ_API_KEY)
    response = await _client.chat.completions.create(
        model=LLM_MODEL, temperature=LLM_TEMPERATURE, reasoning_effort=LLM_REASONING_EFFORT,
        messages=[{"role": _ROLES[m.type], "content": m.content} for m in messages],
    )
    usage = response.usage
    details = getattr(usage, "completion_tokens_details", None)
    return response.choices[0].message.content or "", {
        "input_tokens": usage.prompt_tokens,
        "output_tokens": usage.completion_tokens,
        "total_tokens": usage.total_tokens,
        "reasoning_tokens": getattr(details, "reasoning_tokens", None),
    }


@dataclass
class Generation:
    answer: str                    # reponse finale, citations resolues
    answer_for_eval: str           # sans citations (juge)
    sources: list
    raw_answer: Optional[str]      # sortie brute du LLM (None : pas d'appel)
    context_ids: list
    kept_chunks: list              # extraits effectivement envoyes au LLM
    dropped_chunks: list           # ecartes comme tentatives d'injection
    usage: Optional[dict]
    unsourced: bool = False        # reponse (pas un refus) sans aucune citation valide


async def generate_answer(question: str, chunks: list[dict], history: list,
                          language: Optional[str]) -> Generation:
    """
    Etape de generation, partagee par ask_async et par la suite d'injection
    (evaluation/injection.py) : celle-ci teste donc exactement le chemin de
    production.
      1. chunks qui donnent des ordres a l'assistant ecartes (injection_guard) ;
      2. prompt + contexte etiquete C1, C2... + historique + langue imposee ;
      3. "NO_ANSWER" -> refus localise ; NO_ANSWER en ligne (reponse
         partielle) -> "partie non couverte" localise ; citations [Cx] resolues ;
      4. URL absentes des extraits conserves retirees (filet de securite) ;
      5. reponse sans aucune citation valide -> marquee `unsourced`.
    """
    kept, dropped = filter_chunks(chunks)
    if not kept:
        message = refusal_message(language)
        return Generation(message, message, [], None, [], [], dropped, None)

    messages, id_to_chunk = build_messages(question, kept, history, language)
    raw_answer, usage = await call_llm(messages)

    if is_no_answer(raw_answer):
        message = refusal_message(language)
        return Generation(message, message, [], raw_answer, list(id_to_chunk), kept, dropped, usage)

    trusted = [c["text"] for c in kept]
    content = replace_inline_no_answer(raw_answer, partial_message(language))
    clean_answer, cited_sources = resolve_citations(content, id_to_chunk)
    return Generation(
        answer=strip_untrusted_urls(clean_answer, trusted),
        answer_for_eval=strip_untrusted_urls(strip_cx_for_eval(content), trusted),
        sources=cited_sources, raw_answer=raw_answer, context_ids=list(id_to_chunk),
        kept_chunks=kept, dropped_chunks=dropped, usage=usage,
        # Pas de relance : apres la correction des citations "[ C4 ]", 0 cas
        # sur les 15 reponses du volet v2 ; une relance couterait un appel
        # LLM pour rien. L'utilisateur est averti (badge dans l'UI).
        unsourced=not cited_sources,
    )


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


@traceable(run_type="chain", name="RAG Query")
async def ask_async(
    question: str,
    thread_id: str,
    *,
    use_multi_query: bool = USE_MULTI_QUERY,
    use_hyde: bool = USE_HYDE,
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
    use_multi_query, use_hyde : etapes d'expansion de requete, desactivees
        par defaut (src/config.py : gain absorbe par le reranker, mesure 3.4).
    use_rewrite : reecriture de la question avec l'historique avant la
        recherche (questions de suivi) ; desactivable pour les ablations.
    with_trace : ajoute une cle "trace" pour l'evaluation : plan de requete,
        candidats classes, chunks retenus, reponse brute du LLM, duree de
        chaque etape (ms) et tokens de l'appel de generation.

    Returns
    -------
    dict avec TOUJOURS les memes cles (y compris sans document trouve) :
    answer, answer_for_eval, sources, raw_contexts, dominant_doc_language,
    refused_by_gate, unsourced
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
            "unsourced": False,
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
            "unsourced": False,
        }
        if with_trace:
            timings["total_ms"] = _elapsed_ms(start)
            result["trace"] = {"plan": plan.to_dict(), "candidates": [_chunk_ref(c) for c in candidates],
                               "final_chunks": [_chunk_ref(c) for c in final_chunks], "raw_answer": None,
                               "context_ids": [], "timings_ms": timings, "usage": None}
        return result

    # ETAPES 3 a 5 : generation (filtre anti-injection, prompt, appel LLM,
    # NO_ANSWER, citations, URL) -- voir generate_answer. Question d'origine
    # + historique : le LLM voit la conversation telle qu'elle a eu lieu.
    step = time.perf_counter()
    generation = await generate_answer(question, final_chunks, history, plan.language)
    timings["generation_ms"] = _elapsed_ms(step)

    # ETAPE 6 : persistance de l'historique (scope par thread_id)
    append_message(thread_id, "human", question)
    append_message(thread_id, "ai", generation.answer)

    result = {
        "answer": generation.answer,
        "answer_for_eval": generation.answer_for_eval,
        "sources": generation.sources,
        "raw_contexts": [c["text"] for c in generation.kept_chunks],
        "dominant_doc_language": detect_dominant_language(final_chunks),
        "refused_by_gate": False,
        "unsourced": generation.unsourced,
    }
    if with_trace:
        timings["total_ms"] = _elapsed_ms(start)
        result["trace"] = {
            "plan": plan.to_dict(),
            "candidates": [_chunk_ref(c) for c in candidates],
            # Ordre = celui des ids C1, C2... (chunks ecartes par le filtre exclus)
            "final_chunks": [_chunk_ref(c) for c in generation.kept_chunks],
            "dropped_chunks": [_chunk_ref(c) for c in generation.dropped_chunks],
            "raw_answer": generation.raw_answer,
            "context_ids": generation.context_ids,
            "timings_ms": timings,
            # Tokens de l'appel de generation (planification non comptee)
            "usage": generation.usage,
        }
    return result


def _elapsed_ms(since: float) -> int:
    return round((time.perf_counter() - since) * 1000)


def clear_memory(thread_id: str):
    """Efface l'historique d'UN thread specifique (pas tous les threads
    -- corrige clear_memory() qui effacait l'historique global avant)."""
    from src.generation.conversation_store import clear_thread
    clear_thread(thread_id)