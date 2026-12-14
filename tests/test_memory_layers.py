"""
The memory in three layers: the traces (L1), the facts the code concludes from
them per notion (L2), the profile (L3); each fact counts the traces behind it.
"""

from fastapi.testclient import TestClient

import backend.main as main
from src import learner_store, student_memory
from src.ingestion import file_registry


def answer(item, correct, notion_page=12, kind="quiz", thread="t"):
    learner_store.record_event(kind, thread_id=thread, message_id=4, item=item, correct=correct, choices=4,
                               source={"chunk_uid": None, "drive_id": "crypto", "page": notion_page,
                                       "file": "Crypto.pdf", "excerpt": "Le chiffre de César\nDécale les lettres."})


def test_the_layers_hold_the_traces_the_facts_and_the_profile():
    learner_store.declare("goal", "exam_soon")
    answer(1, True)
    answer(2, True)
    answer(3, True)
    answer(1, False, kind="flashcard")
    layers = student_memory.layers()
    assert layers["counts"] == {"traces": 4, "facts": 1, "profile": 3}     # recent, knowledge, preferences
    assert [t["kind"] for t in layers["traces"]] == ["flashcard", "quiz", "quiz", "quiz"]     # newest first
    fact = layers["facts"][0]
    assert fact["state"] == "mastered" and fact["answers"] == 3 and fact["correct"] == 3
    assert fact["traces"] == 4                         # the three answers and the card, on the same notion
    assert layers["profile"][0]["question"] == "goal"


def test_one_answer_is_a_trace_but_not_yet_a_fact():
    answer(1, False)
    layers = student_memory.layers()
    assert layers["counts"] == {"traces": 1, "facts": 0, "profile": 2}
    assert [n["notion"] for n in layers["knowledge"]["met"]] == ["Le chiffre de César"]


def test_wrong_answers_make_a_notion_to_work_on():
    for item in range(3):
        answer(item, False)
    assert student_memory.layers()["facts"][0]["state"] == "weak"


def test_the_traces_shown_are_the_newest_ones():
    for item in range(5):
        answer(item, True)
    layers = student_memory.layers(limit=2)
    assert len(layers["traces"]) == 2 and layers["counts"]["traces"] == 5
    assert [t["ref"] for t in layers["traces"]] == ["E5", "E4"]


def test_the_api_names_the_documents_still_indexed():
    file_registry.record({"id": "crypto", "name": "Crypto.pdf", "path": "Cours/Crypto.pdf", "format": "pdf",
                          "modifiedTime": "t"}, n_chunks=3)
    answer(1, True)
    answer(2, True)
    body = TestClient(main.app).get("/learner/memory").json()
    assert body["counts"] == {"traces": 2, "facts": 1, "profile": 2}
    assert body["recent"][0]["notions"][0]["document"] == "Crypto.pdf"
    assert body["knowledge"]["familiar"][0]["document"] == "Crypto.pdf"
    assert body["traces"][0]["document"] == "Crypto.pdf" and body["facts"][0]["document"] == "Crypto.pdf"
    assert body["traces"][0]["thread_id"] == "t"


def test_the_recent_sheet_separates_this_week_from_the_three_before():
    now = 1_800_000_000
    for days, kind in ((0, "question"), (1, "question"), (1, "exercise"), (10, "question"), (40, "question")):
        student_memory.record_trace(kind, thread_id="t", message_id=days + 1,
                                    source={"drive_id": "crypto", "page": 12, "file": "x", "excerpt": "Vigenère"})
        with learner_store._connect() as conn:
            conn.execute("UPDATE learner_traces SET created_at = ? WHERE id = (SELECT MAX(id) FROM learner_traces)",
                         (now - days * 86400 - 60,))
            conn.commit()
    week, earlier = student_memory.recent_sheet(now)
    assert (week["period"], week["traces"], week["days"]) == ("week", 3, 2)
    assert week["kinds"] == {"question": 2, "exercise": 1}
    assert week["notions"] == [{"notion": "Vigenère", "drive_id": "crypto", "traces": 3}]
    assert (earlier["period"], earlier["traces"]) == ("earlier", 1)           # forty days ago is left out


def test_a_notion_tested_enough_leaves_the_ones_only_met():
    answer(1, True)
    answer(2, True)
    sheet = student_memory.knowledge_sheet()
    assert [n["notion"] for n in sheet["familiar"]] == ["Le chiffre de César"] and sheet["met"] == []


def test_an_empty_memory_has_no_sheet():
    layers = student_memory.layers()
    assert layers["counts"] == {"traces": 0, "facts": 0, "profile": 0} and layers["recent"] == []
