import asyncio
import json

import pytest

from evaluation import report as report_module
from evaluation import run as runner
from src.generation import conversation_store, llm_chain


def _ref(drive_id, page, uid, score=1.0):
    return {"chunk_uid": uid, "drive_id": drive_id, "page": page, "score": 0.1, "rerank_score": score}


@pytest.fixture
def fake_pipeline(tmp_path, monkeypatch):
    """ask_async factice qui enregistre l'historique vu ; base de conversations temporaire."""
    monkeypatch.setattr(conversation_store, "DB_PATH", tmp_path / "conv.db")
    conversation_store.init_db()
    seen = {}

    async def fake_ask(question, thread_id, *, use_multi_query, use_hyde, with_trace):
        seen["history"] = [m.content for m in conversation_store.get_history(thread_id)]
        refuse = "Dijkstra" in question
        raw = "I cannot find this information in the provided documents." if refuse else \
            "Le filtre median supprime le bruit impulsionnel [C1]. Il preserve les contours [C2]."
        return {
            "answer": raw, "raw_contexts": ["ctx1", "ctx2"],
            "trace": {
                "candidates": [_ref("X", 9, "x"), _ref("A", 12, "a"), _ref("B", 3, "b")],
                "final_chunks": [_ref("A", 12, "a", 4.2), _ref("B", 3, "b", 1.0)],
                "raw_answer": raw, "context_ids": ["C1", "C2"],
                "timings_ms": {"retrieval_ms": 900, "rerank_ms": 300, "generation_ms": 1200, "total_ms": 2400},
                "usage": {"input_tokens": 3000, "output_tokens": 200, "total_tokens": 3200},
            },
        }

    monkeypatch.setattr(llm_chain, "ask_async", fake_ask)
    return seen


ANSWERABLE = {"id": "single_01", "type": "single", "lang": "fr", "question": "Le filtre median ?",
              "reference_answer": "...", "relevant": [{"drive_id": "A", "page": 12}]}
FOLLOWUP = {"id": "followup_01", "type": "followup", "lang": "fr", "question": "Et ses limites ?",
            "history": [{"role": "user", "content": "Qu'est-ce que le filtre median ?"},
                        {"role": "assistant", "content": "Un filtre non lineaire."}],
            "relevant": [{"drive_id": "A", "page": 12}]}
UNANSWERABLE = {"id": "unanswerable_01", "type": "unanswerable", "lang": "fr",
                "question": "Complexite de Dijkstra ?", "relevant": []}


def test_full_item_measures_retrieval_refusal_and_citations(fake_pipeline):
    result = asyncio.run(runner.evaluate_item(ANSWERABLE, runner.CONFIGS["baseline"], "run", use_judge=False))

    assert result["retrieval"]["mrr"] == 0.5             # page A en 2e position avant rerank
    assert result["retrieval_reranked"]["mrr"] == 1.0    # 1re apres rerank
    assert result["refused"] is False
    assert result["citations"]["invalid_rate"] == 0.0
    assert result["citations"]["cited_relevant"] == 0.5  # C1 -> A p.12 (pertinente), C2 -> B p.3
    assert result["best_rerank_score"] == 4.2


def test_followup_history_is_injected_in_an_isolated_thread(fake_pipeline):
    asyncio.run(runner.evaluate_item(FOLLOWUP, runner.CONFIGS["baseline"], "run", use_judge=False))
    assert fake_pipeline["history"] == ["Qu'est-ce que le filtre median ?", "Un filtre non lineaire."]


def test_summary_aggregates_refusals_and_types(fake_pipeline):
    results = [asyncio.run(runner.evaluate_item(i, runner.CONFIGS["baseline"], "run", use_judge=False))
               for i in (ANSWERABLE, UNANSWERABLE)]
    summary = runner.summarize(results)

    assert summary["refusal"]["refusal_recall"] == 1.0
    assert summary["refusal"]["false_refusal_rate"] == 0.0
    assert summary["by_type"]["unanswerable"]["refusal_rate"] == 1.0
    assert summary["latency_ms"]["total_ms"] == {"p50": 2400, "p95": 2400}
    assert summary["generation_tokens_mean"]["total_tokens"] == 3200


def test_errors_are_counted_not_fatal():
    summary = runner.summarize([{"id": "x", "type": "single", "lang": "fr", "error": "boom"}])
    assert summary["n_errors"] == 1


def test_rate_limit_errors_are_retried(monkeypatch):
    calls = []

    async def flaky():
        calls.append(1)
        if len(calls) < 3:
            raise RuntimeError("Error code: 429 - rate limit reached")
        return "ok"

    assert asyncio.run(runner._with_retry(flaky, wait_s=0)) == "ok"
    assert len(calls) == 3


def test_other_errors_are_not_retried():
    async def broken():
        raise ValueError("bad request")

    with pytest.raises(ValueError):
        asyncio.run(runner._with_retry(broken, wait_s=0))


def test_report_lists_runs_and_per_type_details(tmp_path, monkeypatch):
    monkeypatch.setattr(report_module, "RUNS_DIR", tmp_path)
    monkeypatch.setattr(report_module, "REPORT_PATH", tmp_path / "REPORT.md")
    summary = runner.summarize([{"id": "s", "type": "single", "lang": "fr",
                                 "retrieval": {"recall@10": 1.0, "mrr": 0.5}, "timings_ms": {"total_ms": 100}}])
    (tmp_path / "2026-10-27_0000_baseline.json").write_text(json.dumps({
        "run_id": "2026-10-27_0000_baseline", "config_name": "baseline",
        "settings": {"git_commit": "abc123"}, "dataset": {"sha256": "d1", "n_items": 1, "n_reviewed": 0},
        "summary": summary}), encoding="utf-8")

    text = report_module.write_report().read_text(encoding="utf-8")

    assert "`2026-10-27_0000_baseline` | abc123" in text
    assert "| single | 1 | 1.000 | 0.500 |" in text
