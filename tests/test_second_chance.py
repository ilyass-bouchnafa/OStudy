"""
Second chance before a refusal (src/retrieval/second_chance.py) and nearby
topics shown with a close refusal (llm_chain.near_topics).
"""

import asyncio

import pytest
from fastapi.testclient import TestClient

import backend.main as main
from src.generation import conversation_store as store
from src.generation import llm_chain
from src.retrieval import second_chance
from src.retrieval.query_processor import RetrievalResult
from src.retrieval.query_planner import QueryPlan
from tests.conftest import make_chunk

COURSE = make_chunk("c1", "Stratégies d'exploration non informées : exploration en largeur d'abord...",
                    source="IA_Exploration.pdf", page=18, drive_id="ia1",
                    section_title="Stratégies d'exploration non informées")
OTHER = make_chunk("c2", "Agents de résolution de problèmes", source="IA_Exploration.pdf", page=5, drive_id="ia1",
                   section_title="Agents de résolution de problèmes")


@pytest.fixture
def pipeline(monkeypatch, fake_llm):
    """The reranker only links the passage to the course's own words ("exploration")."""
    searched = []

    async def retrieve(question, k, drive_ids=None, **options):
        searched.append((question, drive_ids))
        return RetrievalResult(chunks=[dict(COURSE), dict(OTHER)],
                               plan=QueryPlan(standalone_question=question, language="fr"))

    def rerank(question, chunks, top_k):
        good = "exploration" in question.lower()
        return [{**c, "rerank_score": (4.8 if good else -3.0) if c is chunks[0] else -3.5} for c in chunks][:top_k]

    monkeypatch.setattr(llm_chain, "advanced_retrieve_async", retrieve)
    monkeypatch.setattr(llm_chain, "rerank", rerank)
    monkeypatch.setattr(llm_chain, "REFUSAL_THRESHOLD", -2.25)
    return searched


def test_a_question_in_other_words_is_answered_after_a_second_chance(pipeline, fake_llm):
    fake_llm.reply({"related": True, "question": "Quelles sont les stratégies d'exploration étudiées ?"},
                   "La recherche en largeur d'abord [C1].")
    result = asyncio.run(llm_chain.ask_async("c'est quoi les algorithmes de parcours ?", "t", with_trace=True))

    assert not result["refused"] and result["sources"][0]["page"] == 18
    assert pipeline[1][0] == "Quelles sont les stratégies d'exploration étudiées ?"
    # The rewrite only finds passages: the answer is written for the user's own question
    assert "c'est quoi les algorithmes de parcours ?" in fake_llm.prompts[-1]
    assert "Stratégies d'exploration" in fake_llm.prompts[0]          # excerpts given to the rewrite
    attempt = result["trace"]["second_chance"]
    assert attempt["used"] and attempt["best_score"] == 4.8


def test_unrelated_passages_keep_the_refusal_without_a_new_search(pipeline, fake_llm):
    fake_llm.reply({"related": False, "question": ""})
    result = asyncio.run(llm_chain.ask_async("Quelle est la capitale du Kenya ?", "t", with_trace=True))
    assert result["refused_by_gate"] and len(pipeline) == 1
    assert result["trace"]["second_chance"] == {"question": None, "related": False, "error": None,
                                                "best_score": None, "used": False}


def test_a_rewrite_that_still_fails_the_gate_is_refused(pipeline, fake_llm):
    fake_llm.reply({"related": True, "question": "Quels algorithmes de parcours de graphes ?"})
    result = asyncio.run(llm_chain.ask_async("les algorithmes de parcours ?", "t", with_trace=True))
    assert result["refused_by_gate"] and len(pipeline) == 2
    assert result["trace"]["second_chance"]["used"] is False
    assert result["trace"]["second_chance"]["best_score"] == -3.0


def test_a_failed_rewrite_keeps_the_refusal(pipeline, fake_llm):
    fake_llm.reply(RuntimeError("network down"))
    result = asyncio.run(llm_chain.ask_async("les algorithmes de parcours ?", "t", with_trace=True))
    assert result["refused_by_gate"] and "network down" in result["trace"]["second_chance"]["error"]


def test_no_second_chance_when_the_gate_lets_it_through_or_when_disabled(pipeline, fake_llm):
    fake_llm.reply("Réponse [C1].")
    asyncio.run(llm_chain.ask_async("les stratégies d'exploration ?", "t"))
    assert len(fake_llm.requests) == 1                                  # generation only
    fake_llm.requests.clear()
    result = asyncio.run(llm_chain.ask_async("les algorithmes de parcours ?", "t", use_second_chance=False))
    assert result["refused_by_gate"] and fake_llm.requests == []


def test_the_second_chance_searches_the_same_documents(pipeline, fake_llm):
    from src.retrieval.scope import ResolvedScope
    fake_llm.reply({"related": True, "question": "stratégies d'exploration ?"}, "Réponse [C1].")
    scope = ResolvedScope(items=[{"type": "file", "id": "ia1", "name": "IA", "status": "ready", "file_count": 1}],
                          drive_ids=frozenset({"ia1"}), notice=None)
    asyncio.run(llm_chain.ask_async("les algorithmes de parcours ?", "t", scope=scope))
    assert [d for _, d in pipeline] == [frozenset({"ia1"})] * 2


def test_an_unchanged_rewrite_is_not_searched_again(monkeypatch, fake_llm):
    fake_llm.reply({"related": True, "question": "Les algorithmes de parcours ?"})
    attempt = asyncio.run(second_chance.reformulate("les algorithmes de parcours", [COURSE]))
    assert attempt.question is None and attempt.related


# ─── Nearby topics after a close refusal ─────────────────

def test_passages_judged_unrelated_are_not_shown(pipeline, fake_llm):
    fake_llm.reply({"related": False})
    assert asyncio.run(llm_chain.ask_async("Quelle est la capitale du Kenya ?", "t"))["suggestions"] == []


def test_a_close_refusal_shows_the_closest_passages_and_keeps_them(pipeline, fake_llm):
    fake_llm.reply({"related": True, "question": "Quels algorithmes de parcours de graphes ?"})
    result = asyncio.run(llm_chain.ask_async("les algorithmes de parcours ?", "t"))
    titles = [s["title"] for s in result["suggestions"]]
    assert titles == ["Stratégies d'exploration non informées", "Agents de résolution de problèmes"]
    assert result["suggestions"][0]["page"] == 18 and result["suggestions"][0]["drive_id"] == "ia1"
    assert store.get_messages("t")[1]["suggestions"] == result["suggestions"]


def test_far_from_the_threshold_no_passage_is_shown(monkeypatch):
    monkeypatch.setattr(llm_chain, "REFUSAL_THRESHOLD", -2.25)
    far = [{**COURSE, "rerank_score": -4.0}]
    close = [{**COURSE, "rerank_score": -3.0}, {**COURSE, "rerank_score": -3.1}, {**OTHER, "rerank_score": -3.2}]
    assert llm_chain.near_topics(far) == []
    assert [t["title"] for t in llm_chain.near_topics(close)] == [COURSE["metadata"]["section_title"],
                                                                OTHER["metadata"]["section_title"]]


def test_a_passage_without_section_title_is_named_by_its_slide_title_or_file():
    def topic(text):
        return llm_chain._heading(make_chunk("u", text, source="Cours_Reseaux.pdf"))
    assert topic("Mémoire virtuelle et pagination\nLa mémoire...") == "Mémoire virtuelle et pagination"
    assert topic("9\nJe veux calculer a+b") == "Cours_Reseaux"
    assert topic(". Le Scheduler détermine quelles tâches") == "Cours_Reseaux"
    assert topic("données.\n2 VRAI Si les droits") == "Cours_Reseaux"


def test_suggestions_come_back_with_the_history(pipeline, fake_llm):
    fake_llm.reply(RuntimeError("planner unavailable"))
    client = TestClient(main.app)
    body = client.post("/chat", json={"message": "les algorithmes de parcours ?", "thread_id": "t9"}).json()
    assert body["refused"] and len(body["suggestions"]) == 2 and "text" not in body["suggestions"][0]
    history = client.get("/history/t9").json()
    assert history[1]["suggestions"][0]["title"] == "Stratégies d'exploration non informées"
