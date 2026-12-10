"""
The three answer modes: each value of the API's mode reaches its own path,
the API's default stays the course mode, and the tutor has its own model role.
"""

import asyncio
import typing

import pytest
from fastapi.testclient import TestClient

import backend.main as main
from backend.schemas import ChatRequest, Mode
from src import config
from src.generation import conversation_store as store
from src.generation import llm_chain
from src.llm import client as llm_client
from src.llm.providers import ModelRef
from src.retrieval import query_processor
from tests.conftest import make_chunk

COURSE = make_chunk("sgf-40", "Un i-nœud regroupe les métadonnées d'un fichier.", source="SGF.pdf", page=40,
                    drive_id="sgf", section_title="Les i-nœuds")


@pytest.fixture
def calls(monkeypatch):
    seen = []

    async def ask(question, thread_id, scope=None, mode="rag", **options):
        seen.append(("documents", mode))
        return {"answer": "a", "sources": [], "message_ids": []}

    async def direct(question, thread_id, **options):
        seen.append(("direct", None))
        return {"answer": "b", "sources": [], "message_ids": []}

    monkeypatch.setattr(main, "ask_async", ask)
    monkeypatch.setattr(main, "ask_direct", direct)
    return seen


@pytest.mark.parametrize("mode, expected", [("rag", ("documents", "rag")), ("tutor", ("documents", "tutor")),
                                            ("direct", ("direct", None))])
def test_each_mode_reaches_its_own_path(calls, mode, expected):
    response = TestClient(main.app).post("/chat", json={"message": "Qu'est-ce qu'un i-nœud ?", "mode": mode})
    assert response.status_code == 200 and response.json()["mode"] == mode
    assert calls == [expected]


def test_every_mode_of_the_api_is_dispatched():
    assert set(typing.get_args(Mode)) == {"rag", "tutor", "direct"}


def test_the_api_default_stays_the_course_mode(calls):
    assert ChatRequest(message="x").mode == "rag"
    TestClient(main.app).post("/chat", json={"message": "x"})
    assert calls == [("documents", "rag")]


def test_an_unknown_mode_is_refused(calls):
    response = TestClient(main.app).post("/chat", json={"message": "x", "mode": "agent"})
    assert response.status_code == 422 and calls == []


def test_the_tutor_follows_the_answer_model_unless_it_has_its_own(monkeypatch):
    monkeypatch.setattr(config, "TUTOR_LLM", None)
    assert "tutor" in llm_client.USER_ROLES
    assert llm_client._legacy_model("tutor") == llm_client._legacy_model("rag")
    monkeypatch.setattr(config, "TUTOR_LLM", ModelRef("groq", "openai/gpt-oss-120b"))
    assert llm_client._legacy_model("tutor") == ModelRef("groq", "openai/gpt-oss-120b")


@pytest.fixture
def course(monkeypatch):
    monkeypatch.setattr(query_processor, "hybrid_search",
                        lambda query, k, use_sparse=True, drive_ids=None: [dict(COURSE)])
    monkeypatch.setattr(llm_chain, "rerank", lambda question, chunks, top_k: [{**c, "rerank_score": 5.0} for c in chunks])
    monkeypatch.setattr(llm_chain, "REFUSAL_THRESHOLD", -2.25)


def _generation_requests(fake_llm):
    """Requests that write an answer (the planner and the second chance ask for JSON)."""
    return [r for r in fake_llm.requests if "response_format" not in r]


def test_a_tutor_turn_is_planned_saved_as_tutor_and_answered_by_the_tutor_role(course, fake_llm, monkeypatch):
    roles = []
    chat = llm_client.chat

    async def spy(role, *args, **kwargs):
        roles.append(role)
        return await chat(role, *args, **kwargs)

    monkeypatch.setattr(llm_client, "chat", spy)
    fake_llm.reply({"standalone_question": "Qu'est-ce qu'un i-nœud ?", "language": "fr", "intent": "question"},
                   "Un i-nœud décrit un fichier [C1].")
    result = asyncio.run(llm_chain.ask_async("Qu'est-ce qu'un i-nœud ?", "t", mode="tutor"))
    # The planner runs from the first tutor message: it often is the exercise itself
    assert not result["refused"] and roles == ["planner", "tutor"]
    assert '"intent"' in fake_llm.requests[0]["messages"][-1]["content"]
    messages = store.get_messages("t")
    assert [m["mode"] for m in messages] == ["tutor", "tutor"]


def test_the_course_mode_reads_only_the_course_part_of_a_tutor_turn(course, fake_llm):
    store.append_message("t", "human", "Qu'est-ce qu'un i-nœud ?", mode="tutor")
    store.append_message("t", "ai", "Partie du cours [C1]. Explication générale.", mode="tutor",
                         course_text="Partie du cours [C1].")
    store.append_message("t", "human", "Et la capitale du Kenya ?", mode="tutor")
    store.append_message("t", "ai", "Explication générale seulement.", mode="tutor")
    fake_llm.reply({"standalone_question": "Que contient un i-nœud ?", "language": "fr"}, "Réponse [C1].")
    asyncio.run(llm_chain.ask_async("Que contient-il ?", "t"))
    answer = str(_generation_requests(fake_llm)[-1]["messages"])
    assert "Partie du cours [C1]." in answer and "Explication générale" not in answer
    assert "capitale du Kenya" not in answer          # a turn without course part is left out, question too


def test_the_tutor_generator_reads_tutor_turns_but_never_direct_ones(course, fake_llm):
    store.append_message("t", "human", "Question directe", mode="direct")
    store.append_message("t", "ai", "Réponse directe", mode="direct")
    store.append_message("t", "human", "Question tuteur", mode="tutor")
    store.append_message("t", "ai", "Réponse tuteur", mode="tutor", course_text="Réponse tuteur")
    fake_llm.reply({"standalone_question": "Qu'est-ce qu'un i-nœud ?", "language": "fr", "intent": "question"},
                   "Réponse [C1].")
    asyncio.run(llm_chain.ask_async("Qu'est-ce qu'un i-nœud ?", "t", mode="tutor"))
    answer = str(_generation_requests(fake_llm)[-1]["messages"])
    assert "Réponse tuteur" in answer and "Réponse directe" not in answer


def test_the_planner_reads_every_answer_mode_but_not_the_study_tools(course, fake_llm):
    store.append_message("t", "human", "Question directe", mode="direct")
    store.append_message("t", "ai", "Réponse directe", mode="direct")
    store.append_message("t", "human", "Fais un quiz", mode="study")
    store.append_message("t", "ai", "Quiz du cours", mode="study")
    fake_llm.reply({"standalone_question": "Qu'est-ce qu'un i-nœud ?", "language": "fr"}, "Réponse [C1].")
    asyncio.run(llm_chain.ask_async("Et ça ?", "t"))
    planner = fake_llm.requests[0]["messages"][-1]["content"]
    assert "Réponse directe" in planner and "Quiz du cours" not in planner
