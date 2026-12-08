"""A summary, revision sheet or mind map of the whole course: quick (passages across it) or full (notes piece by piece, kept)."""

import asyncio

import httpx
import openai
import pytest
from fastapi.testclient import TestClient

import backend.main as main
from src.generation import conversation_store, study
from src.ingestion import file_registry
from tests.conftest import make_chunk

LONG = "Le processus passe de l'état prêt à l'état élu quand l'ordonnanceur lui donne le processeur. "


@pytest.fixture
def client():
    return TestClient(main.app)


@pytest.fixture
def course(monkeypatch):
    """Two files of one folder: Chap1 (pages 1–4) and Chap2 (pages 1–2), read in pieces of ~2 pages."""
    for drive_id, name in (("c1", "Chap1.pdf"), ("c2", "Chap2.pdf")):
        file_registry.record({"id": drive_id, "name": name, "path": f"SE/{name}", "format": "pdf", "modifiedTime": "t"},
                             n_chunks=1)
    conversation_store.set_scope("t1", [{"type": "folder", "id": "SE", "name": "SE"}])
    chunks = {"c1": [make_chunk(f"a{p}", f"{LONG} (page {p})", source="Chap1.pdf", drive_id="c1", page=p,
                                drive_path="SE/Chap1.pdf") for p in range(1, 5)],
              "c2": [make_chunk(f"b{p}", f"{LONG} (chap 2, page {p})", source="Chap2.pdf", drive_id="c2", page=p,
                                drive_path="SE/Chap2.pdf") for p in range(1, 3)]}
    monkeypatch.setattr(study.qdrant_store, "get_file_chunks",
                        lambda drive_ids: [c for d in sorted(drive_ids) for c in chunks[d]])
    monkeypatch.setattr(study, "DIGEST_CHARS", 2 * len(chunks["c2"][0]["text"]) + 10)
    monkeypatch.setattr(study, "STUDY_CONTEXT_CHARS", 3 * len(chunks["c2"][0]["text"]) + 10)
    return chunks


NOTES = {"notes": [{"text": "L'ordonnanceur choisit le processus élu.", "source": "C1"},
                   {"text": "Un processus prêt attend le processeur.", "source": "C2"}]}
SUMMARY = "Le cours décrit les états d'un processus [C1]. L'ordonnanceur élit un processus prêt [C2]."


def test_a_full_summary_reads_every_piece_once_then_from_the_kept_notes(client, fake_llm, course):
    plan = client.post("/study/plan", json={"thread_id": "t1"}).json()
    assert [(p["file"], p["pages"], p["cached"]) for p in plan["pieces"]] == [
        ("Chap1.pdf", "p. 1–2", False), ("Chap1.pdf", "p. 3–4", False), ("Chap2.pdf", "p. 1–2", False)]
    assert plan["pages_total"] == 6

    fake_llm.reply(NOTES)
    for piece in plan["pieces"]:
        assert client.post("/study/read", json={"thread_id": "t1", "key": piece["key"]}).json()["cached"] is True
    assert len(fake_llm.requests) == 3
    assert all(p["cached"] for p in client.post("/study/plan", json={"thread_id": "t1"}).json()["pieces"])

    fake_llm.reply(SUMMARY)
    fake_llm.requests.clear()
    body = client.post("/study", json={"thread_id": "t1", "skill": "summary", "depth": "full"}).json()
    assert len(fake_llm.requests) == 1                                 # the notes were kept: no reading again
    prompt = fake_llm.prompts[0]
    assert "L'ordonnanceur choisit le processus élu." in prompt and LONG.strip() not in prompt
    coverage = body["study"]["coverage"]
    assert coverage["depth"] == "full" and coverage["pages_read"] == coverage["pages_total"] == 6
    assert "part" not in body["title"]
    assert {s["file"] for s in body["sources"]} == {"Chap1.pdf"}        # the notes cite the real pages


def test_a_full_summary_without_a_plan_reads_what_it_needs(client, fake_llm, course):
    fake_llm.reply(NOTES, NOTES, NOTES, SUMMARY)
    body = client.post("/study", json={"thread_id": "t1", "skill": "sheet", "depth": "full"}).json()
    assert len(fake_llm.requests) == 4 and body["study"]["coverage"]["depth"] == "full"


def test_a_quick_summary_takes_passages_across_the_whole_course_in_one_call(client, fake_llm, course):
    fake_llm.reply(SUMMARY)
    body = client.post("/study", json={"thread_id": "t1", "skill": "summary"}).json()
    assert len(fake_llm.requests) == 1
    coverage = body["study"]["coverage"]
    assert coverage["depth"] == "quick" and coverage["pages_read"] < coverage["pages_total"] == 6
    assert "part" not in body["title"]
    assert "(chap 2" in fake_llm.prompts[0]                              # not only the start of the course


def test_a_course_that_fits_in_one_reading_is_read_in_full_at_once(client, fake_llm, course, monkeypatch):
    monkeypatch.setattr(study, "STUDY_CONTEXT_CHARS", 100_000)
    fake_llm.reply(SUMMARY)
    coverage = client.post("/study", json={"thread_id": "t1", "skill": "summary"}).json()["study"]["coverage"]
    assert len(fake_llm.requests) == 1 and fake_llm.prompts[0].count("<document ") == 6
    assert coverage["depth"] == "full" and coverage["pages_read"] == coverage["pages_total"] == 6


def test_a_piece_of_documents_that_changed_is_refused(client, fake_llm, course):
    assert client.post("/study/read", json={"thread_id": "t1", "key": "gone"}).status_code == 422


def test_notes_of_one_page_go_together_and_too_many_are_left_out_evenly():
    meta = lambda page: {"drive_id": "c1", "source": "Chap1.pdf", "page": page}   # noqa: E731
    notes = [[{"text": f"note {i}", "metadata": meta(i // 2)} for i in range(8)], [{"text": "other", "metadata": meta(9)}]]
    passages = study.notes_as_passages(notes)
    assert [p["text"] for p in passages] == ["note 0\nnote 1", "note 2\nnote 3", "note 4\nnote 5", "note 6\nnote 7", "other"]
    trimmed = study.notes_as_passages(notes, budget=30)
    texts = "\n".join(p["text"] for p in trimmed)
    assert "note 0" in texts and "note 7" not in texts and "other" in texts         # every piece keeps a voice
    assert len(texts.split("\n")) < 9


def _rate_limit(message):
    response = httpx.Response(429, request=httpx.Request("POST", "https://x"), headers={"retry-after": "0"})
    return openai.RateLimitError(message, response=response, body=None)


def test_a_per_minute_limit_is_waited_for_a_daily_quota_is_not(monkeypatch):
    calls = []

    async def chat(role, messages, **options):
        calls.append(role)
        if len(calls) == 1:
            raise _rate_limit("Rate limit reached: tokens per minute (TPM)")
        return "done"
    monkeypatch.setattr(study.client, "chat", chat)
    assert asyncio.run(study._chat_waiting([])) == "done" and len(calls) == 2

    async def daily(role, messages, **options):
        raise _rate_limit("Rate limit reached: tokens per day (TPD)")
    monkeypatch.setattr(study.client, "chat", daily)
    with pytest.raises(openai.RateLimitError):
        asyncio.run(study._chat_waiting([]))


def _too_large():
    response = httpx.Response(413, request=httpx.Request("POST", "https://x"))
    return openai.APIStatusError("Request too large for model: tokens per minute (TPM): Limit 8000, Requested 8083",
                                 response=response, body=None)


def test_a_piece_refused_as_too_large_is_read_in_two_halves(client, fake_llm, course):
    # The first piece (2 pages) is refused: each page on its own, then the other pieces and the writing
    fake_llm.reply(_too_large(), NOTES, NOTES, NOTES, NOTES, SUMMARY)
    body = client.post("/study", json={"thread_id": "t1", "skill": "summary", "depth": "full"}).json()
    assert len(fake_llm.requests) == 6 and body["study"]["coverage"]["depth"] == "full"
    halves = fake_llm.prompts[1:3]
    assert "(page 1)" in halves[0] and "(page 2)" not in halves[0] and "(page 2)" in halves[1]


def test_the_writing_refused_as_too_large_starts_again_from_fewer_notes(client, fake_llm, course, monkeypatch):
    many = {"notes": [{"text": f"Note {i} : l'ordonnanceur élit un processus prêt.", "source": "C1"} for i in range(20)]}
    monkeypatch.setattr(study, "NOTES_CHARS", 1_500)
    monkeypatch.setattr(study, "NOTES_CHARS_MIN", 600)
    fake_llm.reply(many, many, many, _too_large(), SUMMARY)
    body = client.post("/study", json={"thread_id": "t1", "skill": "summary", "depth": "full"}).json()
    assert len(fake_llm.requests) == 5 and body["study"]["coverage"]["depth"] == "full"
    assert len(fake_llm.prompts[4]) < len(fake_llm.prompts[3])


def test_a_refusal_as_too_large_is_not_retried_forever(client, fake_llm, course, monkeypatch):
    monkeypatch.setattr(study, "NOTES_CHARS", 1_500)
    monkeypatch.setattr(study, "NOTES_CHARS_MIN", 1_000)
    fake_llm.reply(NOTES, NOTES, NOTES, _too_large(), _too_large(), _too_large())
    response = client.post("/study", json={"thread_id": "t1", "skill": "summary", "depth": "full"})
    assert response.status_code >= 400 and len(fake_llm.requests) == 5
