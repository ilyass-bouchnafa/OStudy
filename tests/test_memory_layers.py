"""
The memory in three layers: the traces (L1), the facts the code concludes from
them per notion (L2), the profile (L3); each fact counts the traces behind it.
"""

from fastapi.testclient import TestClient

import backend.main as main
from src import learner_store
from src.ingestion import file_registry


def answer(item, correct, notion_page=12, kind="quiz", thread="t"):
    learner_store.record_event(kind, thread_id=thread, message_id=4, item=item, correct=correct, choices=4,
                               source={"chunk_uid": None, "drive_id": "crypto", "page": notion_page,
                                       "file": "Crypto.pdf", "excerpt": "Le chiffre de César\\nDécale les lettres."})


def test_the_layers_hold_the_traces_the_facts_and_the_profile():
    learner_store.declare("goal", "exam_soon")
    answer(1, True)
    answer(2, True)
    answer(3, True)
    answer(1, False, kind="flashcard")
    layers = learner_store.memory_layers()
    assert layers["counts"] == {"traces": 4, "facts": 1, "profile": 1}
    assert [t["kind"] for t in layers["traces"]] == ["flashcard", "quiz", "quiz", "quiz"]     # newest first
    fact = layers["facts"][0]
    assert fact["state"] == "mastered" and fact["answers"] == 3 and fact["correct"] == 3
    assert fact["traces"] == 4                         # the three answers and the card, on the same notion
    assert layers["profile"][0]["question"] == "goal"


def test_one_answer_is_a_trace_but_not_yet_a_fact():
    answer(1, False)
    layers = learner_store.memory_layers()
    assert layers["counts"] == {"traces": 1, "facts": 0, "profile": 0}


def test_wrong_answers_make_a_notion_to_work_on():
    for item in range(3):
        answer(item, False)
    assert learner_store.memory_layers()["facts"][0]["state"] == "weak"


def test_the_traces_shown_are_the_newest_ones():
    for item in range(5):
        answer(item, True)
    layers = learner_store.memory_layers(limit=2)
    assert len(layers["traces"]) == 2 and layers["counts"]["traces"] == 5
    assert layers["traces"][0]["id"] > layers["traces"][1]["id"]


def test_the_api_names_the_documents_still_indexed():
    file_registry.record({"id": "crypto", "name": "Crypto.pdf", "path": "Cours/Crypto.pdf", "format": "pdf",
                          "modifiedTime": "t"}, n_chunks=3)
    answer(1, True)
    answer(2, True)
    body = TestClient(main.app).get("/learner/memory").json()
    assert body["counts"] == {"traces": 2, "facts": 1, "profile": 0}
    assert body["traces"][0]["document"] == "Crypto.pdf" and body["facts"][0]["document"] == "Crypto.pdf"
    assert body["traces"][0]["thread_id"] == "t"
