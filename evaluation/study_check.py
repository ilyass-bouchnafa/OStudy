"""
evaluation/study_check.py

Are the quiz questions (or the flashcards) checkable? They are written for a
few documents (one per course folder, the largest), then a judge reads, for
each question or card, the passage it cites and says:
  - supported: the passage states that the marked answer is correct (a card:
    that its back answers its front);
  - unique: no other choice is also correct (quiz only);
  - useful: it tests a notion of the course, not a detail like a title.

    python -m evaluation.study_check                 # 4 documents, 5 questions each
    python -m evaluation.study_check --docs 6 --count 5
    python -m evaluation.study_check --skill flashcards --count 8
    python -m evaluation.study_check --drive-id <id> --drive-id <id>

Cost: one generation call per document (role "rag") and one judge call per
document (role "judge", all its questions at once). Result:
evaluation/runs/<date>_study_check.json (or _flashcards_check.json).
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


CARDS_JUDGE_SYSTEM = """You check flashcards written from a student's course documents.
For each card you get the passage it was written from, its front (a question or a term) and its back (the answer).
Judge only from the passage:
- "supported": true if the passage states what the back says, and the back answers the front correctly.
- "useful": true if the card tests a notion of the course (definition, role, difference, step, syntax, result), false if it asks about a title, a page, an author or wording without meaning.
Reply with only this JSON object: {"verdicts": [{"n": 1, "supported": true, "useful": true, "reason": "one short sentence"}]}"""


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


def _cards_judge_input(cards: list[dict]) -> str:
    return "\n\n".join(f"<card n=\"{n}\">\n<passage>\n{c['source']['excerpt']}\n</passage>\n"
                       f"Front: {c['front']}\nBack: {c['back']}\n</card>" for n, c in enumerate(cards, start=1))


def judge_cards(cards: list[dict]) -> list[dict]:
    verdicts = {v.get("n"): v for v in eval_llm.chat_json(CARDS_JUDGE_SYSTEM, _cards_judge_input(cards)).get("verdicts", [])}
    return [{key: bool(verdicts.get(n, {}).get(key)) for key in ("supported", "useful")}
            | {"unique": True, "reason": verdicts.get(n, {}).get("reason")} for n in range(1, len(cards) + 1)]


def judge(questions: list[dict]) -> list[dict]:
    verdicts = {v.get("n"): v for v in eval_llm.chat_json(JUDGE_SYSTEM, _judge_input(questions)).get("verdicts", [])}
    return [{key: bool(verdicts.get(n, {}).get(key)) for key in ("supported", "unique", "useful")}
            | {"reason": verdicts.get(n, {}).get("reason")} for n in range(1, len(questions) + 1)]


def _items(result, skill: str) -> list[dict]:
    if skill == "flashcards":
        return [{"front": c["front"], "back": c["back"], "page": c["source"]["page"]} for c in result.cards]
    return [{"question": q["question"], "choices": q["choices"], "answer": q["answer"], "page": q["source"]["page"]}
            for q in result.questions]


async def check_document(doc: dict, count: int, skill: str = "quiz") -> dict:
    scope = resolve_scope(validate_scope([{"type": "file", "id": doc["drive_id"]}]))
    start = time.perf_counter()
    try:
        result = await study.make_study(skill, scope=scope, count=count, seed=0)
        seconds = round(time.perf_counter() - start, 1)
        written = result.cards if skill == "flashcards" else result.questions
        verdicts = await asyncio.to_thread(judge_cards if skill == "flashcards" else judge, written)
    except Exception as e:      # one document failing (quota, provider error) does not lose the others
        print(f"   error: {type(e).__name__}: {e}", flush=True)
        return {"file": doc["path"], "drive_id": doc["drive_id"], "error": f"{type(e).__name__}: {e}",
                "asked": count, "questions": []}
    return {
        "file": doc["path"], "drive_id": doc["drive_id"], "seconds": seconds,
        "passages_used": result.passages_used, "passages_total": result.passages_total,
        "asked": count, "kept": len(written), "usage": result.usage,
        "questions": [item | v for item, v in zip(_items(result, skill), verdicts, strict=True)],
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


async def run(docs: list[dict], count: int, skill: str = "quiz") -> list[dict]:
    results = []
    for i, doc in enumerate(docs, start=1):
        print(f"[{i}/{len(docs)}] {doc['path']}", flush=True)
        results.append(await check_document(doc, count, skill))
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description="Checks quiz questions or flashcards against the pages they cite.")
    parser.add_argument("--skill", choices=("quiz", "flashcards"), default="quiz")
    parser.add_argument("--docs", type=int, default=4, help="documents, one per course folder")
    parser.add_argument("--drive-id", action="append", help="these documents instead")
    parser.add_argument("--count", type=int, default=5, help="questions or cards per document")
    args = parser.parse_args()

    known = {f["drive_id"]: f for f in file_registry.list_files()}
    docs = [known[d] for d in args.drive_id] if args.drive_id else pick_documents(args.docs)
    documents = asyncio.run(run(docs, args.count, args.skill))
    summary = summarize(documents)
    suffix = "flashcards_check" if args.skill == "flashcards" else "study_check"
    report = {"run_id": f"{datetime.now():%Y-%m-%d_%H%M}_{suffix}", "judge_model": eval_llm.EVAL_MODEL,
              "summary": summary, "judge_usage": eval_llm.usage, "documents": documents}
    RUNS_DIR.mkdir(exist_ok=True)
    out = RUNS_DIR / f"{report['run_id']}.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, indent=2))
    print(f"Results: {out}")


if __name__ == "__main__":
    main()
