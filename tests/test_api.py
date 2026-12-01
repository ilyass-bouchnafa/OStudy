"""
Tests de l'API FastAPI, sans Drive, Qdrant ni LLM (tout est remplace par
des faux). Le point central (TODO 1.6) : aucun travail bloquant ne doit
tourner sur la boucle d'evenements, sinon une requete lente gele toutes
les autres.
"""

import asyncio
import threading
import time

import httpx
import pytest
from fastapi.testclient import TestClient

import backend.main as main
from src.generation import llm_chain, llm_direct
from src.retrieval.query_planner import QueryPlan
from src.retrieval.query_processor import RetrievalResult
from src.ingestion import sync_manager
from tests.conftest import make_chunk


async def fake_call_llm(messages):
    return "Le filtre median supprime le bruit [C1].", None


async def forbidden_call_llm(messages):
    raise AssertionError("le LLM ne doit pas etre appele")


class FakeLLM:
    """N'implemente que ainvoke : un appel synchrone invoke() ferait echouer le test."""

    def __init__(self, *args, **kwargs):
        pass

    async def ainvoke(self, messages):
        class Response:
            content = "Le filtre median supprime le bruit [C1]."
        return Response()


@pytest.fixture
def fake_rag(monkeypatch):
    """Pipeline RAG reel (ask_async) avec retrieval, reranker, LLM et historique factices."""
    calls = {"rerank_thread": None}

    async def fake_retrieve(question, k, **options):
        return RetrievalResult([make_chunk("u1", "Le filtre median...", source="TI.pdf", page=12)], QueryPlan(question))

    def slow_rerank(question, chunks, top_k):
        calls["rerank_thread"] = threading.get_ident()
        time.sleep(1.5)  # cross-encoder lent sur CPU
        return chunks

    monkeypatch.setattr(llm_chain, "advanced_retrieve_async", fake_retrieve)
    monkeypatch.setattr(llm_chain, "rerank", slow_rerank)
    monkeypatch.setattr(llm_chain, "call_llm", fake_call_llm)
    monkeypatch.setattr(llm_chain, "get_history", lambda thread_id: [])
    monkeypatch.setattr(llm_chain, "append_message", lambda *args: None)
    monkeypatch.setattr(main.file_registry, "count_indexed", lambda: 0)
    return calls


def test_health_answers_while_a_chat_is_reranking(fake_rag):
    async def scenario():
        transport = httpx.ASGITransport(app=main.app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
            start = time.perf_counter()
            chat = asyncio.create_task(client.post("/chat", json={"message": "filtre median ?", "thread_id": "t"}))
            # Mesure depuis le lancement de /chat : si le reranking (1,5 s)
            # bloque la boucle, ce sleep lui-meme ne reprend qu'apres lui.
            await asyncio.sleep(0.3)
            health = await client.get("/health")
            health_done = time.perf_counter() - start
            chat_response = await chat
        return health, health_done, chat_response

    health, health_done, chat_response = asyncio.run(scenario())

    assert health.status_code == 200
    assert health_done < 1.0, f"/health servi a {health_done:.2f}s : boucle d'evenements bloquee par le reranking"
    assert chat_response.status_code == 200
    assert chat_response.json()["answer"] == "Le filtre median supprime le bruit [TI.pdf, Page 12]."


def test_rerank_runs_outside_the_event_loop_thread(fake_rag):
    asyncio.run(llm_chain.ask_async("question", thread_id="t"))
    assert fake_rag["rerank_thread"] != threading.get_ident()


def test_empty_index_returns_a_complete_result_without_calling_the_llm(fake_rag, monkeypatch):
    async def no_candidates(question, k, **options):
        return RetrievalResult([], QueryPlan(question))

    monkeypatch.setattr(llm_chain, "advanced_retrieve_async", no_candidates)
    monkeypatch.setattr(llm_chain, "call_llm", forbidden_call_llm)

    result = asyncio.run(llm_chain.ask_async("question", thread_id="t"))

    assert set(result) == {"answer", "answer_for_eval", "sources", "raw_contexts", "dominant_doc_language",
                           "refused_by_gate", "unsourced"}
    assert result["sources"] == [] and result["raw_contexts"] == []


def test_direct_mode_uses_the_async_llm_call(monkeypatch):
    monkeypatch.setattr(llm_direct, "ChatGroq", FakeLLM)
    monkeypatch.setattr(llm_direct, "get_history", lambda *args, **kwargs: [])
    monkeypatch.setattr(llm_direct, "append_message", lambda *args: None)

    response = TestClient(main.app).post("/chat", json={"message": "bonjour", "mode": "direct"})

    assert response.status_code == 200
    assert response.json()["mode"] == "direct"


def test_sync_runs_in_background_and_reports_progress(monkeypatch):
    release = threading.Event()

    def slow_sync(force_all):
        release.wait(5)
        return {"new": 2, "updated": 0, "skipped": 0, "deleted": 0, "errors": [], "already_running": False}

    monkeypatch.setattr(sync_manager, "_run_sync", slow_sync)
    client = TestClient(main.app)

    first = client.post("/sync")
    assert first.status_code == 202
    assert first.json() == {"started": True, "already_running": False}

    assert client.post("/sync").json() == {"started": False, "already_running": True}
    assert client.get("/sync/status").json()["syncing"] is True

    release.set()
    for _ in range(50):
        status = client.get("/sync/status").json()
        if not status["syncing"]:
            break
        time.sleep(0.05)
    assert status["syncing"] is False
    assert status["last_result"]["new"] == 2


def test_trace_exposes_ranked_candidates_final_chunks_and_timings(fake_rag):
    result = asyncio.run(llm_chain.ask_async("question", thread_id="t", with_trace=True))

    trace = result["trace"]
    assert [c["chunk_uid"] for c in trace["candidates"]] == ["u1"]
    assert trace["final_chunks"][0]["page"] == 12
    assert trace["raw_answer"] == "Le filtre median supprime le bruit [C1]."
    assert trace["context_ids"] == ["C1"]
    assert {"retrieval_ms", "rerank_ms", "generation_ms", "total_ms"} <= set(trace["timings_ms"])
    assert "trace" not in asyncio.run(llm_chain.ask_async("question", thread_id="t"))


def test_expansion_can_be_disabled_without_any_llm_call(monkeypatch):
    from src.retrieval import query_processor

    searched = []
    from src.retrieval import query_planner

    monkeypatch.setattr(query_planner, "_get_client", None)  # tout appel LLM leverait TypeError
    monkeypatch.setattr(query_processor, "hybrid_search",
                        lambda query, k, use_sparse=True: searched.append(query) or [make_chunk("u1")])

    result = asyncio.run(query_processor.advanced_retrieve_async("q", k=5, use_multi_query=False, use_hyde=False))

    assert searched == ["q"]
    assert [c["metadata"]["chunk_uid"] for c in result.chunks] == ["u1"]
    assert result.plan.llm_called is False


@pytest.fixture
def scored_rag(fake_rag, monkeypatch):
    """Reranker factice qui attribue un score donne au meilleur passage."""
    def install(score, language=None):
        async def retrieve(question, k, **options):
            return RetrievalResult([make_chunk("u1", "Le filtre median...", source="TI.pdf", page=12)],
                                   QueryPlan(question, language=language))

        def rerank(question, chunks, top_k):
            for chunk in chunks:
                chunk["rerank_score"] = score
            return chunks

        monkeypatch.setattr(llm_chain, "advanced_retrieve_async", retrieve)
        monkeypatch.setattr(llm_chain, "rerank", rerank)
    return install


def test_low_rerank_score_is_refused_by_code_without_calling_the_llm(scored_rag, monkeypatch):
    scored_rag(score=-6.0, language="en")
    monkeypatch.setattr(llm_chain, "REFUSAL_THRESHOLD", -3.0)
    monkeypatch.setattr(llm_chain, "call_llm", forbidden_call_llm)

    result = asyncio.run(llm_chain.ask_async("What is BGP?", thread_id="t", with_trace=True))

    assert result["refused_by_gate"] is True
    assert result["answer"] == "I cannot find this information in your documents."
    assert result["sources"] == [] and result["trace"]["raw_answer"] is None


def test_score_above_threshold_goes_to_the_llm(scored_rag, monkeypatch):
    scored_rag(score=2.0)
    monkeypatch.setattr(llm_chain, "REFUSAL_THRESHOLD", -3.0)
    result = asyncio.run(llm_chain.ask_async("Le filtre median ?", thread_id="t"))
    assert result["refused_by_gate"] is False
    assert "[TI.pdf, Page 12]" in result["answer"]


def test_gate_is_off_without_a_threshold(scored_rag, monkeypatch):
    scored_rag(score=-20.0)
    monkeypatch.setattr(llm_chain, "REFUSAL_THRESHOLD", None)
    assert asyncio.run(llm_chain.ask_async("q", thread_id="t"))["refused_by_gate"] is False


def test_refusal_messages_default_to_french():
    assert llm_chain.refusal_message(None) == llm_chain.REFUSAL_MESSAGES["fr"]
    assert llm_chain.refusal_message("EN") == llm_chain.REFUSAL_MESSAGES["en"]
    assert llm_chain.refusal_message("de") == llm_chain.REFUSAL_MESSAGES["fr"]
