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


def test_help_typed_after_an_explanation_explains_it_again_instead_of_starting_an_exercise():
    explained = tutor.TutorState(language="fr", topic="Le filtre médian")
    policy, state = plan_move(explained, intent="help", question="J'ai pas compris")
    assert policy == REPHRASE and state.topic == "Le filtre médian" and not state.exercise_id
    # Nothing explained before: help on what the student brings, as an exercise
    assert plan_move(None, intent="help", question="Je bloque sur : code OUI avec d=10.")[0] == HINT
    # A whole course to understand is not an exercise (a student was asked what they had tried)
    assert plan_move(None, intent="help", question="Aide-moi à comprendre le cours de ROP")[0] is None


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
                   "<course>Par exemple, A devient D [C1].</course>")
    result = asyncio.run(llm_chain.ask_async("Un exemple", "t", mode="tutor", move="example"))
    assert result["policy"] == "rephrase" and len(course["searched"]) > searches
    assert result["segments"][0]["kind"] == "course"


def test_help_typed_after_an_answer_says_it_again_without_the_passages(course, fake_llm):
    say(fake_llm, _plan("question"), "<course>César décale [C1].</course>")
    asyncio.run(llm_chain.ask_async("C'est quoi César ?", "t", mode="tutor"))
    say(fake_llm, {"standalone_question": "Je n'ai pas compris César", "language": "fr", "intent": "help"},
        "<general>Imagine une roue de lettres que tu tournes.</general><ask>Aimerais-tu voir un exemple ?</ask>")
    result = asyncio.run(llm_chain.ask_async("J'ai pas compris", "t", mode="tutor"))

    assert result["policy"] == "rephrase" and result["verdict"] is None
    assert not result["tutor_state"]["exercise_id"] and result["answer"] == "Imagine une roue de lettres que tu tournes."
    sent = _move_requests(fake_llm)[-1]["messages"]
    assert "(no excerpt)" in sent[-1]["content"]                # with them at hand, the model copied them again


def test_simpler_is_written_again_when_it_repeats_the_explanation(course, fake_llm):
    long = "César décale chaque lettre du texte clair de trois places vers la droite dans l'alphabet latin"
    say(fake_llm, _plan("question"), f"<course>{long} [C1].</course>")
    asyncio.run(llm_chain.ask_async("C'est quoi César ?", "t", mode="tutor"))
    say(fake_llm, f"<general>{long}.</general>", "<general>Une roue de lettres qu'on tourne.</general>")
    result = asyncio.run(llm_chain.ask_async("Plus simple", "t", mode="tutor", move="simpler"))
    assert result["answer"] == "Une roue de lettres qu'on tourne." and result["tutor_state"]["rephrased"] == 1


def test_a_wrong_answer_never_shows_the_right_one(course, fake_llm):
    say(fake_llm, _plan("exercise"), "<ask>Qu'as-tu essayé ?</ask>")
    asyncio.run(llm_chain.ask_async("Code le mot OUI avec d=10.", "t", mode="tutor"))
    say(fake_llm, {**_plan("answer"), "standalone_question": "YEX"},
        "RESULT: not_yet\nEXPECTED: YES\n<general>O devient Y, c'est juste. Le mot codé est **YES**. Reprends le I.</general>")
    result = asyncio.run(llm_chain.ask_async("YEX", "t", mode="tutor"))
    assert "YES" not in result["answer"] and "Reprends le I." in result["answer"] and "EXPECTED" not in result["answer"]


WRONG_LINE = "RESULT: not_yet\nEXPECTED: YES\n<general>Tu as bien décalé chaque lettre.</general>"


@pytest.mark.parametrize("second, solved, answer", [
    ("RESULT: correct\nEXPECTED: YES\n<general>Bravo, YES.</general>", True, "Bravo, YES."),
    (WRONG_LINE, True, "Oui, c'est la bonne réponse."),
    ("RESULT: not_yet\nEXPECTED: YEP\n<general>Regarde bien la dernière lettre du mot.</general>", False,
     "Regarde bien la dernière lettre du mot.")])
def test_a_right_answer_is_never_refused_by_a_reply_that_contradicts_itself(course, fake_llm, second, solved, answer):
    """A real reply: "not_yet", with the student's own answer given as the right one."""
    say(fake_llm, _plan("exercise"), "<ask>Qu'as-tu essayé ?</ask>")
    asyncio.run(llm_chain.ask_async("Code le mot OUI avec d=10.", "t", mode="tutor"))
    say(fake_llm, {**_plan("answer"), "standalone_question": "YES"}, WRONG_LINE, second)
    result = asyncio.run(llm_chain.ask_async("YES", "t", mode="tutor"))
    assert (result["tutor_state"]["solved"], result["answer"]) == (solved, answer)


@pytest.mark.parametrize("expected, given, same", [("HQVD", "hqvd.", True), ("HQVD", "je trouve HQVD", True), ("HQVD", "HQVE", False),
                                                    ("2", "12", False), ("", "HQVD", False)])
def test_what_counts_as_a_contradiction(expected, given, same):
    assert tutor.contradicts_itself(f"RESULT: not_yet\nEXPECTED: {expected}\nTexte.", given) is same


def test_a_check_without_its_result_is_asked_again(course, fake_llm):
    say(fake_llm, _plan("exercise"), "<ask>Qu'as-tu essayé ?</ask>")
    asyncio.run(llm_chain.ask_async("Code le mot OUI avec d=10.", "t", mode="tutor"))
    say(fake_llm, {**_plan("answer"), "standalone_question": "YES"}, "<general>C'est YES.</general>",
        "RESULT: correct\nEXPECTED: YES\n<general>Bravo, YES.</general>")
    result = asyncio.run(llm_chain.ask_async("YES", "t", mode="tutor"))
    assert result["tutor_state"]["solved"] and result["answer"] == "Bravo, YES."


def test_an_example_asked_in_words_is_the_example_button(course, fake_llm):
    say(fake_llm, _plan("question"), "<course>César décale [C1].</course>")
    asyncio.run(llm_chain.ask_async("C'est quoi César ?", "t", mode="tutor"))
    say(fake_llm, {"standalone_question": "Donne un exemple", "language": "fr", "intent": "help"}, "<course>A devient D [C1].</course>")
    result = asyncio.run(llm_chain.ask_async("j'aime que tu me donnes des exemples, réessaye", "t", mode="tutor"))
    assert result["policy"] == "rephrase" and "(no excerpt)" not in _move_requests(fake_llm)[-1]["messages"][-1]["content"]


@pytest.mark.parametrize("text, expected, known, shown", [
    ("Presque. C'est 42.", "42", "", "Presque. "),
    ("Tu as écrit 42 au début.", "42", "J'ai trouvé 42 puis 43", "Tu as écrit 42 au début."),       # already said
    ("Le a est juste. La réponse : a", "a", "", "Le a est juste. "),
    ("Revois la formule.", None, "", "Revois la formule."),
])
def test_the_sentences_that_hold_the_answer_are_left_out(text, expected, known, shown):
    assert tutor.hide_answer(text, expected, known) == shown


def test_tags_of_the_instructions_never_reach_the_screen():
    blocks = tutor.split_blocks("<title>ROP</title><course><what_the_course_covers>Les graphes et vector<int></course>")
    assert blocks == [("loose", "ROP"), ("course", "Les graphes et vector<int>")]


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


def test_every_pair_of_moves_is_handled(course, fake_llm, quiz_maker):
    for first, second in itertools.product(tutor.MOVES, repeat=2):
        thread = f"t-{first}-{second}"
        say(fake_llm, _plan("question"), "<course>César [C1].</course>")
        asyncio.run(llm_chain.ask_async("César ?", thread, mode="tutor"))
        for move in (first, second):
            say(fake_llm, "<course>Encore [C1].</course><ask>D'accord ?</ask>")
            result = asyncio.run(llm_chain.ask_async(move, thread, mode="tutor", move=move))
            assert result["policy"] in ("hint", "rephrase", "quiz") and result["verdict"] is None
        assert all(topic == "Code le mot OUI avec un décalage d=10." for _, topic, _ in quiz_maker)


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
    say(fake_llm, {"covered": True, "ids": ["C1", "C9", "[c1]"]})
    result = asyncio.run(llm_chain.ask_async("César, c'est dans mon cours ?", "t", mode="tutor"))
    assert result["policy"] == "lookup" and result["verdict"] == "in_course"
    assert result["answer"] == "Oui, c'est dans ton cours : [Crypto.pdf, Page 12]"
    assert [s["page"] for s in result["sources"]] == [12]
    assert len(fake_llm.requests) == 1                    # no planning: the code reads the notion
    lookup = fake_llm.requests[-1]
    assert lookup.get("response_format") == {"type": "json_object"} and "César" in lookup["messages"][-1]["content"]
    assert course["searched"][-1] == "César"


@pytest.mark.parametrize("message, notion", [
    ("Est-ce que le code de César est dans mon cours ?", "le code de César"),
    ("Le tourniquet (Round Robin), c'est dans mon cours ?", "Le tourniquet (Round Robin)"),
    ("Is recursion in my course?", "recursion"), ("¿Está el filtro mediano en mi curso?", "filtro mediano"),
    ("هل شفرة فيجينير موجودة في درسي؟", "شفرة فيجينير"),
    ("Explique ce qui est dans mon cours", None), ("Qu'est-ce que le code de César ?", None),
])
def test_the_notion_of_a_lookup_is_read_by_the_code(message, notion):
    assert tutor.lookup_notion(message) == notion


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


# ─── Test me ──────────────────────────

SOURCE = {"file": "Crypto.pdf", "drive_id": "crypto", "path": "Crypto.pdf", "page": 12, "score": 1.0}
QUESTIONS = [
    {"question": "César décale de ?", "choices": ["d lettres", "1 lettre", "26 lettres"], "answer": 0,
     "explanation": "Le cours le dit page 12.", "source": SOURCE},
    {"question": "Clé de César ?", "choices": ["d", "un mot"], "answer": 0, "explanation": "Un nombre.",
     "source": SOURCE},
]


@pytest.fixture
def quiz_maker(monkeypatch):
    from types import SimpleNamespace

    from src.generation import study
    asked = []

    async def make_study(skill, topic=None, scope=None, count=None, **options):
        asked.append((skill, topic, count))
        return SimpleNamespace(
            title="Quiz", content="1. César décale de ? (réponse : d lettres)", usage=None,
            sources=[SOURCE],
            study=lambda topic: {"kind": "quiz", "topic": topic, "questions": [dict(q) for q in QUESTIONS],
                                 "passages_used": 1, "passages_total": 1})

    monkeypatch.setattr(study, "make_study", make_study)
    return asked


def test_test_me_makes_a_short_quiz_on_the_last_answer_without_sending_its_answers(course, fake_llm, quiz_maker):
    say(fake_llm, _plan("question"), "<course>César décale de d lettres [C1].</course>")
    asyncio.run(llm_chain.ask_async("C'est quoi César ?", "t", mode="tutor"))
    result = asyncio.run(llm_chain.ask_async("Teste-moi", "t", mode="tutor", move="test_me"))

    assert quiz_maker == [("quiz", "Code le mot OUI avec un décalage d=10.", tutor.QUIZ_QUESTIONS)]
    # Asked again right after: still on the same topic, not on the button's label
    asyncio.run(llm_chain.ask_async("Teste-moi", "t", mode="tutor", move="test_me"))
    assert quiz_maker[-1][1] == "Code le mot OUI avec un décalage d=10."
    assert result["policy"] == "quiz" and result["verdict"] is None and result["study"]["graded"]
    for shown in (result["study"]["questions"], store.get_messages("t")[-1]["study"]["questions"]):
        assert all("answer" not in q and "explanation" not in q for q in shown)
    assert "réponse" not in result["answer"] and "d lettres" not in store.get_messages("t")[-1]["content"]


def test_an_answer_is_checked_by_the_server_first_answer_only(course, fake_llm, quiz_maker):
    say(fake_llm, _plan("question"), "<course>César [C1].</course>")
    asyncio.run(llm_chain.ask_async("César ?", "t", mode="tutor"))
    quiz_id = asyncio.run(llm_chain.ask_async("Teste-moi", "t", mode="tutor", move="test_me"))["message_ids"][1]
    client = TestClient(main.app)

    wrong = client.post("/study/answer", json={"thread_id": "t", "message_id": quiz_id, "question": 0, "choice": 1})
    assert wrong.json() == {"question": 0, "picked": 1, "correct": False, "answer": 0,
                            "explanation": "Le cours le dit page 12."}
    again = client.post("/study/answer", json={"thread_id": "t", "message_id": quiz_id, "question": 0, "choice": 0})
    assert again.json()["picked"] == 1 and again.json()["correct"] is False      # a replay changes nothing

    # Reopened: the answered question shows its result, the other one still hides its answer
    questions = client.get("/history/t").json()[-1]["study"]["questions"]
    assert (questions[0]["picked"], questions[0]["correct"], questions[0]["answer"]) == (1, False, 0)
    assert questions[1]["answer"] is None and questions[1]["picked"] is None


@pytest.mark.parametrize("body", [
    {"thread_id": "t", "message_id": 999, "question": 0, "choice": 0},      # no such message
    {"thread_id": "other", "message_id": None, "question": 0, "choice": 0},  # another conversation
    {"thread_id": "t", "message_id": None, "question": 5, "choice": 0},     # no such question
    {"thread_id": "t", "message_id": None, "question": 0, "choice": 7},     # no such choice
])
def test_an_answer_to_nothing_answerable_is_refused(course, fake_llm, quiz_maker, body):
    say(fake_llm, _plan("question"), "<course>César [C1].</course>")
    asyncio.run(llm_chain.ask_async("César ?", "t", mode="tutor"))
    quiz_id = asyncio.run(llm_chain.ask_async("Teste-moi", "t", mode="tutor", move="test_me"))["message_ids"][1]
    body = {**body, "message_id": body["message_id"] or quiz_id}
    assert TestClient(main.app).post("/study/answer", json=body).status_code == 404


def test_an_ordinary_quiz_is_not_checked_by_the_server_and_answers_go_with_the_conversation(course, fake_llm,
                                                                                            quiz_maker):
    plain = store.append_message("t", "ai", "Quiz", mode="study",
                                 study={"kind": "quiz", "questions": [dict(q) for q in QUESTIONS]})
    assert store.answer_quiz("t", plain, 0, 0) is None
    assert store.get_messages("t")[-1]["study"]["questions"][0]["answer"] == 0     # unchanged, as before
    say(fake_llm, _plan("question"), "<course>César [C1].</course>")
    asyncio.run(llm_chain.ask_async("César ?", "t", mode="tutor"))
    quiz_id = asyncio.run(llm_chain.ask_async("Teste-moi", "t", mode="tutor", move="test_me"))["message_ids"][1]
    store.answer_quiz("t", quiz_id, 0, 0)
    store.clear_thread("t")
    with store._connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM quiz_answers").fetchone()[0] == 0


# ─── A reply to the tutor's question, read by the code ──────────────────────

@pytest.mark.parametrize("message", ["Une file FIFO.", "HQVD", "255 blocs.", "طابور FIFO", "La pile.",
                                     "La función devuelve siempre un valor con RETURN y el procedimiento no."])
def test_a_short_reply_reads_as_an_answer(message):
    assert tutor.reads_as_answer(message)


@pytest.mark.parametrize("message", ["Pourquoi ?", "Explique-moi les arbres AVL.", "Un exemple stp", "Oui",
                                     "oui merci", "Calcule 3+4", "What is a stack", "¿Cómo se calcula?",
                                     "ما هي الطابور", "C'est quoi " + "un très long message " * 5])
def test_a_request_a_yes_or_a_question_does_not(message):
    assert not tutor.reads_as_answer(message)


def test_a_reply_to_the_tutors_question_is_checked_even_when_the_planner_reads_a_question(course, fake_llm):
    say(fake_llm, _plan("question"), "<course>César décale chaque lettre [C1].</course>"
                                     "<ask>Quelle lettre donne O avec d=10 ?</ask>")
    asyncio.run(llm_chain.ask_async("Explique-moi le code de César.", "t", mode="tutor"))
    assert store.last_tutor_turn("t")["segments"][-1]["kind"] == "ask"
    say(fake_llm, {**_plan("question"), "standalone_question": "Y"}, "RESULT: correct\n<general>Oui, c'est Y.</general>")
    result = asyncio.run(llm_chain.ask_async("Y", "t", mode="tutor"))
    assert result["policy"] == "check" and result["answer"] == "Oui, c'est Y."


def test_without_a_question_from_the_tutor_the_planner_decides(course, fake_llm):
    say(fake_llm, _plan("question"), "<course>César décale chaque lettre [C1].</course>")
    asyncio.run(llm_chain.ask_async("Explique-moi le code de César.", "t", mode="tutor"))
    say(fake_llm, {**_plan("question"), "standalone_question": "Le décalage."}, "<course>Le décalage d [C1].</course>")
    result = asyncio.run(llm_chain.ask_async("Le décalage.", "t", mode="tutor"))
    assert result["policy"] != "check"


def test_the_first_hint_shows_no_excerpt_and_the_next_one_does(course, fake_llm):
    say(fake_llm, _plan("exercise"), "<ask>Qu'as-tu déjà essayé ?</ask>")
    asyncio.run(llm_chain.ask_async("Code le mot OUI avec d=10.", "t", mode="tutor"))
    first = _move_requests(fake_llm)[-1]["messages"][-1]["content"]
    assert "(no excerpt)" in first and COURSE["text"] not in first
    assert store.last_tutor_turn("t")["context"]                       # the passages stay saved for the next rungs
    say(fake_llm, "<course>César décale de d [C1].</course><ask>Et pour O ?</ask>")
    asyncio.run(llm_chain.ask_async("Indice suivant", "t", mode="tutor", move="next_hint"))
    assert COURSE["text"] in _move_requests(fake_llm)[-1]["messages"][-1]["content"]
