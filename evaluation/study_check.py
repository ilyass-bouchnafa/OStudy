"""
evaluation/study_check.py

Are the quiz questions checkable? A quiz is written for a few documents (one
per course folder, the largest), then a judge reads, for each question, the
passage it cites and says:
  - supported: the passage states that the marked answer is correct;
  - unique: no other choice is also correct;
  - useful: it tests a notion of the course, not a detail like a title.

    python -m evaluation.study_check                 # 4 documents, 5 questions each
    python -m evaluation.study_check --docs 6 --count 5
    python -m evaluation.study_check --drive-id <id> --drive-id <id>

Cost: one generation call per document (role "rag") and one judge call per
quiz (role "judge", all its questions at once). Result:
evaluation/runs/<date>_study_check.json.
"""

import argparse
import asyncio
import json
import time
from datetime import datetime
from pathlib import Path

from evaluation import llm as eval_llm
from src.generation import study
from src.ingestion import file_registry
from src.retrieval.scope import resolve as resolve_scope
from src.retrieval.scope import validate as validate_scope

RUNS_DIR = Path(__file__).parent / "runs"

JUDGE_SYSTEM = """You check multiple-choice questions written from a student's course documents.
For each question you get the passage it was written from, the choices and the answer marked as correct.
Judge only from the passage (and, for "unique", from basic knowledge of the subject):
- "supported": true if the passage states, or makes certain, that the marked answer is correct.
- "unique": true if no other choice is also correct.
- "useful": true if the question tests a notion of the course (definition, role, difference, step, syntax, result), false if it asks about a title, a page, an author or wording without meaning.
Reply with only this JSON object: {"verdicts": [{"n": 1, "supported": true, "unique": true, "useful": true, "reason": "one short sentence"}]}"""


def pick_documents(count: int) -> list[dict]:
    """The largest indexed document of each top folder, largest folders first."""
    best = {}
    for f in file_registry.list_files():
        if f["status"] != "indexed":
            continue
        folder = f["path"].split("/")[0] if "/" in f["path"] else "(root)"
        if folder not in best or f["n_chunks"] > best[folder]["n_chunks"]:
            best[folder] = f
    return sorted(best.values(), key=lambda f: -f["n_chunks"])[:count]


def _judge_input(questions: list[dict]) -> str:
    parts = []
    for n, q in enumerate(questions, start=1):
        choices = "\n".join(f"{chr(65 + i)}) {c}" for i, c in enumerate(q["choices"]))
        parts.append(f"<question n=\"{n}\">\n<passage>\n{q['source']['excerpt']}\n</passage>\n"
                     f"{q['question']}\n{choices}\nMarked answer: {chr(65 + q['answer'])}\n</question>")
    return "\n\n".join(parts)


def judge(questions: list[dict]) -> list[dict]:
    verdicts = {v.get("n"): v for v in eval_llm.chat_json(JUDGE_SYSTEM, _judge_input(questions)).get("verdicts", [])}
    return [{key: bool(verdicts.get(n, {}).get(key)) for key in ("supported", "unique", "useful")}
            | {"reason": verdicts.get(n, {}).get("reason")} for n in range(1, len(questions) + 1)]


async def check_document(doc: dict, count: int) -> dict:
    scope = resolve_scope(validate_scope([{"type": "file", "id": doc["drive_id"]}]))
    start = time.perf_counter()
    try:
        result = await study.make_study("quiz", scope=scope, count=count, seed=0)
        seconds = round(time.perf_counter() - start, 1)
        verdicts = await asyncio.to_thread(judge, result.questions)
    except Exception as e:      # one document failing (quota, provider error) does not lose the others
        print(f"   error: {type(e).__name__}: {e}", flush=True)
        return {"file": doc["path"], "drive_id": doc["drive_id"], "error": f"{type(e).__name__}: {e}",
                "asked": count, "questions": []}
    return {
        "file": doc["path"], "drive_id": doc["drive_id"], "seconds": seconds,
        "passages_used": result.passages_used, "passages_total": result.passages_total,
        "asked": count, "kept": len(result.questions), "usage": result.usage,
        "questions": [{"question": q["question"], "choices": q["choices"], "answer": q["answer"],
                       "page": q["source"]["page"], **v} for q, v in zip(result.questions, verdicts, strict=True)],
    }


def summarize(documents: list[dict]) -> dict:
    questions = [q for d in documents for q in d["questions"]]
    n = len(questions)

    def rate(test):
        return round(sum(1 for q in questions if test(q)) / n, 3) if n else None
    return {
        "documents": len(documents), "errors": sum(1 for d in documents if d.get("error")),
        "questions": n, "asked": sum(d.get("asked", 0) for d in documents),
        "supported": rate(lambda q: q["supported"]), "unique": rate(lambda q: q["unique"]),
        "useful": rate(lambda q: q["useful"]),
        "checkable": rate(lambda q: q["supported"] and q["unique"]),
        "all_three": rate(lambda q: q["supported"] and q["unique"] and q["useful"]),
    }


async def run(docs: list[dict], count: int) -> list[dict]:
    results = []
    for i, doc in enumerate(docs, start=1):
        print(f"[{i}/{len(docs)}] {doc['path']}", flush=True)
        results.append(await check_document(doc, count))
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Checks quiz questions against the pages they cite.")
    parser.add_argument("--docs", type=int, default=4, help="documents, one per course folder")
    parser.add_argument("--drive-id", action="append", help="these documents instead")
    parser.add_argument("--count", type=int, default=5, help="questions per quiz")
    args = parser.parse_args()

    known = {f["drive_id"]: f for f in file_registry.list_files()}
    docs = [known[d] for d in args.drive_id] if args.drive_id else pick_documents(args.docs)
    documents = asyncio.run(run(docs, args.count))
    summary = summarize(documents)
    report = {"run_id": f"{datetime.now():%Y-%m-%d_%H%M}_study_check", "judge_model": eval_llm.EVAL_MODEL,
              "summary": summary, "judge_usage": eval_llm.usage, "documents": documents}
    RUNS_DIR.mkdir(exist_ok=True)
    out = RUNS_DIR / f"{report['run_id']}.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    print(f"Results: {out}")


if __name__ == "__main__":
    main()
