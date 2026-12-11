# ruff: noqa: F811  (fixtures shared with tests/test_tutor_moves.py)
"""
The student's events (first answers to "test me", flashcard marks), the
notion of each passage, the mastery replayed by Bayesian Knowledge Tracing,
"My progress", and what deleting a conversation takes away.
"""
import asyncio

import pytest
from fastapi.testclient import TestClient

import backend.main as main
from src import learner_store as learner
from src.generation import conversation_store as store
from src.generation import llm_chain
from src.ingestion import file_registry
from tests.test_tutor_moves import COURSE, _plan, course, quiz_maker, say  # noqa: F401  (fixtures)

_SOURCE = {"file": "Crypto.pdf", "drive_id": "crypto", "path": "Crypto.pdf", "score": 1.0}
CARDS = [{"front": "César ?", "back": "Un décalage.", "source": {**_SOURCE, "page": 12}},
         {"front": "Vigenère ?", "back": "Une clé.", "source": {**_SOURCE, "page": 30}}]
FLASHCARDS = {"kind": "flashcards", "cards": CARDS, "passages_used": 2, "passages_total": 2}


# ─── BKT, values computed by hand ──────────────────────────

@pytest.mark.parametrize("correct, choices, expected", [
    # Correct, 3 choices: 0.3·0.9 / (0.27 + 0.7·1/3) = 0.536424, + 0.463576·0.1 = 0.582781
    (True, 3, 0.582781),
    # Wrong, 3 choices: 0.3·0.1 / (0.03 + 0.7·2/3) = 0.060403, + 0.939597·0.1 = 0.154362
    (False, 3, 0.154362),
    # Correct, 5 choices: 0.27 / (0.27 + 0.7·0.2) = 0.658537, + 0.0341463 = 0.692683
    (True, 5, 0.692683),
    # Wrong, 5 choices: 0.03 / (0.03 + 0.7·0.8) = 0.050847, + 0.0949153 = 0.145763
    (False, 5, 0.145763),
])
def test_one_answer_updates_what_is_known_as_computed_by_hand(correct, choices, expected):
    assert learner.bkt(learner.P_KNOWN_FIRST, correct, choices) == pytest.approx(expected, abs=1e-6)


def test_two_right_answers_out_of_three_choices():
    # 0.582781·0.9 / (0.524503 + 0.417219/3) = 0.790418, + 0.0209582 = 0.811377
    assert learner.bkt(learner.bkt(0.3, True, 3), True, 3) == pytest.approx(0.811377, abs=1e-6)


# ─── Events ──────────────────────────

def _test_me(fake_llm):
    say(fake_llm, _plan("question"), "<course>César [C1].</course>")
    asyncio.run(llm_chain.ask_async("César ?", "t", mode="tutor"))
    return asyncio.run(llm_chain.ask_async("Teste-moi", "t", mode="tutor", move="test_me"))["message_ids"][1]


def _events():
    with learner._connect() as conn:
        return conn.execute("SELECT kind, item, correct, choices, drive_id, page, notion FROM learner_events "
                            "ORDER BY id").fetchall()


def _mastery_table():
    with learner._connect() as conn:
        return conn.execute("SELECT * FROM mastery ORDER BY drive_id, notion").fetchall()


def test_only_the_first_answer_checked_by_the_server_is_an_event_with_its_notion(course, fake_llm, quiz_maker):
    learner.record_notions([COURSE])                          # "César", page 12 of crypto
    quiz = _test_me(fake_llm)
    client = TestClient(main.app)
    client.post("/study/answer", json={"thread_id": "t", "message_id": quiz, "question": 0, "choice": 0})
    client.post("/study/answer", json={"thread_id": "t", "message_id": quiz, "question": 0, "choice": 1})
    assert _events() == [("quiz", 0, 1, 3, "crypto", 12, "César")]
    assert learner.mastery_of("crypto", "César") is None      # one answer: not enough to act on
    client.post("/study/answer", json={"thread_id": "t", "message_id": quiz, "question": 1, "choice": 1})
    # Right with 3 choices, then wrong with 2: 0.5827815 → 0.0582782 / (0.0582782 + 0.4172185·0.5) = 0.218363,
    # + 0.0781637 = 0.296526
    assert learner.mastery_of("crypto", "César") == pytest.approx(0.296526, abs=1e-6)


def test_an_ordinary_quiz_checked_in_the_browser_never_counts(course, fake_llm):
    plain = store.append_message("t", "ai", "Quiz", mode="study", study={"kind": "quiz", "questions": [
        {"question": "q", "choices": ["a", "b", "c"], "answer": 0, "source": {"file": "Crypto.pdf"}}]})
    assert store.answer_quiz("t", plain, 0, 0) is None and _events() == []


def test_replaying_the_events_gives_the_same_table(course, fake_llm, quiz_maker):
    quiz = _test_me(fake_llm)
    for question, choice in [(0, 0), (1, 0)]:
        store.answer_quiz("t", quiz, question, choice)
    learner.record_event("quiz", thread_id="t2", message_id=99, item=0, correct=False, choices=5,
                         source={"file": "Algo.pdf", "drive_id": "algo", "page": 3, "section_title": "Tri"})
    as_answered = _mastery_table()
    learner.rebuild_mastery()
    assert _mastery_table() == as_answered
    learner.rebuild_mastery()
    assert _mastery_table() == as_answered and len(as_answered) == 2


def test_flashcard_marks_are_kept_reopened_and_counted_apart_from_the_mastery():
    message = store.append_message("t", "ai", "Cartes", mode="study", study=FLASHCARDS)
    client = TestClient(main.app)
    mark = lambda card, value: client.post("/study/flashcard", json={  # noqa: E731
        "thread_id": "t", "message_id": message, "card": card, "mark": value})
    assert mark(0, "review").json() == {"card": 0, "mark": "review"}
    mark(0, "knew")
    mark(1, "review")
    mark(1, None)
    assert mark(5, "knew").status_code == 404
    assert client.post("/study/flashcard", json={"thread_id": "other", "message_id": message, "card": 0,
                                                 "mark": "knew"}).status_code == 404
    assert client.get("/history/t").json()[-1]["study"]["marks"] == {"0": "knew"}
    assert _mastery_table() == []                             # a signal, not an answer checked by the server
    notions = {n["notion"]: n for d in learner.progress() for n in d["notions"]}
    assert notions["Crypto"]["cards_known"] == 1 and notions["Crypto"]["cards_to_review"] == 0


def test_deleting_a_conversation_takes_its_events_their_mastery_and_its_deductions(course, fake_llm, quiz_maker):
    learner.declare("age", "18_plus")
    quiz = _test_me(fake_llm)
    for question in (0, 1):
        store.answer_quiz("t", quiz, question, 0)
    learner.infer("goal", "exam_soon", thread_id="t", message_id=quiz - 1)
    learner.infer("length", "short", thread_id="elsewhere", message_id=1)
    learner.record_event("quiz", thread_id="other", message_id=7, item=0, correct=True, choices=4,
                         source={"file": "Algo.pdf", "drive_id": "algo", "page": 3})
    TestClient(main.app).post("/clear", json={"thread_id": "t"})

    assert [e[4] for e in _events()] == ["algo"]
    assert [row[0] for row in _mastery_table()] == ["algo"]
    assert learner.profile() == {"age": "18_plus", "length": "short"}


def test_deleting_one_question_and_its_answer_takes_their_events_only(course, fake_llm, quiz_maker):
    quiz = _test_me(fake_llm)
    store.answer_quiz("t", quiz, 0, 0)
    message = store.append_message("t", "ai", "Cartes", mode="study", study=FLASHCARDS)
    store.mark_flashcard("t", message, 0, "knew")
    TestClient(main.app).post("/messages/delete", json={"thread_id": "t", "ids": [quiz - 1, quiz]})
    assert [e[0] for e in _events()] == ["flashcard"] and _mastery_table() == []


def test_my_progress_lists_each_document_s_notions_reading_the_index_once_for_older_ones(monkeypatch):
    from src.retrieval import qdrant_store
    from tests.conftest import make_chunk
    for drive_id, name in [("crypto", "Crypto.pdf"), ("algo", "Algo.pdf")]:
        file_registry.record({"id": drive_id, "name": name, "path": name, "format": "pdf", "modifiedTime": "1"},
                             n_chunks=2)
    learner.record_notions([COURSE])
    read = []

    def older(drive_ids):
        read.append(sorted(drive_ids))
        return [make_chunk("a1", "Tri rapide\nOn choisit un pivot.", source="Algo.pdf", drive_id="algo", page=2),
                make_chunk("a2", "texte sans titre", source="Algo.pdf", drive_id="algo", page=5, section_title="Graphes")]

    monkeypatch.setattr(qdrant_store, "get_file_chunks", older)
    for correct in (True, True):
        learner.record_event("quiz", thread_id="t", message_id=1, item=0, correct=correct, choices=3,
                             source={"file": "Algo.pdf", "drive_id": "algo", "page": 2, "chunk_uid": "a1",
                                 "excerpt": "Tri rapide\nOn choisit un pivot."})
    client = TestClient(main.app)
    documents = client.get("/learner/progress").json()["documents"]
    client.get("/learner/progress")
    assert read == [["algo"]]                                  # read once, then kept
    algo = next(d for d in documents if d["drive_id"] == "algo")
    assert algo["name"] == "Algo.pdf" and [n["notion"] for n in algo["notions"]] == ["Tri rapide", "Graphes"]
    assert algo["notions"][0] == {"notion": "Tri rapide", "mastery": pytest.approx(0.811377, abs=1e-6),
                                  "answers": 2, "correct": 2, "cards_known": 0, "cards_to_review": 0}
    assert algo["notions"][1]["mastery"] is None
    crypto = next(d for d in documents if d["drive_id"] == "crypto")
    assert [n["notion"] for n in crypto["notions"]] == ["César"]
    assert client.get("/learner/export").json()["progress"]
    client.post("/learner/erase")
    assert _events() == [] and _mastery_table() == []


# ─── What the mastery changes in the tutor ──────────────────────────

def _answers_on_cesar(*results):
    learner.record_notions([COURSE])
    for correct in results:
        learner.record_event("quiz", thread_id="old", message_id=1, item=0, correct=correct, choices=3,
                             source={"file": "Crypto.pdf", "drive_id": "crypto", "page": 12, "chunk_uid": "crypto-12"})


def test_a_weak_notion_starts_one_rung_higher_and_asks_for_its_prerequisites(course, fake_llm):
    _answers_on_cesar(False, False)                         # 0.154362, then lower: below 0.4
    assert learner.mastery_of("crypto", "César") < learner.WEAK
    say(fake_llm, _plan("exercise"), "<general>Rappel.</general><ask>À toi ?</ask>")
    result = asyncio.run(llm_chain.ask_async("Code OUI avec d=10.", "t", mode="tutor"))
    assert result["tutor_state"]["rung"] == 2 and result["suggest_test"] is False
    system = fake_llm.requests[-1]["messages"][0]["content"]
    assert "Still learning the notion of these passages" in system
    # Not carried over to the next answer, nor to the Course mode
    say(fake_llm, {"standalone_question": "César ?", "language": "fr"}, "César [C1].")
    asyncio.run(llm_chain.ask_async("César ?", "t2"))
    assert "Still learning" not in str(fake_llm.requests[-1]["messages"])


def test_one_answer_is_not_enough_to_change_anything(course, fake_llm):
    _answers_on_cesar(False)
    say(fake_llm, _plan("exercise"), "<general>Rappel.</general><ask>À toi ?</ask>")
    result = asyncio.run(llm_chain.ask_async("Code OUI avec d=10.", "t", mode="tutor"))
    assert result["tutor_state"]["rung"] == 1 and "Still learning" not in str(fake_llm.requests[-1]["messages"])


def test_test_me_is_put_forward_when_the_notion_looks_known_or_an_exam_is_near(course, fake_llm):
    ask = lambda mode="tutor": asyncio.run(llm_chain.ask_async("C'est quoi César ?", "t", mode=mode))  # noqa: E731
    say(fake_llm, _plan("question"), "<course>César [C1].</course>")
    assert ask()["suggest_test"] is False
    _answers_on_cesar(True, True)                           # 0.811377: above 0.8
    say(fake_llm, _plan("question"), "<course>César [C1].</course>")
    assert ask()["suggest_test"] is True
    say(fake_llm, {"standalone_question": "César ?", "language": "fr"}, "César [C1].")
    assert ask("rag")["suggest_test"] is False               # the Course mode has no "test me"
    learner.erase_all()
    learner.declare("goal", "exam_soon")
    say(fake_llm, _plan("question"), "<course>César [C1].</course>")
    assert ask()["suggest_test"] is True
