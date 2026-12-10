"""
Avis sur les reponses : stockage avec la question et les tours precedents,
retrait, route de l'API, et export des avis negatifs en questions candidates.
"""

import json

from fastapi.testclient import TestClient

import backend.main as main
from evaluation import candidates
from src.generation import conversation_store as store

SOURCE = {"file": "Cours Final.pdf", "drive_id": "cf1", "page": 5, "excerpt": "Une sequence..."}


def _turn(thread: str, question: str, answer: str, **kwargs) -> int:
    store.append_message(thread, "human", question, **kwargs)
    return store.append_message(thread, "ai", answer, **kwargs)


def test_a_rating_keeps_the_question_the_earlier_turns_and_the_answer():
    _turn("t1", "C'est quoi une sequence ?", "Un objet qui genere des numeros.")
    store.append_message("t1", "human", "Une question en mode Direct", mode="direct")
    store.append_message("t1", "ai", "Reponse Direct", mode="direct")
    answer_id = _turn("t1", "Et ses avantages ?", "Aucun passage.", sources=[SOURCE], refused=False)

    assert store.set_feedback("t1", answer_id, "down", "  mauvaise page  ") == {"rating": "down",
                                                                                "comment": "mauvaise page"}
    [saved] = store.list_feedback("down")
    assert saved["question"] == "Et ses avantages ?" and saved["answer"] == "Aucun passage."
    assert saved["sources"] == [SOURCE] and saved["mode"] == "rag"
    # Only the RAG turns: a Direct answer never fed a RAG answer
    assert saved["history"] == [{"role": "user", "content": "C'est quoi une sequence ?"},
                                {"role": "assistant", "content": "Un objet qui genere des numeros."}]


def test_the_rating_is_shown_with_the_conversation_and_can_be_changed_or_removed():
    answer_id = _turn("t1", "q", "r")
    store.set_feedback("t1", answer_id, "down")
    store.set_feedback("t1", answer_id, "up", "finalement correct")
    assert store.get_messages("t1")[1]["feedback"] == {"rating": "up", "comment": "finalement correct"}
    assert store.get_messages("t1")[0]["feedback"] is None
    store.set_feedback("t1", answer_id, None)
    assert store.get_messages("t1")[1]["feedback"] is None and store.list_feedback() == []


def test_a_rating_outlives_the_edited_question():
    answer_id = _turn("t1", "Premiere formulation", "Refus")
    store.set_feedback("t1", answer_id, "down")
    store.delete_messages("t1", [answer_id - 1, answer_id])        # the question is edited
    assert store.list_feedback("down")[0]["question"] == "Premiere formulation"


def test_only_an_answer_of_this_conversation_can_be_rated():
    answer_id = _turn("t1", "q", "r")
    assert store.set_feedback("t2", answer_id, "up") is None
    assert store.set_feedback("t1", answer_id - 1, "up") is None      # the question itself


def test_the_api_saves_a_rating_and_rejects_an_unknown_answer():
    answer_id = _turn("t1", "q", "r")
    client = TestClient(main.app)
    response = client.put(f"/messages/{answer_id}/feedback", json={"thread_id": "t1", "rating": "down"})
    assert response.status_code == 200 and response.json() == {"rating": "down", "comment": None}
    assert client.get("/history/t1").json()[1]["feedback"]["rating"] == "down"
    assert client.put("/messages/999/feedback", json={"thread_id": "t1", "rating": "up"}).status_code == 404
    assert client.put(f"/messages/{answer_id}/feedback",
                      json={"thread_id": "t1", "rating": "meh"}).status_code == 422


def test_negative_ratings_become_candidate_questions_once(tmp_path):
    _turn("t1", "Question deja dans le jeu", "r")
    bad = _turn("t1", "Et ses avantages ?", "Je ne trouve pas.", refused=True,
                scope={"items": [{"type": "file", "id": "cf1", "name": "Cours Final.pdf"}]})
    good = _turn("t1", "Une bonne reponse", "Oui [Cours Final.pdf, Page 5]", sources=[SOURCE])
    store.set_feedback("t1", bad, "down", "la reponse est page 5")
    store.set_feedback("t1", good, "up")
    direct = store.append_message("t1", "ai", "Direct", mode="direct")
    store.set_feedback("t1", direct, "down")
    tutor = store.append_message("t1", "ai", "Tuteur", mode="tutor")
    store.set_feedback("t1", tutor, "down")

    dataset = tmp_path / "dataset.jsonl"
    dataset.write_text(json.dumps({"id": "single_01", "question": "Question deja dans le jeu"}) + "\n",
                       encoding="utf-8")
    out = tmp_path / "candidates.jsonl"
    assert candidates.export(out, datasets=[dataset]) == 1
    [item] = [json.loads(line) for line in out.read_text(encoding="utf-8").splitlines()]
    assert item["id"] == f"fb_{bad}" and item["type"] == "followup" and item["question"] == "Et ses avantages ?"
    assert item["relevant"] == [] and item["reviewed"] is False
    assert item["feedback"]["comment"] == "la reponse est page 5" and item["feedback"]["refused"] is True
    assert item["feedback"]["scope"] == ["Cours Final.pdf"]

    # Edited by the reviewer, then exported again: kept as it is, nothing added twice
    out.write_text(json.dumps({**item, "relevant": [{"drive_id": "cf1", "page": 5}]}) + "\n", encoding="utf-8")
    assert candidates.export(out, datasets=[dataset]) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["relevant"] == [{"drive_id": "cf1", "page": 5}]
