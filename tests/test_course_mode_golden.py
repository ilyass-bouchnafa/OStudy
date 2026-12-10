"""
The course mode (answers from the documents only) must not change when other
modes are added: every request sent to the model during a typical course
conversation is compared, byte for byte, with the one recorded in
tests/golden/course_mode.json. The model and the provider are left out (they
come from the local settings); the messages and the call options are kept.

After a deliberate change to the course mode, record the new requests with
UPDATE_GOLDEN=1 and review the diff of the golden file.
"""

import asyncio
import json
import os
from pathlib import Path

import pytest

from src.generation import llm_chain
from src.retrieval import query_processor
from tests.conftest import make_chunk

GOLDEN = Path(__file__).parent / "golden" / "course_mode.json"

INODE = make_chunk("sgf-40", "Un i-nœud regroupe les métadonnées d'un fichier : propriétaire, taille, dates, droits "
                   "d'accès et les adresses des blocs de données.", source="Chap2_SGF.pdf", page=40,
                   drive_id="sgf", section_title="Les i-nœuds")
SUPER = make_chunk("sgf-30", "Le super bloc contient la taille des blocs, le nombre de blocs libres et la taille de "
                   "la table des i-nœuds.", source="Chap2_SGF.pdf", page=30, drive_id="sgf",
                   section_title="Structure d'une partition")
OTHER = make_chunk("proc-41", "Ordonnancement de type tourniquet : chaque processus reçoit un quantum de temps.",
                   source="Chap3_Processus.pdf", page=41, drive_id="proc", section_title="Tourniquet")


def _score(question: str, chunk: dict) -> float:
    text = question.lower()
    uid = chunk["metadata"]["chunk_uid"]
    if uid == "sgf-40" and ("nœud" in text or "noeud" in text):
        return 5.0
    if uid == "sgf-30" and "super bloc" in text:
        return 4.0
    return -4.0


@pytest.fixture
def course(monkeypatch, fake_llm):
    monkeypatch.setattr(query_processor, "hybrid_search",
                        lambda query, k, use_sparse=True, drive_ids=None: [dict(INODE), dict(SUPER), dict(OTHER)])
    monkeypatch.setattr(llm_chain, "rerank", lambda question, chunks, top_k: sorted(
        ({**c, "rerank_score": _score(question, c)} for c in chunks), key=lambda c: -c["rerank_score"])[:top_k])
    monkeypatch.setattr(llm_chain, "REFUSAL_THRESHOLD", -2.25)

    def script(*replies):
        """The next requests get these replies, in order (the fake counts every request made so far)."""
        fake_llm.replies = ["unused"] * len(fake_llm.requests) + list(replies)

    return script


def _request(request: dict) -> dict:
    kept = {key: value for key, value in request.items() if key not in ("provider", "model")}
    return json.loads(json.dumps(kept, ensure_ascii=False, default=repr))


def _result(result: dict) -> dict:
    return {"answer": result["answer"], "refused": result["refused"], "refused_by_gate": result["refused_by_gate"],
            "pages": [s.get("page") for s in result["sources"]]}


def _conversation(course, fake_llm) -> dict:
    results = []

    course("Un i-nœud regroupe les métadonnées d'un fichier [C1].")
    results.append(asyncio.run(llm_chain.ask_async("Qu'est-ce qu'un i-nœud ?", "golden")))

    course({"standalone_question": "Que contient le super bloc d'une partition ?", "language": "fr"},
           "Le super bloc contient la taille des blocs et le nombre de blocs libres [C1].")
    results.append(asyncio.run(llm_chain.ask_async("Et que contient le super bloc ?", "golden")))

    course({"standalone_question": "Qu'est-ce qu'un i-nœud et à quoi sert le super bloc ?", "language": "fr",
            "sub_questions": ["Qu'est-ce qu'un i-nœud ?", "À quoi sert le super bloc ?"]},
           "Un i-nœud décrit un fichier [C1]. Le super bloc décrit la partition [C2].")
    results.append(asyncio.run(llm_chain.ask_async("Qu'est-ce qu'un i-nœud et à quoi sert le super bloc ?", "golden")))

    course({"standalone_question": "Quelle est la capitale du Kenya ?", "language": "fr"},
           {"related": False, "question": ""})
    results.append(asyncio.run(llm_chain.ask_async("Quelle est la capitale du Kenya ?", "golden")))

    events = []
    course("Un i-nœud regroupe les métadonnées d'un fichier [C1].")
    results.append(asyncio.run(llm_chain.ask_async("Qu'est-ce qu'un i-nœud ?", "golden-stream", on_event=events.append)))

    # The preview shown while streaming depends on timing: only its presence is recorded
    return {"requests": [_request(r) for r in fake_llm.requests], "results": [_result(r) for r in results],
            "streamed": any(e["type"] == "text" for e in events)}


def test_a_course_conversation_sends_exactly_the_recorded_requests(course, fake_llm):
    recorded = _conversation(course, fake_llm)
    if os.environ.get("UPDATE_GOLDEN") == "1":
        GOLDEN.parent.mkdir(exist_ok=True)
        GOLDEN.write_text(json.dumps(recorded, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    assert GOLDEN.exists(), "no golden file yet: run this test once with UPDATE_GOLDEN=1"
    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
    assert len(recorded["requests"]) == len(golden["requests"])
    for index, (now, before) in enumerate(zip(recorded["requests"], golden["requests"], strict=True)):
        assert now == before, f"request {index} sent to the model changed"
    assert recorded["results"] == golden["results"]
    assert recorded["streamed"] == golden["streamed"]


def test_the_golden_conversation_covers_each_course_path():
    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
    answered, followup, multipart, refused, streamed = golden["results"]
    assert not answered["refused"] and answered["pages"] == [40]
    assert not followup["refused"] and not multipart["refused"]
    assert refused["refused_by_gate"]
    assert golden["streamed"] and not streamed["refused"]
    assert any(r.get("stream") for r in golden["requests"])
