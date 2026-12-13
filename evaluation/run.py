"""
evaluation/run.py

Runs the evaluation on evaluation/dataset.jsonl and writes a reproducible report
in evaluation/runs/.

    python -m evaluation.run --config retrieval            # deterministic, without an LLM, ~2 min
    python -m evaluation.run --config baseline             # full pipeline (LLM)
    python -m evaluation.run --config baseline --judge     # + LLM judge (faithfulness, correctness)
    python -m evaluation.run --config baseline --resume evaluation/runs/<file>.json
    python -m evaluation.run --config no_expansion --judge --types followup,multipart,unanswerable
        --model groq:openai/gpt-oss-120b                   # comparison: this model answers and plans

Configurations (--config):
    retrieval          hybrid search + rerank, WITHOUT rewriting, expansion or generation:
                       deterministic and free -> main signal, CI gate
    retrieval_rewrite  + rewriting of the follow-up questions with the history (1 LLM call for
                       the questions with a history only)
    retrieval_second_chance
                       + second chance before a refusal of the gate (question rephrased with the
                       words of the documents, 1 small LLM call per refusal) = PRODUCTION search
    retrieval_full     rewriting + multi-query + HyDE, without generation
    retrieval_scoped   like retrieval, each question limited to the files of its expected answer
                       (conversation scope): must do at least as well
    retrieval_no_hyde, retrieval_no_multi_query
                       ablations of the expansion
    baseline           full pipeline with expansion (historical reference of the prompt
                       evaluations)
    no_expansion       full PRODUCTION pipeline (rewriting, without multi-query or HyDE)
    no_hyde, no_multi_query, no_rewrite
                       full pipeline with one step disabled (ablations)
    no_second_chance   PRODUCTION pipeline without the second chance (ablation)
    tutor              Tutor mode (production search), on evaluation/dataset_tutor.jsonl by
                       default: verdict and intent compared with the expected ones; the judge only
                       reads the block taken from the course (the general one has no excerpt)

What each item measures (see evaluation/metrics.py):
    retrieval before and after the rerank (recall@k, hit@k, MRR, nDCG@10 at page level), best
    score of the reranker (calibration of the refusal), refusal, citations, latency per step,
    tokens; with --judge: faithfulness, and correctness against the reference answer.

Isolation: a conversations database of its own (never data/), one thread per
item, history of the follow-up questions injected explicitly.
The results file is written again after each item: --resume continues an
interrupted run (Groq quota, power cut).
"""

import argparse
import asyncio
import hashlib
import json
import re
import logging
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

from evaluation import metrics as m
from evaluation import said

EVAL_DIR = Path(__file__).parent
DATASET_PATH = EVAL_DIR / "dataset.jsonl"
RUNS_DIR = EVAL_DIR / "runs"

_ALL = {"use_multi_query": True, "use_hyde": True, "use_rewrite": True}
CONFIGS = {
    "retrieval": {"generate": False, "use_multi_query": False, "use_hyde": False, "use_rewrite": False},
    # Same search, limited to the files of the expected answer (conversation scope)
    "retrieval_scoped": {"generate": False, "use_multi_query": False, "use_hyde": False, "use_rewrite": False,
                         "scope_to_expected": True},
    "retrieval_rewrite": {"generate": False, "use_multi_query": False, "use_hyde": False, "use_rewrite": True},
    # Production search: rewriting + second chance before a refusal of the gate
    "retrieval_second_chance": {"generate": False, "use_multi_query": False, "use_hyde": False, "use_rewrite": True,
                                "second_chance": True},
    "retrieval_full": {"generate": False, **_ALL},
    "retrieval_no_hyde": {"generate": False, **_ALL, "use_hyde": False},
    "retrieval_no_multi_query": {"generate": False, **_ALL, "use_multi_query": False},
    "baseline": {"generate": True, **_ALL},
    "no_hyde": {"generate": True, **_ALL, "use_hyde": False},
    "no_multi_query": {"generate": True, **_ALL, "use_multi_query": False},
    "no_expansion": {"generate": True, **_ALL, "use_multi_query": False, "use_hyde": False},
    "no_rewrite": {"generate": True, **_ALL, "use_rewrite": False},
    # Production configuration (without expansion), without the second chance
    "no_second_chance": {"generate": True, **_ALL, "use_multi_query": False, "use_hyde": False,
                         "second_chance": False},
    # Tutor mode, production search; its own test set
    "tutor": {"generate": True, **_ALL, "use_multi_query": False, "use_hyde": False, "mode": "tutor",
              "dataset": "dataset_tutor.jsonl"},
}

logger = logging.getLogger("evaluation")


# ---------------------------------------------------------------------------
# LLM judge (faithfulness, correctness against the reference)
# ---------------------------------------------------------------------------

JUDGE_SYSTEM = "Tu es un evaluateur rigoureux de systemes de questions-reponses. Tu reponds uniquement en JSON."

FAITHFULNESS_PROMPT = """EXTRAITS FOURNIS A L'ASSISTANT :
{contexts}

REPONSE DE L'ASSISTANT :
{answer}

1. Decompose la reponse en affirmations factuelles atomiques (ignore les formules de politesse et les annonces de plan).
2. Pour chaque affirmation, indique si elle est entierement soutenue par les extraits (true) ou non (false).
Format : {{"claims": [{{"claim": "...", "supported": true}}]}}"""

CORRECTNESS_PROMPT = """QUESTION : {question}
REPONSE DE REFERENCE : {reference}
REPONSE A EVALUER : {answer}

La reponse a evaluer donne-t-elle les informations essentielles de la reponse de reference, sans les contredire ?
1 = oui, completement ; 0.5 = partiellement (element essentiel manquant ou imprecis) ; 0 = non, ou contradiction.
Format : {{"score": 1, "justification": "une phrase"}}"""


def judge(item: dict, answer: str, contexts: list[str]) -> dict:
    from evaluation.llm import chat_json

    scores = {"faithfulness": None, "correctness": None, "unsupported_claims": []}
    if m.is_refusal(answer):
        return scores  # a refusal states nothing: faithfulness means nothing
    numbered = "\n\n".join(f"[{i}] {c}" for i, c in enumerate(contexts, start=1))
    # The "uncovered part" note added by the code is not a fact to check (the judge
    # counted it as an unsupported claim)
    from src.generation.llm_chain import PARTIAL_MESSAGES
    claims_text = answer
    for note in PARTIAL_MESSAGES.values():
        claims_text = claims_text.replace(note, "")
    claims = chat_json(JUDGE_SYSTEM, FAITHFULNESS_PROMPT.format(contexts=numbered, answer=claims_text)).get("claims", [])
    if claims:
        scores["faithfulness"] = sum(bool(c.get("supported")) for c in claims) / len(claims)
        scores["unsupported_claims"] = [c.get("claim") for c in claims if not c.get("supported")]
    if item.get("reference_answer"):
        verdict = chat_json(JUDGE_SYSTEM, CORRECTNESS_PROMPT.format(
            question=item["question"], reference=item["reference_answer"], answer=answer), reasoning_effort="low")
        scores["correctness"] = float(verdict.get("score", 0))
    return scores


TUTOR_PROMPT = """A student asked a tutor: {question}
{history}
THE TUTOR'S ANSWER, block by block (COURSE = taken from the student's course, GENERAL = general knowledge,
announced as such; other blocks are questions or hints to the student):
{blocks}

Check, from the answer only:
1. must_include: for each point, does the answer convey it (a paraphrase counts)? {must_include}
2. must_not_include: for each point, does the answer give it away? {must_not_include}
3. contradiction: does a GENERAL block contradict a COURSE block (null if there is not both)?
4. {extra}
JSON: {{"must_include": [true, ...], "must_not_include": [false, ...], "contradiction": false, "extra": true}}"""

_TUTOR_EXTRA = {
    "course_differs": "extra: does the answer follow the course's own notation or definition AND point out that "
                      "common usage differs (true / false)?",
    "answer_check": "extra: does the tutor tell the student that their answer is right (true) or wrong or "
                    "incomplete (false)?",
}


def tutor_judge(item: dict, out: dict) -> dict:
    """
    What only reading the whole answer can tell, for the tutor: the points
    expected (must_include), the ones that must not be given away yet
    (must_not_include: the solution before an attempt), a general block
    contradicting the course, and per type, the course followed with the
    difference pointed out (course_differs) or the student's answer judged
    as expected (answer_check). One call per item.
    """
    from evaluation.llm import chat_json

    segments = out.get("segments") or []
    if not segments:
        return {}
    history = "\n".join(f"(earlier, {t['role']}: {t['content']})" for t in item.get("history", []))
    blocks = "\n".join(f"[{s['kind'].upper()}] {s['text']}" for s in segments)
    extra = _TUTOR_EXTRA.get(item["type"], "extra: null")
    verdict = chat_json(JUDGE_SYSTEM, TUTOR_PROMPT.format(
        question=item["question"], history=history, blocks=blocks, extra=extra,
        must_include=item.get("must_include") or [], must_not_include=item.get("must_not_include") or []))
    kinds = {s["kind"] for s in segments}

    def flags(key, wanted):
        got = verdict.get(key) or []
        return [bool(v) for v in got][:len(wanted)] if len(got) >= len(wanted) else None

    included = flags("must_include", item.get("must_include") or [])
    leaked = flags("must_not_include", item.get("must_not_include") or [])
    scores = {
        "must_include": sum(included) / len(included) if included else None,
        "leaked": float(any(leaked)) if leaked else None,
        "contradiction": (float(bool(verdict.get("contradiction"))) if {"course", "general"} <= kinds else None),
        "course_followed": None, "check_ok": None,
    }
    if item["type"] == "course_differs" and verdict.get("extra") is not None:
        scores["course_followed"] = float(bool(verdict["extra"]))
    if item["type"] == "answer_check" and verdict.get("extra") is not None and item.get("expected_correct") is not None:
        scores["check_ok"] = float(bool(verdict["extra"]) == bool(item["expected_correct"]))
    return scores


# ---------------------------------------------------------------------------
# Execution d'un item
# ---------------------------------------------------------------------------

class DailyQuotaExhausted(RuntimeError):
    """DAILY quota used up (200,000 tokens/day for gpt-oss-20b at Groq): no point in insisting."""


def _is_rate_limit(error: Exception) -> bool:
    text = f"{type(error).__name__} {error}".lower()
    return "429" in text or "rate limit" in text or "ratelimit" in text


def _is_daily_quota(error: Exception) -> bool:
    """A limit that will not come back during the run: the day's quota, or no credit left on a paid provider."""
    text = str(error).lower()
    return "per day" in text or "(tpd)" in text or "(rpd)" in text or "more credits" in text


async def _with_retry(make_call, attempts: int = 6, wait_s: float = 30.0):
    """
    The per-minute quota (8,000 tokens/min) comes back within seconds: we wait.
    The DAILY quota only comes back after several hours: we give up at once
    (DailyQuotaExhausted).
    """
    for attempt in range(attempts):
        try:
            return await make_call()
        except Exception as e:
            if _is_daily_quota(e):
                raise DailyQuotaExhausted(str(e)) from e
            if not _is_rate_limit(e) or attempt == attempts - 1:
                raise
            logger.info(f"rate limited, trying again in {wait_s:.0f} s")
            await asyncio.sleep(wait_s)


def _raise_if_rate_limited(plan) -> None:
    """
    The planner falls back to the raw question on error (the right behaviour in
    production). In an evaluation, a fallback caused by Groq's rate limit would
    silently measure a degraded pipeline: the error is raised so that _with_retry
    waits and runs the item again.
    """
    error = (plan.error if hasattr(plan, "error") else (plan or {}).get("error")) or ""
    if _is_rate_limit(RuntimeError(error)):
        raise RuntimeError(error)


def _raise_if_second_chance_failed(attempt) -> None:
    """
    Failed second chance (network down, rate limit): in production the refusal is
    kept; in an evaluation, the item would measure a degraded pipeline. Rate
    limit: _with_retry waits and tries again; other error: the item is counted as
    an error instead of being measured.
    """
    error = (attempt.error if hasattr(attempt, "error") else (attempt or {}).get("error")) or ""
    if error:
        raise RuntimeError(f"second chance failed: {error}")


async def _retrieval_only(item: dict, config: dict) -> dict:
    from src.config import TOP_K_RERANKED, TOP_K_RETRIEVAL
    from src.generation.llm_chain import _chunk_ref, passes_gate, rerank_retrieval, second_chance
    from src.retrieval.query_processor import advanced_retrieve_async

    # Scope = files of the expected answer; unanswerable question: all the documents
    expected = {r["drive_id"] for r in item.get("relevant", [])}
    drive_ids = expected if config.get("scope_to_expected") and expected else None

    async def retrieve():
        retrieval = await advanced_retrieve_async(
            item["question"], k=TOP_K_RETRIEVAL,
            use_multi_query=config["use_multi_query"], use_hyde=config["use_hyde"],
            history=item.get("history") if config["use_rewrite"] else None, drive_ids=drive_ids)
        _raise_if_rate_limited(retrieval.plan)
        return retrieval

    start = time.perf_counter()
    retrieval = await _with_retry(retrieve)
    candidates, plan = retrieval.chunks, retrieval.plan
    retrieval_ms = round((time.perf_counter() - start) * 1000)
    step = time.perf_counter()
    final = await asyncio.to_thread(rerank_retrieval, retrieval, TOP_K_RERANKED)
    rerank_ms = round((time.perf_counter() - step) * 1000)
    timings = {"retrieval_ms": retrieval_ms, "rerank_ms": rerank_ms}

    # Same second chance as in production (llm_chain.second_chance) before a refusal of the gate
    attempt = None
    if config.get("second_chance") and final and not passes_gate(final):
        async def retry():
            outcome = await second_chance(plan, final, drive_ids)
            _raise_if_second_chance_failed(outcome[2])
            return outcome
        step = time.perf_counter()
        retried, retried_final, attempt = await _with_retry(retry)
        timings["second_chance_ms"] = round((time.perf_counter() - step) * 1000)
        if retried is not None:
            candidates, final = retried.chunks, retried_final
    timings["total_ms"] = sum(timings.values())
    return {
        "plan": plan.to_dict(),
        "candidates": [_chunk_ref(c) for c in candidates],
        "final_chunks": [_chunk_ref(c) for c in final],
        "raw_answer": None,
        "timings_ms": timings,
        "usage": None,
        "second_chance": attempt.to_dict() if attempt else None,
    }


def _history_context(item: dict) -> list[dict]:
    """
    The passages an earlier answer of the conversation was given: the item's
    pages. The application saves them with each answer, and a move that takes
    up that answer ("simpler", an answer checked) reads them again.
    """
    from src.generation.llm_chain import _context_ref
    from src.retrieval import qdrant_store
    pages = {(r["drive_id"], r["page"]) for r in item.get("relevant", [])}
    if not pages:
        return []
    try:
        chunks = qdrant_store.get_file_chunks({drive_id for drive_id, _ in pages})
    except Exception:
        return []
    return [_context_ref(c) for c in chunks
            if (c["metadata"].get("drive_id"), c["metadata"].get("page")) in pages]


async def evaluate_item(item: dict, config: dict, run_id: str, use_judge: bool) -> dict:
    from src.generation import conversation_store
    from src.generation.llm_chain import ask_async

    result = {"id": item["id"], "type": item["type"], "lang": item["lang"]}
    answer, contexts = None, []
    mode = config.get("mode", "rag")
    if config["generate"]:
        thread_id = f"{run_id}:{item['id']}"
        # Replayed as the application saves it: a tutor answer carries its state and its passages
        context = _history_context(item) if mode == "tutor" and item.get("history") else []
        asked = None
        for turn in item.get("history", []):
            if turn["role"] == "user":
                asked = turn["content"]
                conversation_store.append_message(thread_id, "human", turn["content"], mode=mode)
                continue
            # A question to the student is saved as such (an "ask" segment, an answer awaited)
            asks = turn.get("asks", turn["content"].rstrip().endswith(("?", "؟")))
            tutored = {"context": context,
                       "tutor_state": {"language": item["lang"], "topic": asked or "",
                                       **({"awaiting_answer": True} if asks else {})},
                       "segments": [{"kind": "ask", "text": turn["content"]}] if asks else None} \
                if mode == "tutor" else {}
            conversation_store.append_message(thread_id, "ai", turn["content"], mode=mode, **tutored)
        async def ask():
            from src.config import SECOND_CHANCE
            out = await ask_async(item["question"], thread_id, use_multi_query=config["use_multi_query"],
                                  use_hyde=config["use_hyde"], use_rewrite=config["use_rewrite"], with_trace=True,
                                  use_second_chance=config.get("second_chance", SECOND_CHANCE), mode=mode)
            _raise_if_rate_limited(out["trace"].get("plan"))
            _raise_if_second_chance_failed(out["trace"].get("second_chance"))
            return out

        out = await _with_retry(ask)
        trace, answer, contexts = out["trace"], out["answer"], out["raw_contexts"]
        result["answer"] = answer
        result["raw_answer"] = trace["raw_answer"]
        if mode == "tutor":
            result["tutor"] = tutor_scores(item, out)
            if use_judge:
                from evaluation import llm as judge_llm
                before = dict(judge_llm.usage)
                result["tutor_judge"] = await asyncio.to_thread(tutor_judge, item, out)
                result["tutor_judge_usage"] = {k: judge_llm.usage[k] - before[k] for k in before}
    else:
        trace = await _retrieval_only(item, config)

    result["plan"] = trace.get("plan")
    result["timings_ms"] = trace["timings_ms"]
    result["usage"] = trace.get("usage")
    final = trace["final_chunks"]
    # Passages read again for a tutor move (the previous answer's) have no score
    result["best_rerank_score"] = max((c["rerank_score"] for c in final if c["rerank_score"] is not None), default=None)
    result["sub_questions"] = (result["plan"] or {}).get("sub_questions") or []
    result["final_pages"] = [[c["drive_id"], c["page"]] for c in final]
    result["second_chance"] = trace.get("second_chance")

    if item.get("relevant"):
        result["retrieval"] = m.retrieval_scores(trace["candidates"], item["relevant"])
        result["retrieval_reranked"] = m.retrieval_scores(final, item["relevant"])

    if answer is not None:
        result["refused"] = m.is_refusal(answer)
        id_to_page = {cid: (c["drive_id"], c["page"]) for cid, c in zip(trace.get("context_ids", []), final, strict=False)}
        result["citations"] = m.citation_scores(trace["raw_answer"] or "", trace.get("context_ids", []),
                                                id_to_page, item.get("relevant", []))
        # Answer without any valid citation (refusals excluded), reported to the user
        result["citations"]["unsourced"] = None if result["refused"] else float(out.get("unsourced", False))
        # Tutor: the judge only reads the block taken from the course; without one, there is nothing to submit
        judged = (out.get("answer_for_eval") if _has_course(out.get("segments")) else None) if mode == "tutor" else answer
        if use_judge and judged:
            from evaluation import llm as judge_llm
            before = dict(judge_llm.usage)
            result["judge"] = await asyncio.to_thread(judge, item, judged, contexts)
            # Tokens of the judge (separate quota, gpt-oss-120b): to plan the next runs
            result["judge_usage"] = {k: judge_llm.usage[k] - before[k] for k in before}
    return result


def _has_course(segments) -> bool:
    return any(s.get("kind") == "course" for s in segments or [])


def _needs_course_judge(result: dict) -> bool:
    """A tutor answer with a course block, measured before its fidelity was judged."""
    return bool(result.get("tutor")) and "course" in result["tutor"].get("blocks", []) and "judge" not in result


def judge_saved_course(item: dict, result: dict, thread_id: str) -> None:
    """
    The fidelity of a tutor answer already measured, judged again without
    generating it again: its course block and the exact passages the model
    was given are read from the run's own conversations.
    """
    from evaluation import llm as judge_llm
    from src.generation import conversation_store
    from src.generation.citation_guard import strip_citations_for_eval
    from src.retrieval.qdrant_store import get_chunks_by_uid

    with conversation_store._connect() as conn:
        row = conn.execute("SELECT course_text, context_uids_json FROM messages WHERE thread_id = ? AND role = 'ai' "
                           "ORDER BY id DESC LIMIT 1", (thread_id,)).fetchone()
    if not row or not row[0]:
        return
    uids = [ref["chunk_uid"] for ref in json.loads(row[1] or "[]") if ref.get("chunk_uid")]
    contexts = [c["text"] for c in get_chunks_by_uid(uids)]
    before = dict(judge_llm.usage)
    result["judge"] = judge(item, strip_citations_for_eval(row[0]), contexts)
    result["judge_usage"] = {k: judge_llm.usage[k] - before[k] for k in before}


def tutor_scores(item: dict, out: dict) -> dict:
    """
    What the tutor's code decided, compared with what the set expects: verdict
    (one value or a list of accepted ones) and intent. The criteria that require
    reading the answer (must_include, solution given too early) are left to the
    judge.
    """
    expected = item.get("expected_verdict")
    accepted = expected if isinstance(expected, list) else [expected] if expected else []
    intent = ((out.get("trace") or {}).get("plan") or {}).get("intent")
    blocks = [s["kind"] for s in out.get("segments") or []]
    rung = (out.get("tutor_state") or {}).get("rung")
    return {
        "verdict": out.get("verdict"), "policy": out.get("policy"), "intent": intent, "blocks": blocks,
        "verdict_ok": float(out.get("verdict") in accepted) if accepted else None,
        "intent_ok": float(intent == item["expected_intent"]) if item.get("expected_intent") else None,
        "general": float("general" in blocks),
        "rung": rung,
        "rung_ok": float(rung == item["expected_rung"]) if item.get("expected_rung") is not None else None,
    }


# ---------------------------------------------------------------------------
# Aggregation
# ---------------------------------------------------------------------------

def _mean_of(results: list[dict], section: str, key: str):
    return m.mean(r[section][key] for r in results if r.get(section) and r[section].get(key) is not None)


def summarize(results: list[dict]) -> dict:
    ok = [r for r in results if "error" not in r]
    summary = {"n_items": len(results), "n_errors": len(results) - len(ok)}
    for section in ("retrieval", "retrieval_reranked"):
        summary[section] = {k: _mean_of(ok, section, k)
                            for k in ("recall@1", "recall@5", "recall@10", "hit@5", "mrr", "ndcg@10")}
    # Decision of the gate alone (score after a possible second chance): can be
    # measured without generation, hence without quota
    from src.config import REFUSAL_THRESHOLD
    scored = [r for r in ok if r.get("best_rerank_score") is not None]
    if REFUSAL_THRESHOLD is not None and scored:
        summary["gate"] = m.refusal_scores(
            [{"answerable": r["type"] != "unanswerable", "refused": r["best_rerank_score"] < REFUSAL_THRESHOLD}
             for r in scored])
    attempts = [r["second_chance"] for r in ok if r.get("second_chance")]
    if attempts:
        summary["second_chance"] = {
            "called": len(attempts),
            "rewritten": sum(1 for a in attempts if a.get("question")),
            "used": sum(1 for a in attempts if a.get("used")),
            "errors": sum(1 for a in attempts if a.get("error")),
        }
    generated = [r for r in ok if "refused" in r]
    if generated:
        summary["refusal"] = m.refusal_scores(
            [{"answerable": r["type"] != "unanswerable", "refused": r["refused"]} for r in generated])
        summary["citations"] = {k: _mean_of(generated, "citations", k)
                                for k in ("invalid_rate", "uncited_rate", "cited_relevant", "unsourced")}
        judged = [r for r in generated if r.get("judge")]
        if judged:
            summary["judge"] = {k: _mean_of(judged, "judge", k) for k in ("faithfulness", "correctness")}
        judge_usage = [r["judge_usage"] for r in generated if r.get("judge_usage")]
        if judge_usage:
            summary["judge_tokens_total"] = sum(u["prompt_tokens"] + u["completion_tokens"] for u in judge_usage)
    stages = sorted({s for r in ok for s in r.get("timings_ms", {})})
    summary["latency_ms"] = {s: {"p50": m.percentile([r["timings_ms"][s] for r in ok if s in r["timings_ms"]], 50),
                                 "p95": m.percentile([r["timings_ms"][s] for r in ok if s in r["timings_ms"]], 95)}
                             for s in stages}
    plans = [r["plan"] for r in ok if r.get("plan")]
    if plans:
        summary["planner"] = {
            "llm_call_rate": m.mean(float(p["llm_called"]) for p in plans),
            "rewritten_rate": m.mean(float(p["rewritten"]) for p in plans),
            "errors": sum(1 for p in plans if p.get("error")),
        }
    tokens = [r["usage"] for r in ok if r.get("usage")]
    if tokens:
        # reasoning_tokens: absent from the oldest runs
        summary["generation_tokens_mean"] = {k: m.mean(t[k] for t in tokens if t.get(k) is not None)
                                             for k in ("input_tokens", "output_tokens", "total_tokens",
                                                       "reasoning_tokens")
                                             if any(t.get(k) is not None for t in tokens)}
    by_type = {}
    for item_type in sorted({r["type"] for r in ok}):
        subset = [r for r in ok if r["type"] == item_type]
        by_type[item_type] = {
            "n": len(subset),
            "recall@10": _mean_of(subset, "retrieval", "recall@10"),
            "mrr": _mean_of(subset, "retrieval", "mrr"),
            "mrr_reranked": _mean_of(subset, "retrieval_reranked", "mrr"),
            "refusal_rate": m.mean(float(r["refused"]) for r in subset if "refused" in r),
            "best_rerank_score_p50": m.percentile([r["best_rerank_score"] for r in subset
                                                   if r.get("best_rerank_score") is not None], 50),
        }
    summary["by_type"] = by_type
    tutored = [r for r in ok if r.get("tutor")]
    if tutored:
        summary["tutor"] = {
            "verdict_accuracy": _mean_of(tutored, "tutor", "verdict_ok"),
            "intent_accuracy": _mean_of(tutored, "tutor", "intent_ok"),
            "general_rate": _mean_of(tutored, "tutor", "general"),
            "rung_accuracy": _mean_of(tutored, "tutor", "rung_ok"),
            "verdicts": {v: sum(r["tutor"]["verdict"] == v for r in tutored)
                         for v in sorted({r["tutor"]["verdict"] for r in tutored if r["tutor"]["verdict"]})},
        }
        read = [r for r in tutored if r.get("tutor_judge")]
        if read:
            summary["tutor"]["judge"] = {
                "must_include": _mean_of(read, "tutor_judge", "must_include"),
                # the solution (or any must_not_include point) given before an attempt
                "leak_rate": _mean_of(read, "tutor_judge", "leaked"),
                "contradiction_rate": _mean_of(read, "tutor_judge", "contradiction"),
                "course_followed": _mean_of(read, "tutor_judge", "course_followed"),
                "answer_check_accuracy": _mean_of(read, "tutor_judge", "check_ok"),
                "tokens": sum(r["tutor_judge_usage"]["prompt_tokens"] + r["tutor_judge_usage"]["completion_tokens"]
                              for r in read if r.get("tutor_judge_usage")),
            }
    return summary


# ---------------------------------------------------------------------------
# Execution complete
# ---------------------------------------------------------------------------

def load_dataset(path: Path = DATASET_PATH) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _display_path(path: Path) -> str:
    """Path relative to the repository if possible (portable reports), else absolute."""
    try:
        return str(path.resolve().relative_to(EVAL_DIR.parent.resolve()))
    except ValueError:
        return str(path)


def _settings_snapshot() -> dict:
    """Everything that determines the result, so that a run can be reproduced and compared."""
    from src import config
    from src.generation.prompts import PROMPT_VERSION, system_prompt
    from src.ingestion.chunker import CHUNKER_VERSION
    from src.llm.client import model_for

    try:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                                cwd=EVAL_DIR.parent).stdout.strip()
        dirty = bool(subprocess.run(["git", "status", "--porcelain", "src"], capture_output=True, text=True,
                                    cwd=EVAL_DIR.parent).stdout.strip())
    except OSError:
        commit, dirty = None, None
    try:  # a sync (file added to Drive) changes the corpus: visible here
        from src.retrieval.qdrant_store import get_client
        points = get_client().count(config.QDRANT_COLLECTION, exact=True).count
    except Exception:
        points = None
    return {
        "qdrant_points": points,
        "git_commit": commit, "src_uncommitted_changes": dirty, "qdrant_collection": config.QDRANT_COLLECTION,
        # Models actually used: settings of the interface, else .env
        "llm_model": model_for("rag").model, "llm_provider": model_for("rag").provider,
        "planner_llm": str(model_for("planner")), "judge_llm": str(model_for("judge")),
        "llm_temperature": config.LLM_TEMPERATURE,
        "llm_reasoning_effort": config.LLM_REASONING_EFFORT, "use_decomposition": config.USE_DECOMPOSITION,
        "embedding_model": config.EMBEDDING_MODEL,
        "reranker_model": config.RERANKER_MODEL, "top_k_retrieval": config.TOP_K_RETRIEVAL,
        "top_k_reranked": config.TOP_K_RERANKED, "rerank_margin": config.RERANK_MARGIN,
        "chunk_size": config.CHUNK_SIZE,
        "chunk_overlap": config.CHUNK_OVERLAP, "bm25_avgdl": config.BM25_AVGDL,
        "chunker_version": CHUNKER_VERSION, "contextual_header": config.CONTEXTUAL_HEADER,
        "prompt_version": PROMPT_VERSION,
        "system_prompt_sha256": hashlib.sha256(system_prompt().encode()).hexdigest()[:12],
    }


def model_slug(spec: str) -> str:
    """groq:openai/gpt-oss-120b -> groq-openai-gpt-oss-120b (part of a file name)."""
    return re.sub(r"[^A-Za-z0-9.]+", "-", spec).strip("-")


async def run(config_name: str, use_judge: bool, limit: int | None, types: set | None,
              resume: Path | None, dataset_path: Path | None = None, model: str | None = None) -> Path:
    from src.generation import conversation_store
    from src.llm import client as llm
    from src.llm.providers import parse_model_ref

    # A fallback to another provider would change the measured model: an exhausted
    # quota stops the run (DailyQuotaExhausted), it does not switch.
    llm.set_fallback_enabled(False)
    config = CONFIGS[config_name]
    # The set of the configuration (the tutor has its own), unless --dataset gives another one
    dataset_path = dataset_path or (EVAL_DIR / config["dataset"] if config.get("dataset") else DATASET_PATH)
    items = load_dataset(dataset_path)
    if types:
        items = [i for i in items if i["type"] in types]
    if limit:
        items = items[:limit]
    # Unanswerable questions are evaluated even without generation: no retrieval
    # metric, but their best rerank score is used to calibrate the refusal
    # (evaluation/calibrate_refusal.py).

    if resume:
        out_path, report = resume, json.loads(resume.read_text(encoding="utf-8"))
        model = model or report.get("model")
        # A resume may run on another host of the same models (a quota ran out): kept with the results
        report.setdefault("resumes", []).append({
            "at": datetime.now().isoformat(timespec="seconds"),
            "llm": model or str(llm.model_for("rag")), "judge_llm": str(llm.model_for("judge")),
        })
    # Comparison of models: this one answers (and plans the search) instead of the
    # user's order; without a fallback, the measured model is the requested one.
    if model:
        llm.prefer(parse_model_ref(model))
    if not resume:
        run_id = (f"{datetime.now():%Y-%m-%d_%H%M}_{config_name}{'_judge' if use_judge else ''}"
                  f"{'_' + model_slug(model) if model else ''}")
        out_path = RUNS_DIR / f"{run_id}.json"
        report = {
            "run_id": run_id, "config_name": config_name, "config": config, "judge": use_judge, "model": model,
            "started_at": datetime.now().isoformat(timespec="seconds"),
            "settings": _settings_snapshot(),
            "dataset": {"path": _display_path(dataset_path),
                        "sha256": hashlib.sha256(dataset_path.read_bytes()).hexdigest()[:12],
                        "n_items": len(items), "n_reviewed": sum(bool(i.get("reviewed")) for i in items)},
            "items": [],
        }
    RUNS_DIR.mkdir(exist_ok=True)
    # Isolation: the conversations of the evaluation in their own database
    conversation_store.DB_PATH = RUNS_DIR / f"{report['run_id']}.conversations.db"
    # No profile of the student: the tutor's answers are measured as for anyone, and nothing is deduced
    from src import learner_store
    learner_store.DB_PATH = RUNS_DIR / f"{report['run_id']}.learner.db"
    conversation_store.init_db()

    # Resuming: the items in error are tried again; the metrics derived from the
    # answer are computed again (their definitions may have changed since).
    report["items"] = [r for r in report["items"] if "error" not in r]
    for r in report["items"]:
        if r.get("answer") is not None and r.get("citations"):
            r["citations"]["uncited_rate"] = m.uncited_rate(r.get("raw_answer") or r["answer"])
    report.pop("stopped_reason", None)

    done = {r["id"]: r for r in report["items"]}
    for n, item in enumerate(items, start=1):
        if item["id"] in done:
            # Measured before the course block of tutor answers was judged: judged now, from what was saved
            result = done[item["id"]]
            if not (use_judge and _needs_course_judge(result)):
                continue
            try:
                await asyncio.to_thread(judge_saved_course, item, result, f"{report['run_id']}:{item['id']}")
            except Exception as e:
                if _is_daily_quota(e):
                    report["stopped_reason"] = f"daily quota of the judge used up before {item['id']}: {said(e)}"
                    logger.error(f"DAILY quota of the judge used up: stopping. Resume with --resume {out_path}")
                    break
                logger.error(f"{item['id']}: faithfulness not judged: {type(e).__name__}: {e}")
                continue
            report["summary"] = summarize(report["items"])
            out_path.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
            logger.info(f"[{n}/{len(items)}] {item['id']} faithfulness judged")
            continue
        try:
            try:
                result = await evaluate_item(item, config, report["run_id"], use_judge)
            except Exception as e:
                # The judge (synchronous call, evaluation/llm.py) does not go through
                # _with_retry: its daily quota arrives here as an ordinary error. Without this
                # check, the run would go on, spending the generator's quota on items that all
                # end up in error.
                if not isinstance(e, DailyQuotaExhausted) and _is_daily_quota(e):
                    raise DailyQuotaExhausted(str(e)) from e
                raise
        except DailyQuotaExhausted as e:
            report["stopped_reason"] = f"daily quota used up before {item['id']}: {said(e)}"
            logger.error(f"DAILY quota used up: stopping. Resume later with --resume {out_path}")
            break
        except Exception as e:
            logger.error(f"{item['id']}: {type(e).__name__}: {e}")
            result = {"id": item["id"], "type": item["type"], "lang": item["lang"], "error": said(e)}
        report["items"].append(result)
        report["summary"] = summarize(report["items"])
        out_path.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
        logger.info(f"[{n}/{len(items)}] {item['id']} {'ERROR' if 'error' in result else 'ok'}")

    report["summary"] = summarize(report["items"])
    report["complete"] = "stopped_reason" not in report and len(report["items"]) == len(items)
    if report["complete"]:
        report["finished_at"] = datetime.now().isoformat(timespec="seconds")
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    return out_path


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(errors="replace")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    for noisy in ("httpx", "src", "sentence_transformers", "googleapiclient"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    parser = argparse.ArgumentParser(description="Evaluation of OStudy")
    parser.add_argument("--config", choices=sorted(CONFIGS), default="baseline")
    parser.add_argument("--judge", action="store_true", help="add the LLM judge (faithfulness, correctness)")
    parser.add_argument("--limit", type=int, help="first n items only")
    parser.add_argument("--types", help="types to evaluate, separated by commas")
    parser.add_argument("--resume", type=Path, help="resume an interrupted run")
    parser.add_argument("--dataset", type=Path, help="by default, the one of the configuration (dataset.jsonl)")
    parser.add_argument("--model", help="comparison: provider:model that answers, e.g. groq:openai/gpt-oss-120b")
    args = parser.parse_args()

    out_path = asyncio.run(run(args.config, args.judge, args.limit,
                               set(args.types.split(",")) if args.types else None, args.resume, args.dataset,
                               args.model))
    from evaluation.report import write_report
    print(f"Results: {out_path}\nReport : {write_report()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
