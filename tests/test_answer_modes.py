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


SUPER = make_chunk("sgf-30", "Le super bloc décrit la partition.", source="SGF.pdf", page=30, drive_id="sgf",
                   section_title="Super bloc")
KENYA = make_chunk("geo-1", "Carte des pays.", source="Atlas.pdf", page=1, drive_id="geo", section_title="Atlas")
TWO_PARTS = {"standalone_question": "Qu'est-ce qu'un i-nœud et quelle est la capitale du Kenya ?", "language": "fr",
             "intent": "question", "sub_questions": ["Qu'est-ce qu'un i-nœud ?", "Quelle est la capitale du Kenya ?"]}


@pytest.fixture
def two_parts(monkeypatch):
    """The i-node part is in the course; the Kenya part only finds unrelated passages."""
    def search(query, k, use_sparse=True, drive_ids=None):
        return [dict(COURSE), dict(SUPER)] if "nœud" in query else [dict(KENYA)]

    def score(question, chunk):
        return 5.0 if "nœud" in question and chunk["metadata"]["chunk_uid"] == "sgf-40" else -4.0

    monkeypatch.setattr(query_processor, "hybrid_search", search)
    monkeypatch.setattr(llm_chain, "rerank", lambda question, chunks, top_k: sorted(
        ({**c, "rerank_score": score(question, c)} for c in chunks), key=lambda c: -c["rerank_score"])[:top_k])
    monkeypatch.setattr(llm_chain, "REFUSAL_THRESHOLD", -2.25)


def test_the_tutor_gate_drops_the_part_the_course_does_not_cover(two_parts, fake_llm):
    fake_llm.reply(TWO_PARTS, {"related": False, "question": ""}, "Un i-nœud décrit un fichier [C1].")
    question = "Qu'est-ce qu'un i-nœud et quelle est la capitale du Kenya ?"
    result = asyncio.run(llm_chain.ask_async(question, "t", mode="tutor", with_trace=True))

    assert not result["refused"]
    covered = {part["question"]: part["covered"] for part in result["parts"]}
    assert covered == {"Qu'est-ce qu'un i-nœud ?": True, "Quelle est la capitale du Kenya ?": False}
    # Only the uncovered part had a second chance; its passages left the context
    second = [part["second_chance"] for part in result["parts"]]
    assert second[0] is None and second[1]["related"] is False
    assert "Carte des pays" not in str(_generation_requests(fake_llm)[-1]["messages"])
    assert [c["chunk_uid"] for c in result["trace"]["final_chunks"]] == ["sgf-40", "sgf-30"]


def test_the_course_mode_keeps_every_part_in_the_context(two_parts, fake_llm):
    plan = {key: value for key, value in TWO_PARTS.items() if key != "intent"}
    fake_llm.reply(plan, "Un i-nœud décrit un fichier [C1].")
    result = asyncio.run(llm_chain.ask_async("Qu'est-ce qu'un i-nœud et quelle est la capitale du Kenya ?", "t",
                                             with_trace=True))
    assert not result["refused"] and result["parts"] is None
    assert "Carte des pays" in str(_generation_requests(fake_llm)[-1]["messages"])


def test_a_tutor_question_outside_the_course_gets_a_short_general_explanation(two_parts, fake_llm):
    fake_llm.reply({"standalone_question": "Quelle est la capitale du Kenya ?", "language": "fr", "intent": "question"},
                   {"related": False, "question": ""}, "Nairobi est la capitale du Kenya [C1].")
    result = asyncio.run(llm_chain.ask_async("Quelle est la capitale du Kenya ?", "t", mode="tutor"))
    assert not result["refused"] and result["policy"] == "off_course" and result["verdict"] == "not_in_course"
    assert result["segments"] == [{"kind": "general", "text": "Nairobi est la capitale du Kenya."}]
    assert result["sources"] == []
    request = _generation_requests(fake_llm)[-1]
    assert "<documents>" not in str(request["messages"]) and "does not cover" in request["messages"][0]["content"]
    stored = store.get_messages("t")[-1]
    assert stored["verdict"] == "not_in_course" and stored["policy"] == "off_course" and stored["mode"] == "tutor"


def test_a_tutor_answer_keeps_its_course_and_general_blocks(two_parts, fake_llm):
    fake_llm.reply(TWO_PARTS, {"related": False, "question": ""},
                   "<course>Un i-nœud décrit un fichier [C1].\nNOT_IN_COURSE</course>"
                   "<general>Nairobi est la capitale du Kenya.</general>")
    result = asyncio.run(llm_chain.ask_async("Qu'est-ce qu'un i-nœud et quelle est la capitale du Kenya ?", "t",
                                             mode="tutor"))
    assert result["policy"] == "partial" and result["verdict"] == "partial"
    kinds = [segment["kind"] for segment in result["segments"]]
    assert kinds == ["course", "general"]
    assert result["segments"][0]["text"].startswith("Un i-nœud décrit un fichier [SGF.pdf, Page 40].")
    assert "Ton cours ne couvre pas cette partie" in result["segments"][0]["text"]
    system = _generation_requests(fake_llm)[-1]["messages"][0]["content"]
    assert "- Quelle est la capitale du Kenya ?" in system and "NOT_IN_COURSE" in system
    # The course mode will read only the course block of this turn
    stored = store.get_messages("t")[-1]
    assert stored["segments"] == result["segments"] and stored["verdict"] == "partial"


def test_a_tutor_answer_fully_in_the_course(course, fake_llm):
    fake_llm.reply({"standalone_question": "Qu'est-ce qu'un i-nœud ?", "language": "fr", "intent": "question"},
                   "<course>Un i-nœud décrit un fichier [C1].</course><general>Comme une fiche de bibliothèque.</general>")
    result = asyncio.run(llm_chain.ask_async("Qu'est-ce qu'un i-nœud ?", "t", mode="tutor"))
    assert result["policy"] == "course" and result["verdict"] == "in_course"
    assert result["answer"] == "Un i-nœud décrit un fichier [SGF.pdf, Page 40].\n\nComme une fiche de bibliothèque."


@pytest.mark.parametrize("explain_anyway, policy, verdict, calls", [
    (False, "outside_selection", "not_in_selection", 0), (True, "off_course", "not_in_course", 1)])
def test_documents_chosen_for_the_conversation_are_a_contract(two_parts, fake_llm, explain_anyway, policy,
                                                              verdict, calls):
    from src.retrieval.scope import ResolvedScope
    scope = ResolvedScope(drive_ids=frozenset({"geo"}))
    fake_llm.reply({"standalone_question": "Quelle est la capitale du Kenya ?", "language": "fr", "intent": "question"},
                   {"related": False, "question": ""}, "Nairobi.")
    result = asyncio.run(llm_chain.ask_async("Quelle est la capitale du Kenya ?", "t", mode="tutor", scope=scope,
                                             explain_anyway=explain_anyway))
    assert result["policy"] == policy and result["verdict"] == verdict
    assert len(_generation_requests(fake_llm)) == calls
    assert result["refused"] is (policy == "outside_selection")


def test_an_empty_library_gets_a_general_answer_in_tutor_mode(monkeypatch, fake_llm):
    monkeypatch.setattr(query_processor, "hybrid_search", lambda query, k, use_sparse=True, drive_ids=None: [])
    fake_llm.reply({"standalone_question": "Qu'est-ce qu'un i-nœud ?", "language": "fr", "intent": "question"},
                   "Une structure qui décrit un fichier.")
    result = asyncio.run(llm_chain.ask_async("Qu'est-ce qu'un i-nœud ?", "t", mode="tutor"))
    assert result["policy"] == "no_documents" and result["verdict"] == "no_documents"
    assert "not added any course document" in _generation_requests(fake_llm)[-1]["messages"][0]["content"]


def test_a_streamed_tutor_answer_sends_its_blocks(course, fake_llm):
    events = []
    fake_llm.reply({"standalone_question": "Qu'est-ce qu'un i-nœud ?", "language": "fr", "intent": "question"},
                   "<course>Un i-nœud décrit un fichier [C1]. </course><general>Comme une fiche de bibliothèque. </general>")
    result = asyncio.run(llm_chain.ask_async("Qu'est-ce qu'un i-nœud ?", "t", mode="tutor", on_event=events.append))
    texts = [e for e in events if e["type"] == "text"]
    assert texts and all("segments" in e for e in texts)
    assert result["segments"][-1]["kind"] == "general"


def test_a_stopped_tutor_answer_saves_nothing(course, fake_llm):
    def stop(event):
        if event["type"] == "text":
            raise asyncio.CancelledError     # what the server does when the page closes
    fake_llm.reply({"standalone_question": "Qu'est-ce qu'un i-nœud ?", "language": "fr", "intent": "question"},
                   "<course>Un i-nœud décrit un fichier [C1]. Il garde ses adresses [C1]. </course>")
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(llm_chain.ask_async("Qu'est-ce qu'un i-nœud ?", "t", mode="tutor", on_event=stop))
    assert store.get_messages("t") == []
