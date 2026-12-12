"""
evaluation/calibrate_refusal.py

Chooses the threshold of the refusal decided by the code (REFUSAL_THRESHOLD)
from an evaluation run that holds the reranker's best score of EACH question,
answerable or not:

    python -m evaluation.calibrate_refusal evaluation/runs/<run>.json

Rule evaluated: "refuse if best_rerank_score < threshold". Positive =
unanswerable question. For each candidate threshold (midpoints between two
observed scores):
    precision      = justified refusals / refusals
    recall         = unanswerable questions refused / unanswerable questions
    false refusals = ANSWERABLE questions refused / answerable questions

Recommended threshold: best F1 among those whose false refusal rate stays under
MAX_FALSE_REFUSAL. 0% by default: the baseline shows that the prompt already
refuses 100% of the unanswerable questions, so the gate does not fix errors, it
saves an LLM call and several seconds. Wrongly refusing a question that has an
answer would be worse than letting the prompt refuse the remaining ones itself.
With 11 unanswerable questions, the threshold is indicative: to be computed
again for each new reranker, embedder or chunking.
"""

import json
import sys
from pathlib import Path

MAX_FALSE_REFUSAL = 0.0


def scores_by_class(report: dict) -> tuple[list[float], list[float]]:
    answerable, unanswerable = [], []
    for item in report["items"]:
        score = item.get("best_rerank_score")
        if score is None or "error" in item:
            continue
        (unanswerable if item["type"] == "unanswerable" else answerable).append(score)
    return answerable, unanswerable


def evaluate_threshold(threshold: float, answerable: list[float], unanswerable: list[float]) -> dict:
    refused_ok = sum(s < threshold for s in unanswerable)
    refused_bad = sum(s < threshold for s in answerable)
    refused = refused_ok + refused_bad
    precision = refused_ok / refused if refused else None
    recall = refused_ok / len(unanswerable) if unanswerable else None
    f1 = 2 * precision * recall / (precision + recall) if precision and recall else 0.0
    return {"threshold": threshold, "precision": precision, "recall": recall, "f1": f1,
            "false_refusal_rate": refused_bad / len(answerable) if answerable else None}


def calibrate(answerable: list[float], unanswerable: list[float],
              max_false_refusal: float = MAX_FALSE_REFUSAL) -> tuple[dict | None, list[dict]]:
    observed = sorted(set(answerable + unanswerable))
    candidates = [(a + b) / 2 for a, b in zip(observed, observed[1:], strict=False)]
    table = [evaluate_threshold(t, answerable, unanswerable) for t in candidates]
    allowed = [row for row in table if row["false_refusal_rate"] is not None
               and row["false_refusal_rate"] <= max_false_refusal]
    # With equal F1, the LOWEST threshold (less risk of a false refusal)
    best = max(allowed, key=lambda row: (row["f1"], -row["threshold"]), default=None)
    return best, table


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    report = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    answerable, unanswerable = scores_by_class(report)
    if not unanswerable:
        print("No unanswerable question in this run: cannot calibrate.")
        return 1
    best, table = calibrate(answerable, unanswerable)
    print(f"{len(answerable)} answerable questions, {len(unanswerable)} unanswerable "
          f"(collection {report['settings'].get('qdrant_collection')}, reranker {report['settings'].get('reranker_model')})")
    print(f"Max score of the UNANSWERABLE questions: {max(unanswerable):.2f}; "
          f"min score of the ANSWERABLE questions: {min(answerable):.2f}")
    for row in table:
        if row["f1"] and row["false_refusal_rate"] <= 2 * MAX_FALSE_REFUSAL:
            mark = "  <== recommended" if row is best else ""
            print(f"  threshold {row['threshold']:6.2f} | F1 {row['f1']:.2f} | recall {row['recall']:.2f} | "
                  f"false refusals {row['false_refusal_rate']:.1%}{mark}")
    if best:
        print(f"\nREFUSAL_THRESHOLD={best['threshold']:.2f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
