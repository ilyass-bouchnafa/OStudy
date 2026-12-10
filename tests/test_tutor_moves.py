"""
Pedagogical moves of the tutor: the hint ladder (never the solution before
an attempt), the student's answer checked, the quick-reply buttons that take
up the last answer and its passages again.
"""

import asyncio
import itertools
import random

import pytest
from fastapi.testclient import TestClient

import backend.main as main
from src.generation import conversation_store as store
from src.generation import llm_chain, tutor
from src.generation.tutor import CHECK, HINT, REPHRASE, SOLUTION_RUNG, plan_move
from src.retrieval import query_processor
from tests.conftest import make_chunk

COURSE = make_chunk("crypto-12", "Le chiffre de César décale chaque lettre de d positions.", source="Crypto.pdf",
                    page=12, drive_id="crypto", section_title="César")


# ─── Transitions of the ladder (no model call) ──────────────────────────

def test_an_exercise_starts_at_the_first_rung_awaiting_an_answer():
    policy, state = plan_move(None, intent="exercise", question="Code OUI avec d=10.", language="fr")
    assert policy == HINT
    assert (state.rung, state.attempts, state.awaiting_answer, state.exercise) == (1, 0, True, "Code OUI avec d=10.")
    assert state.active and state.language == "fr"


def test_next_hint_climbs_one_rung_and_never_reaches_the_solution_without_an_attempt():
    _, state = plan_move(None, intent="exercise", question="Ex")
    rungs = []
    for _ in range(6):
        previous = state
        _, state = plan_move(previous, intent=None, move="next_hint")
        rungs.append(state.rung)
    assert rungs == [2, 3, 4, 4, 4, 4]
    assert tutor.solution_locked(previous, state)
    # An attempt, then one more hint: the solution
    _, state = plan_move(state, intent="answer", question="XYS")
    state = tutor.after_check(state, "not_yet")
    assert state.attempts == 1 and state.awaiting_answer and state.rung == 4
    _, solution = plan_move(state, intent=None, move="next_hint")
    assert solution.rung == SOLUTION_RUNG and not tutor.solution_locked(state, solution)


def test_asking_for_help_during_an_exercise_climbs_like_the_button():
    _, state = plan_move(None, intent="exercise", question="Ex")
    policy, helped = plan_move(state, intent="help", question="je bloque")
    assert policy == HINT and helped.rung == 2 and helped.exercise_id == state.exercise_id


def test_a_new_exercise_starts_again_at_the_first_rung():
    _, first = plan_move(None, intent="exercise", question="Ex 1")
    _, first = plan_move(first, intent=None, move="next_hint")
    policy, second = plan_move(first, intent="exercise", question="Ex 2")
    assert policy == HINT and second.rung == 1 and second.exercise_id != first.exercise_id
    assert second.exercise == "Ex 2" and second.attempts == 0


def test_an_answer_is_checked_and_a_correct_one_ends_the_exercise():
    _, state = plan_move(None, intent="exercise", question="Ex")
    policy, checked = plan_move(state, intent="answer", question="YES")
    assert policy == CHECK and checked.attempts == 1 and checked.rung == state.rung
    solved = tutor.after_check(checked, "correct")
    assert solved.solved and not solved.awaiting_answer and not solved.active
    # Nothing left to hint at: the button takes up the last answer instead
    assert plan_move(solved, intent=None, move="next_hint")[0] == REPHRASE


def test_an_answer_without_an_exercise_in_progress_is_checked_as_a_first_attempt():
    policy, state = plan_move(None, intent="answer", question="Une file FIFO.")
    assert policy == CHECK and state.attempts == 1 and state.active


def test_simpler_and_example_keep_the_exercise_in_progress():
    _, state = plan_move(None, intent="exercise", question="Ex")
    for move in ("simpler", "example"):
        policy, kept = plan_move(state, intent=None, move=move)
        assert policy == REPHRASE and (kept.exercise_id, kept.rung) == (state.exercise_id, state.rung)


def test_an_ordinary_question_is_not_a_move():
    _, state = plan_move(None, intent="exercise", question="Ex")
    for intent in ("question", "in_course", "memory", None):
        assert plan_move(state, intent=intent, question="Q") == (None, None)


def test_no_sequence_of_messages_gives_the_solution_before_an_attempt():
    steps = [("exercise", None), ("help", None), (None, "next_hint"), (None, "simpler"), ("question", None),
             ("answer", None)]
    rng = random.Random(7)
    for _ in range(300):
        state = None
        for intent, move in (rng.choice(steps) for _ in range(12)):
            policy, new = plan_move(state, intent=intent, move=move, question="x")
            if policy == CHECK:
                new = tutor.after_check(new, rng.choice(["correct", "not_yet", None]))
            if new is not None and new.exercise_id:
                assert new.rung < SOLUTION_RUNG or new.attempts >= 1
            state = new if policy else state


# ─── The model's output for a move ──────────────────────────

@pytest.mark.parametrize("raw, result", [
    ("RESULT: correct\n<course>Oui [C1].</course>", "correct"),
    ("**RESULT:** not_yet\nPresque.", "not_yet"),
    ("result = incorrect\nNon.", "not_yet"),
    ("RESULT: not yet\nNon.", "not_yet"),
    ("<course>Sans ligne RESULT.</course>", None),
])
def test_the_result_line_is_read_then_removed(raw, result):
    body, found = tutor.read_result(raw)
    assert found == result and "RESULT" not in body.upper().replace("SANS LIGNE RESULT", "")


def test_a_result_line_still_being_written_shows_nothing():
    assert tutor.read_result("RESU", streaming=True) == ("", None)
    assert tutor.read_result("Bien", streaming=True) == ("Bien", None)


ID_TO_CHUNK = {"C1": COURSE}


def test_a_short_question_to_the_student_stays_apart_from_the_explanation():
    raw = "<general>Pense au décalage.</general><ask>Quelle lettre obtiens-tu pour O [C1] ?</ask>"
    assert tutor.classify(raw, ID_TO_CHUNK) == [("general", "Pense au décalage."),
                                                ("ask", "Quelle lettre obtiens-tu pour O ?")]


@pytest.mark.parametrize("ask", [
    "Le décalage de O par 10 donne Y, de U donne E, de I donne S : la réponse est YES.",   # no question
    "Est-ce que " + "tu vois bien que " * 12 + "?",                                         # too long
])
def test_an_ask_block_that_is_not_a_short_question_is_shown_as_general(ask):
    assert tutor.classify(f"<ask>{ask}</ask>", ID_TO_CHUNK)[0][0] == "general"


# ─── Through the pipeline (fake model, fake search) ──────────────────────────

@pytest.fixture
def course(monkeypatch):
    searched = []

    def search(query, k, use_sparse=True, drive_ids=None):
        searched.append(query)
        return [dict(COURSE)]

    monkeypatch.setattr(query_processor, "hybrid_search", search)
    monkeypatch.setattr(llm_chain, "rerank", lambda question, chunks, top_k: [{**c, "rerank_score": 5.0} for c in chunks])
    monkeypatch.setattr(llm_chain, "REFUSAL_THRESHOLD", -2.25)
    stored = {COURSE["metadata"]["chunk_uid"]: COURSE}
    monkeypatch.setattr(llm_chain, "reread_passages",
                        lambda context, drive_ids: [stored[c["chunk_uid"]] for c in context
                                                    if c["chunk_uid"] in stored
                                                    and (drive_ids is None or "crypto" in drive_ids)])
    return {"searched": searched, "stored": stored}


def _plan(intent):
    return {"standalone_question": "Code le mot OUI avec un décalage d=10.", "language": "fr", "intent": intent}


def _move_requests(fake_llm):
    return [r for r in fake_llm.requests if "response_format" not in r]


def say(fake_llm, *replies):
    """The next replies of the fake model (it picks a reply by the number of requests made so far)."""
    fake_llm.reply(*(["(already answered)"] * len(fake_llm.requests)), *replies)


def test_an_exercise_gets_the_first_rung_with_no_verdict_and_its_state_saved(course, fake_llm):
    say(fake_llm, _plan("exercise"), "<general>Il faut décaler chaque lettre.</general><ask>Qu'as-tu déjà essayé ?</ask>")
    result = asyncio.run(llm_chain.ask_async("Code le mot OUI avec d=10.", "t", mode="tutor"))

    assert result["policy"] == "hint" and result["verdict"] is None
    assert result["segments"] == [{"kind": "general", "text": "Il faut décaler chaque lettre."},
                                  {"kind": "ask", "text": "Qu'as-tu déjà essayé ?"}]
    assert result["tutor_state"]["rung"] == 1 and result["tutor_state"]["awaiting_answer"]
    system = _move_requests(fake_llm)[0]["messages"][0]["content"]
    assert "No method, no step, no result" in system
    assert store.get_messages("t")[-1]["tutor_state"]["exercise"] == "Code le mot OUI avec un décalage d=10."


def test_the_next_hint_button_reuses_the_passages_without_planning_or_searching(course, fake_llm):
    say(fake_llm, _plan("exercise"), "<course>César décale de d [C1].</course><ask>Et pour O ?</ask>")
    asyncio.run(llm_chain.ask_async("Code le mot OUI avec d=10.", "t", mode="tutor"))
    searches = len(course["searched"])
    say(fake_llm, "<course>On décale O de 10 lettres [C1].</course><ask>Quelle lettre obtiens-tu ?</ask>")
    result = asyncio.run(llm_chain.ask_async("Indice suivant", "t", mode="tutor", move="next_hint"))

    assert result["tutor_state"]["rung"] == 2 and result["sources"][0]["page"] == 12
    assert len(course["searched"]) == searches                       # no new search
    request = _move_requests(fake_llm)[-1]
    assert "response_format" not in request and "Le chiffre de César" in request["messages"][-1]["content"]
    assert "first step of the method" not in request["messages"][0]["content"]
    assert "hint about the notion" in request["messages"][0]["content"]


def test_passages_gone_or_out_of_the_scope_are_searched_again(course, fake_llm):
    say(fake_llm, _plan("question"), "<course>César décale [C1].</course>")
    asyncio.run(llm_chain.ask_async("C'est quoi César ?", "t", mode="tutor"))
    course["stored"].clear()                                             # the file was removed then re-indexed
    searches = len(course["searched"])
    say(fake_llm, {"standalone_question": "C'est quoi César ?", "language": "fr"},
                   "<course>Plus simple : on décale [C1].</course>")
    result = asyncio.run(llm_chain.ask_async("Plus simple", "t", mode="tutor", move="simpler"))
    assert result["policy"] == "rephrase" and len(course["searched"]) > searches
    assert result["segments"][0]["kind"] == "course"


def test_the_solution_waits_for_an_attempt_then_comes_after_one(course, fake_llm):
    say(fake_llm, _plan("exercise"), "<ask>Qu'as-tu essayé ?</ask>")
    asyncio.run(llm_chain.ask_async("Code le mot OUI avec d=10.", "t", mode="tutor"))
    for _ in range(4):
        say(fake_llm, "<ask>Essaie ?</ask>")
        result = asyncio.run(llm_chain.ask_async("Indice suivant", "t", mode="tutor", move="next_hint"))
    assert result["tutor_state"]["rung"] == 4
    assert "has not tried yet" in _move_requests(fake_llm)[-1]["messages"][0]["content"]

    say(fake_llm, {**_plan("answer"), "standalone_question": "YES"},
                   "RESULT: not_yet\n<general>O devient Y, c'est juste.</general><ask>Et U ?</ask>")
    checked = asyncio.run(llm_chain.ask_async("YES", "t", mode="tutor"))
    assert checked["policy"] == "check" and checked["tutor_state"]["attempts"] == 1
    assert "RESULT" not in checked["answer"]

    say(fake_llm, "<general>Solution complète.</general><ask>As-tu compris ?</ask>")
    solution = asyncio.run(llm_chain.ask_async("Indice suivant", "t", mode="tutor", move="next_hint"))
    assert solution["tutor_state"]["rung"] == SOLUTION_RUNG
    assert "full solution" in _move_requests(fake_llm)[-1]["messages"][0]["content"]


def test_a_correct_answer_solves_the_exercise(course, fake_llm):
    say(fake_llm, _plan("exercise"), "<ask>Qu'as-tu essayé ?</ask>")
    asyncio.run(llm_chain.ask_async("Code le mot OUI avec d=10.", "t", mode="tutor"))
    say(fake_llm, {**_plan("answer"), "standalone_question": "YES"}, "RESULT: correct\n<general>Bravo.</general>")
    result = asyncio.run(llm_chain.ask_async("YES", "t", mode="tutor"))
    assert result["tutor_state"]["solved"] and not result["tutor_state"]["awaiting_answer"]
    assert result["verdict"] is None and result["answer"] == "Bravo."


def test_an_exercise_does_not_carry_over_a_course_answer(course, fake_llm):
    say(fake_llm, _plan("exercise"), "<ask>Qu'as-tu essayé ?</ask>")
    asyncio.run(llm_chain.ask_async("Code le mot OUI avec d=10.", "t", mode="tutor"))
    say(fake_llm, {"standalone_question": "César ?", "language": "fr"}, "César décale [C1].")
    asyncio.run(llm_chain.ask_async("César ?", "t"))                      # a course-mode answer in between
    assert store.last_tutor_turn("t") is None


def test_an_ordinary_tutor_answer_keeps_the_language_for_the_buttons(course, fake_llm):
    say(fake_llm, {**_plan("question"), "language": "es"}, "<course>César [C1].</course>")
    result = asyncio.run(llm_chain.ask_async("¿Qué es César?", "t", mode="tutor"))
    assert result["verdict"] == "in_course" and result["tutor_state"]["language"] == "es"
    assert not result["tutor_state"]["exercise_id"]
    say(fake_llm, "<course>Más simple [C1].</course>")
    asyncio.run(llm_chain.ask_async("Más simple", "t", mode="tutor", move="simpler"))
    assert "Reply in Spanish" in _move_requests(fake_llm)[-1]["messages"][0]["content"]


def test_the_api_passes_the_button_and_returns_the_state(monkeypatch):
    seen = {}

    async def ask(question, thread_id, scope=None, mode="rag", **options):
        seen.update(options, question=question)
        return {"answer": "a", "sources": [], "message_ids": [], "policy": "hint",
                "tutor_state": {"exercise_id": "e1", "rung": 2, "awaiting_answer": True}}

    monkeypatch.setattr(main, "ask_async", ask)
    body = TestClient(main.app).post("/chat", json={"message": "Indice suivant", "mode": "tutor",
                                                    "move": "next_hint"}).json()
    assert seen["move"] == "next_hint" and body["tutor_state"]["rung"] == 2 and body["policy"] == "hint"
    assert TestClient(main.app).post("/chat", json={"message": "x", "mode": "tutor", "move": "solve"}).status_code == 422


def test_the_history_gives_back_the_state_of_each_tutor_answer(course, fake_llm):
    say(fake_llm, _plan("exercise"), "<ask>Qu'as-tu essayé ?</ask>")
    asyncio.run(llm_chain.ask_async("Code le mot OUI avec d=10.", "t", mode="tutor"))
    history = TestClient(main.app).get("/history/t").json()
    assert history[-1]["tutor_state"]["rung"] == 1 and history[-1]["policy"] == "hint"
    assert history[-1]["segments"] == [{"kind": "ask", "text": "Qu'as-tu essayé ?"}]


def test_every_pair_of_moves_is_handled(course, fake_llm):
    for first, second in itertools.product(tutor.MOVES, repeat=2):
        thread = f"t-{first}-{second}"
        say(fake_llm, _plan("question"), "<course>César [C1].</course>")
        asyncio.run(llm_chain.ask_async("César ?", thread, mode="tutor"))
        for move in (first, second):
            say(fake_llm, "<course>Encore [C1].</course><ask>D'accord ?</ask>")
            result = asyncio.run(llm_chain.ask_async(move, thread, mode="tutor", move=move))
            assert result["policy"] in ("hint", "rephrase") and result["verdict"] is None


def test_passages_are_read_again_from_qdrant_by_uid_within_the_scope(monkeypatch):
    from qdrant_client import QdrantClient

    from src.retrieval import qdrant_store
    dim = 8
    monkeypatch.setattr(qdrant_store, "_client", QdrantClient(":memory:"))
    monkeypatch.setattr(qdrant_store, "_collection_ready", False)
    monkeypatch.setattr(qdrant_store, "embedding_dimension", lambda: dim)
    vector = [1.0] + [0.0] * (dim - 1)
    monkeypatch.setattr(qdrant_store, "embed_texts", lambda texts: [vector] * len(texts))
    qdrant_store.index_chunks([make_chunk("a-1", "Passage A", drive_id="a"), make_chunk("b-1", "Passage B", drive_id="b")])

    found = qdrant_store.get_chunks_by_uid(["b-1", "gone", "a-1"])
    assert [c["text"] for c in found] == ["Passage B", "Passage A"]            # the order given, the missing one left out
    assert [c["text"] for c in qdrant_store.get_chunks_by_uid(["a-1", "b-1"], drive_ids={"b"})] == ["Passage B"]
    assert qdrant_store.get_chunks_by_uid([]) == []


# ─── Is this in my course? ──────────────────────────

def test_a_lookup_says_yes_with_the_pages_the_model_points_to_never_an_explanation(course, fake_llm):
    say(fake_llm, {**_plan("in_course"), "standalone_question": "Le chiffre de César est-il dans mon cours ?"},
        {"covered": True, "ids": ["C1", "C9", "[c1]"]})
    result = asyncio.run(llm_chain.ask_async("César, c'est dans mon cours ?", "t", mode="tutor"))
    assert result["policy"] == "lookup" and result["verdict"] == "in_course"
    assert result["answer"] == "Oui, c'est dans ton cours : [Crypto.pdf, Page 12]"
    assert [s["page"] for s in result["sources"]] == [12]
    lookup = fake_llm.requests[-1]
    assert lookup.get("response_format") == {"type": "json_object"} and "César" in lookup["messages"][-1]["content"]


def test_a_lookup_the_model_says_no_to_answers_no(course, fake_llm):
    say(fake_llm, _plan("question"), {"covered": False, "ids": ["C1"]})
    result = asyncio.run(llm_chain.ask_async("Est-ce dans mon cours ?", "t", mode="tutor", in_course=True))
    assert result["verdict"] == "not_in_course" and result["sources"] == []
    assert result["answer"] == "Non, ton cours ne couvre pas cette question."


def test_a_lookup_below_the_gate_answers_no_without_asking_the_model(course, fake_llm, monkeypatch):
    monkeypatch.setattr(llm_chain, "rerank", lambda question, chunks, top_k: [{**c, "rerank_score": -9.0} for c in chunks])
    say(fake_llm, {**_plan("in_course"), "language": "es"})
    result = asyncio.run(llm_chain.ask_async("¿Está en mi curso?", "t", mode="tutor", use_second_chance=False))
    assert result["verdict"] == "not_in_course" and result["answer"] == "No, tu curso no cubre esta pregunta."
    assert len(fake_llm.requests) == 1                                   # the planner only


def test_a_lookup_in_an_empty_library_says_there_is_no_course(fake_llm, monkeypatch):
    monkeypatch.setattr(query_processor, "hybrid_search", lambda query, k, use_sparse=True, drive_ids=None: [])
    say(fake_llm, {**_plan("in_course"), "language": "en"})
    result = asyncio.run(llm_chain.ask_async("Is it in my course?", "t", mode="tutor"))
    assert result["verdict"] == "no_documents" and "not added any course" in result["answer"]


@pytest.mark.parametrize("data, ids", [
    ({"covered": True, "ids": ["C2", "C1"]}, ["C2", "C1"]),
    ({"covered": True, "ids": []}, []),
    ({"covered": "yes", "ids": ["C1"]}, []),
    ({"covered": True, "ids": "C1"}, []),
    ([], []),
])
def test_only_existing_ids_of_a_covered_answer_are_kept(data, ids):
    assert tutor.read_lookup(data, {"C1": COURSE, "C2": COURSE}) == ids


def test_the_api_passes_the_lookup_request(monkeypatch):
    seen = {}

    async def ask(question, thread_id, scope=None, mode="rag", **options):
        seen.update(options)
        return {"answer": "a", "sources": [], "message_ids": [], "policy": "lookup", "verdict": "in_course"}

    monkeypatch.setattr(main, "ask_async", ask)
    body = TestClient(main.app).post("/chat", json={"message": "x", "mode": "tutor", "in_course": True}).json()
    assert seen["in_course"] is True and body["policy"] == "lookup"
