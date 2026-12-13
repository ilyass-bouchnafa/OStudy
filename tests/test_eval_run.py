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
    """Fake ask_async that records the history it sees; temporary conversations database."""
    monkeypatch.setattr(conversation_store, "DB_PATH", tmp_path / "conv.db")
    conversation_store.init_db()
    seen = {}

    async def fake_ask(question, thread_id, *, use_multi_query, use_hyde, use_rewrite, with_trace,
                       use_second_chance=True, mode="rag"):
        seen["history"] = [m.content for m in conversation_store.get_history(thread_id)]
        seen["mode"] = mode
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

    assert result["retrieval"]["mrr"] == 0.5             # page A comes second before the rerank
    assert result["retrieval_reranked"]["mrr"] == 1.0    # first after the rerank
    assert result["refused"] is False
    assert result["citations"]["invalid_rate"] == 0.0
    assert result["citations"]["cited_relevant"] == 0.5  # C1 -> A p.12 (relevant), C2 -> B p.3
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


def test_summary_measures_the_gate_and_the_second_chance(monkeypatch):
    import src.config
    monkeypatch.setattr(src.config, "REFUSAL_THRESHOLD", -2.25)
    base = {"lang": "fr", "plan": None, "timings_ms": {}}
    results = [
        {**base, "id": "a", "type": "single", "best_rerank_score": 1.4,
         "second_chance": {"question": "reworded", "related": True, "error": None, "best_score": 1.4, "used": True}},
        {**base, "id": "b", "type": "single", "best_rerank_score": -3.0,
         "second_chance": {"question": None, "related": False, "error": None, "best_score": None, "used": False}},
        {**base, "id": "c", "type": "unanswerable", "best_rerank_score": -5.0, "second_chance": None},
    ]
    summary = runner.summarize(results)
    assert summary["gate"]["false_refusal_rate"] == 0.5 and summary["gate"]["refusal_recall"] == 1.0
    assert summary["second_chance"] == {"called": 2, "rewritten": 1, "used": 1, "errors": 0}


def test_a_failed_second_chance_is_an_error_not_a_measure():
    from src.retrieval.second_chance import SecondChance
    runner._raise_if_second_chance_failed(None)
    runner._raise_if_second_chance_failed(SecondChance(related=False))
    with pytest.raises(RuntimeError, match="Connection error"):
        runner._raise_if_second_chance_failed(SecondChance(error="APIConnectionError: Connection error."))
    with pytest.raises(RuntimeError, match="429"):
        runner._raise_if_second_chance_failed({"error": "Error code: 429 - rate limit"})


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
    # a study-tool check also has a summary, but no test set: not an evaluation run
    (tmp_path / "2026-12-08_1004_study_check.json").write_text(json.dumps({"summary": {"asked": 4}}), encoding="utf-8")

    text = report_module.write_report().read_text(encoding="utf-8")

    assert "`2026-10-27_0000_baseline` | abc123" in text and "study_check" not in text
    assert "| single | 1 | 1.000 | 0.500 |" in text


def _write_dataset(path, ids):
    path.write_text("".join(json.dumps({"id": i, "type": "single", "lang": "fr", "question": "q",
                                        "relevant": [{"drive_id": "A", "page": 1}]}) + "\n" for i in ids),
                    encoding="utf-8")


@pytest.fixture
def tmp_runs(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(runner, "_settings_snapshot", lambda: {"git_commit": "test"})
    dataset = tmp_path / "dataset.jsonl"
    _write_dataset(dataset, ["q1", "q2", "q3"])
    return dataset


def _fake_item(fail_on=None, error=None):
    async def fake(item, config, run_id, use_judge):
        if item["id"] == fail_on:
            raise error
        return {"id": item["id"], "type": "single", "lang": "fr", "timings_ms": {"total_ms": 1}}
    return fake


def test_daily_quota_stops_the_run_and_resume_finishes_it(tmp_runs, monkeypatch):
    monkeypatch.setattr(runner, "evaluate_item", _fake_item("q2", runner.DailyQuotaExhausted("TPD")))
    path = asyncio.run(runner.run("baseline", False, None, None, None, dataset_path=tmp_runs))
    report = json.loads(path.read_text(encoding="utf-8"))
    assert [i["id"] for i in report["items"]] == ["q1"]          # no cascade of errors
    assert report["complete"] is False and "quota" in report["stopped_reason"]

    monkeypatch.setattr(runner, "evaluate_item", _fake_item())
    asyncio.run(runner.run("baseline", False, None, None, path, dataset_path=tmp_runs,
                           model="openrouter:openai/gpt-oss-20b"))
    report = json.loads(path.read_text(encoding="utf-8"))
    assert [i["id"] for i in report["items"]] == ["q1", "q2", "q3"]
    assert report["complete"] is True and "stopped_reason" not in report
    # The host that finished the run is kept with the results
    assert [r["llm"] for r in report["resumes"]] == ["openrouter:openai/gpt-oss-20b"]


def test_judge_daily_quota_also_stops_the_run(tmp_runs, monkeypatch):
    # The judge is called outside _with_retry: its daily quota error arrives raw;
    # it must stop the run, not mark all the next items as errors (wasted quota of
    # the generator)
    tpd = RuntimeError("Error code: 429 - Rate limit reached for model `openai/gpt-oss-120b` "
                       "on tokens per day (TPD): Limit 200000")
    monkeypatch.setattr(runner, "evaluate_item", _fake_item("q2", tpd))
    path = asyncio.run(runner.run("baseline", True, None, None, None, dataset_path=tmp_runs))
    report = json.loads(path.read_text(encoding="utf-8"))
    assert [i["id"] for i in report["items"]] == ["q1"]
    assert report["complete"] is False and "quota" in report["stopped_reason"]


def test_resume_retries_items_that_failed(tmp_runs, monkeypatch):
    monkeypatch.setattr(runner, "evaluate_item", _fake_item("q2", RuntimeError("boom")))
    path = asyncio.run(runner.run("baseline", False, None, None, None, dataset_path=tmp_runs))
    assert json.loads(path.read_text(encoding="utf-8"))["summary"]["n_errors"] == 1

    monkeypatch.setattr(runner, "evaluate_item", _fake_item())
    asyncio.run(runner.run("baseline", False, None, None, path, dataset_path=tmp_runs))
    report = json.loads(path.read_text(encoding="utf-8"))
    assert report["summary"]["n_errors"] == 0 and len(report["items"]) == 3


def test_no_credit_left_stops_the_run_like_the_daily_quota():
    assert runner._is_daily_quota(RuntimeError("Error code: 402 - This request requires more credits"))
    assert not runner._is_daily_quota(RuntimeError("Error code: 500 - upstream error"))


def test_a_tutor_history_is_replayed_with_the_state_and_passages_the_application_saves(monkeypatch, tmp_path):
    from src.generation import conversation_store
    from src.retrieval import qdrant_store
    monkeypatch.setattr(conversation_store, "DB_PATH", tmp_path / "run.conversations.db")
    conversation_store.init_db()
    def page(uid, p):
        return {"text": "t", "metadata": {"chunk_uid": uid, "drive_id": "A", "page": p}}

    monkeypatch.setattr(qdrant_store, "get_file_chunks", lambda ids: [page("A_p12_c0", 12), page("A_p13_c0", 13)])
    seen = {}

    async def ask_async(question, thread_id, **kwargs):
        seen["turn"] = conversation_store.last_tutor_turn(thread_id)
        raise RuntimeError("stop")

    from src.generation import llm_chain
    monkeypatch.setattr(llm_chain, "ask_async", ask_async)
    item = {**TUTOR_ITEM, "type": "simpler", "question": "Plus simple ?",
            "history": [{"role": "user", "content": "Le filtre median ?"},
                        {"role": "assistant", "content": "Il prend la valeur du milieu."}]}
    with pytest.raises(RuntimeError):
        asyncio.run(runner.evaluate_item(item, {**runner.CONFIGS["tutor"], "generate": True}, "run", False))
    assert seen["turn"]["context"] == [{"chunk_uid": "A_p12_c0", "drive_id": "A", "page": 12}]
    assert seen["turn"]["state"] == {"language": "fr", "topic": "Le filtre median ?"}
    assert seen["turn"]["question"] == "Le filtre median ?"
    assert seen["turn"]["segments"] == []

    # A question put to the student, or an exercise marked "asks": saved as the application saves it
    for last in ({"role": "assistant", "content": "Quelle valeur prend-il ?"},
                 {"role": "assistant", "content": "Code le mot OUI.", "asks": True}):
        item = {**TUTOR_ITEM, "id": f"x{len(last)}", "type": "answer_check", "question": "Y",
                "history": [{"role": "user", "content": "Le filtre median ?"}, last]}
        with pytest.raises(RuntimeError):
            asyncio.run(runner.evaluate_item(item, {**runner.CONFIGS["tutor"], "generate": True}, "run", False))
        assert seen["turn"]["state"]["awaiting_answer"] is True
        assert seen["turn"]["segments"] == [{"kind": "ask", "text": last["content"]}]


def test_daily_quota_is_not_retried():
    calls = []

    async def exhausted():
        calls.append(1)
        raise RuntimeError("Error code: 429 - Rate limit reached on tokens per day (TPD): Limit 200000")

    with pytest.raises(runner.DailyQuotaExhausted):
        asyncio.run(runner._with_retry(exhausted, wait_s=0))
    assert len(calls) == 1


TUTOR_ITEM = {"id": "tutor_mixed_01", "type": "mixed", "lang": "fr", "question": "Le filtre median, et le CNN ?",
              "expected_intent": "question", "expected_verdict": ["partial", "not_in_course"],
              "relevant": [{"drive_id": "A", "page": 12}]}


def test_the_tutor_config_reads_its_own_test_set_and_compares_verdict_and_intent(fake_pipeline, monkeypatch):
    async def fake_tutor(question, thread_id, **options):
        out = await fake_ask(question, thread_id, **options)
        out["trace"]["plan"] = {"intent": "question", "llm_called": True, "rewritten": False}
        return {**out, "verdict": "partial", "policy": "partial",
                "answer_for_eval": "Le filtre median.", "segments": [{"kind": "course", "text": "Le filtre median"},
                                                                     {"kind": "general", "text": "Un CNN..."}]}
    fake_ask = llm_chain.ask_async
    monkeypatch.setattr(llm_chain, "ask_async", fake_tutor)
    judged = []
    monkeypatch.setattr(runner, "judge", lambda item, answer, contexts: judged.append(answer) or {"faithfulness": 1.0})
    monkeypatch.setattr(runner, "tutor_judge", lambda item, out: {"must_include": 0.5, "leaked": 0.0,
                                                                  "contradiction": 0.0})

    assert runner.CONFIGS["tutor"]["dataset"] == "dataset_tutor.jsonl"
    result = asyncio.run(runner.evaluate_item(TUTOR_ITEM, runner.CONFIGS["tutor"], "run", use_judge=True))

    assert fake_pipeline["mode"] == "tutor"
    assert result["tutor"] == {"verdict": "partial", "policy": "partial", "intent": "question",
                               "blocks": ["course", "general"], "verdict_ok": 1.0, "intent_ok": 1.0, "general": 1.0,
                               "rung": None, "rung_ok": None}
    assert judged == ["Le filtre median."]     # the course block only, never the general explanation
    summary = runner.summarize([result])
    assert summary["tutor"]["verdict_accuracy"] == 1.0 and summary["tutor"]["verdicts"] == {"partial": 1}
    assert summary["tutor"]["judge"]["must_include"] == 0.5 and summary["tutor"]["judge"]["leak_rate"] == 0.0


def test_a_tutor_answer_without_course_block_is_not_judged(fake_pipeline, monkeypatch):
    async def off_course(question, thread_id, **options):
        out = await fake_ask(question, thread_id, **options)
        return {**out, "verdict": "not_in_course", "policy": "off_course",
                "answer_for_eval": "Un CNN...", "segments": [{"kind": "general", "text": "Un CNN..."}]}
    fake_ask = llm_chain.ask_async
    monkeypatch.setattr(llm_chain, "ask_async", off_course)
    monkeypatch.setattr(runner, "judge", lambda *a: pytest.fail("judged"))
    monkeypatch.setattr(runner, "tutor_judge", lambda item, out: {})

    result = asyncio.run(runner.evaluate_item({**TUTOR_ITEM, "expected_verdict": "partial"}, runner.CONFIGS["tutor"],
                                              "run", use_judge=True))
    assert "judge" not in result and result["tutor"]["verdict_ok"] == 0.0



def test_the_tutor_judge_reads_every_block_and_scores_what_the_answer_must_and_must_not_say(monkeypatch):
    from evaluation import llm as judge_llm
    prompts = []
    monkeypatch.setattr(judge_llm, "chat_json", lambda system, user, **kw: prompts.append(user) or {
        "must_include": [True, False], "must_not_include": [True], "contradiction": True, "extra": False})
    item = {"id": "x", "type": "answer_check", "question": "J'ai trouve 12, c'est bon ?", "expected_correct": False,
            "must_include": ["le resultat est 15", "erreur de signe"], "must_not_include": ["la solution complete"],
            "history": [{"role": "user", "content": "Exercice 3"}]}
    out = {"segments": [{"kind": "course", "text": "Le cours dit [C1]."}, {"kind": "general", "text": "En general..."}]}
    scores = runner.tutor_judge(item, out)
    assert scores == {"must_include": 0.5, "leaked": 1.0, "contradiction": 1.0, "course_followed": None,
                      "check_ok": 1.0}                         # "wrong" was expected, and said
    assert "[COURSE] Le cours dit [C1]." in prompts[0] and "[GENERAL] En general..." in prompts[0]
    assert "Exercice 3" in prompts[0]
    # a short or missing list from the judge is not counted, rather than miscounted
    monkeypatch.setattr(judge_llm, "chat_json", lambda *a, **kw: {"must_include": [True]})
    assert runner.tutor_judge(item, {"segments": [{"kind": "course", "text": "x"}]})["must_include"] is None
    assert runner.tutor_judge(item, {"segments": []}) == {}


def test_the_rung_reached_is_compared_with_the_expected_one():
    item = {**TUTOR_ITEM, "type": "exercise_first", "expected_rung": 1, "expected_verdict": None}
    assert runner.tutor_scores(item, {"tutor_state": {"rung": 1}})["rung_ok"] == 1.0
    assert runner.tutor_scores(item, {"tutor_state": {"rung": 3}})["rung_ok"] == 0.0


def test_a_tutor_answer_measured_before_its_fidelity_was_judged_is_judged_from_what_was_saved(tmp_path, monkeypatch):
    from src.generation import conversation_store
    from src.retrieval import qdrant_store
    monkeypatch.setattr(conversation_store, "DB_PATH", tmp_path / "run.conversations.db")
    conversation_store.init_db()
    conversation_store.append_message("run:tutor_mixed_01", "ai", "Le filtre median [Cours.pdf, Page 12]. Un CNN...",
                                      mode="tutor", course_text="Le filtre median [Cours.pdf, Page 12].",
                                      context=[{"chunk_uid": "A_p12_c0", "drive_id": "A", "page": 12}])
    monkeypatch.setattr(qdrant_store, "get_chunks_by_uid", lambda uids: [{"text": f"texte de {u}"} for u in uids])
    seen = []
    monkeypatch.setattr(runner, "judge", lambda item, answer, contexts: seen.append((answer, contexts))
                        or {"faithfulness": 1.0})
    result = {"id": "tutor_mixed_01", "tutor": {"blocks": ["course", "general"]}}

    assert runner._needs_course_judge(result)
    runner.judge_saved_course(TUTOR_ITEM, result, "run:tutor_mixed_01")
    assert seen == [("Le filtre median .", ["texte de A_p12_c0"])]    # the course block only, its exact passages
    assert result["judge"] == {"faithfulness": 1.0} and not runner._needs_course_judge(result)
    assert not runner._needs_course_judge({"tutor": {"blocks": ["general"]}})


def test_passages_read_again_without_a_score_are_still_measured(fake_pipeline, monkeypatch):
    """A tutor move takes up the previous answer's passages, which are not ranked again."""
    scored = llm_chain.ask_async

    async def unranked(*args, **kwargs):
        result = await scored(*args, **kwargs)
        result["trace"]["final_chunks"] = [_ref("A", 12, "a", None), _ref("B", 3, "b", None)]
        return result

    monkeypatch.setattr(llm_chain, "ask_async", unranked)
    result = asyncio.run(runner.evaluate_item(ANSWERABLE, runner.CONFIGS["baseline"], "run", use_judge=False))
    assert "error" not in result and result["best_rerank_score"] is None
