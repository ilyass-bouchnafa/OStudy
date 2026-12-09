"""Server logs: an id per request on every line, one line per answer, never the question."""

import json
import logging

import pytest
from fastapi.testclient import TestClient

import backend.main as main
from src import logging_setup
from src.generation import llm_chain
from src.generation.citation_guard import count_invalid_citations
from tests.conftest import make_chunk


@pytest.fixture
def json_logs(capsys):
    """Logs as JSON lines; set up in the test itself (pytest swaps stderr between setup and the test)."""
    def read():
        return [json.loads(line) for line in capsys.readouterr().err.splitlines() if line.startswith("{")]
    yield lambda: logging_setup.configure("INFO", "json"), read
    logging_setup.configure("INFO", "text")


def test_every_request_has_an_id_given_back_and_written_on_its_log_lines(json_logs):
    start, read = json_logs
    start()
    response = TestClient(main.app).get("/settings", headers={"X-Request-ID": "front-42"})
    assert response.headers["X-Request-ID"] == "front-42"
    line = next(entry for entry in read() if entry.get("path") == "/settings")
    assert line["request_id"] == "front-42" and line["status"] == 200 and line["level"] == "INFO"
    assert isinstance(line["duration_ms"], int)


@pytest.mark.parametrize("given", [None, "with spaces", "x" * 65, "<script>"])
def test_a_missing_or_odd_request_id_is_replaced(given):
    headers = {"X-Request-ID": given} if given else {}
    rid = TestClient(main.app).get("/settings", headers=headers).headers["X-Request-ID"]
    assert rid != given and len(rid) == 12 and rid.isalnum()


def test_the_requests_polled_by_the_interface_are_not_logged(caplog):
    caplog.set_level(logging.INFO, logger="ostudy.api")
    TestClient(main.app).get("/health")
    assert not [r for r in caplog.records if getattr(r, "path", None) == "/health"]


def test_citations_that_match_no_excerpt_are_counted():
    given = {"C1": {}, "C2": {}}
    assert count_invalid_citations("Vrai [C1]. Faux [C7]. Les deux [C2, C9].", given) == 2
    assert count_invalid_citations("Rien a signaler [C1][C2].", given) == 0


def test_each_answer_logs_its_steps_scores_and_citations_but_not_the_question(monkeypatch, fake_llm, caplog):
    from src.retrieval.query_planner import QueryPlan
    from src.retrieval.query_processor import RetrievalResult
    chunk = make_chunk("u1", "Le filtre median est un filtre non lineaire.", source="TI.pdf", page=12)

    async def retrieve(question, k, drive_ids=None, **options):
        return RetrievalResult(chunks=[dict(chunk)], plan=QueryPlan(standalone_question=question, language="fr"))

    monkeypatch.setattr(llm_chain, "advanced_retrieve_async", retrieve)
    monkeypatch.setattr(llm_chain, "rerank", lambda q, chunks, top_k: [{**c, "rerank_score": 5.0} for c in chunks])
    fake_llm.reply("Il est non lineaire [C1], et rapide [C4].")
    caplog.set_level(logging.INFO, logger=llm_chain.logger.name)
    TestClient(main.app).post("/chat", json={"message": "Le filtre median secret ?", "mode": "rag"})
    record = next(r for r in caplog.records if r.getMessage().startswith("rag answered"))
    assert record.best_rerank == 5.0 and record.invalid_citations == 1 and record.sources == 1
    assert set(record.timings_ms) >= {"retrieval_ms", "rerank_ms", "generation_ms", "total_ms"}
    assert all("secret" not in r.getMessage() for r in caplog.records)


def test_a_refusal_logs_the_best_score_that_was_too_low(monkeypatch, caplog):
    from src.retrieval.query_planner import QueryPlan
    from src.retrieval.query_processor import RetrievalResult
    chunk = make_chunk("u1", "Recette de la tarte aux pommes.", source="Cuisine.pdf", page=1)

    async def retrieve(question, k, drive_ids=None, **options):
        return RetrievalResult(chunks=[dict(chunk)], plan=QueryPlan(standalone_question=question, language="fr"))

    monkeypatch.setattr(llm_chain, "advanced_retrieve_async", retrieve)
    monkeypatch.setattr(llm_chain, "rerank", lambda q, chunks, top_k: [{**c, "rerank_score": -9.0} for c in chunks])
    caplog.set_level(logging.INFO, logger=llm_chain.logger.name)
    TestClient(main.app).post("/chat", json={"message": "Le TCP ?", "mode": "rag", "second_chance": False})
    record = next(r for r in caplog.records if r.getMessage().startswith("rag refused (gate)"))
    assert record.best_rerank == -9.0 and record.sources == 0
