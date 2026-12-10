"""
evaluation/candidates.py

Answers rated "down" in the interface become candidate questions for the
test set, written to evaluation/candidates.jsonl in the dataset's format:

    python -m evaluation.candidates            # negative ratings
    python -m evaluation.candidates --all      # positive ones too

A candidate is never used as is: its expected pages (`relevant`) are empty
and `reviewed` is false. The reviewer reads the comment and the answer that
was given, finds the right pages, then moves the item to a dataset file.

Export again at any time: candidates already in the file (edited or not) are
kept as they are, and questions already in a dataset are skipped. The file
holds the user's own questions and comments: it is not versioned.
"""

import argparse
import json
from pathlib import Path

from src.generation import conversation_store

HERE = Path(__file__).parent
CANDIDATES_PATH = HERE / "candidates.jsonl"
DATASETS = sorted(HERE.glob("dataset*.jsonl"))


def _read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _normalized(question: str) -> str:
    return " ".join(question.lower().split())


def to_item(feedback: dict) -> dict:
    """A rated answer -> a dataset item to complete (pages to find, reference answer to write)."""
    scope = feedback["scope"]
    return {
        "id": f"fb_{feedback['message_id']}",
        "type": "followup" if feedback["history"] else "single",
        "lang": None,
        **({"history": feedback["history"]} if feedback["history"] else {}),
        "question": feedback["question"],
        "reference_answer": None,
        "relevant": [],
        "reviewed": False,
        # What the user saw and said: help for the reviewer, not read by the evaluation
        "feedback": {
            "rating": feedback["rating"],
            "comment": feedback["comment"],
            "refused": feedback["refused"],
            "answer": feedback["answer"],
            "cited": [{"file": s.get("file"), "drive_id": s.get("drive_id"), "page": s.get("page")}
                      for s in feedback["sources"]],
            "scope": [i["name"] for i in scope["items"]] if scope and not scope.get("searched_all") else None,
        },
    }


def export(path: Path = CANDIDATES_PATH, datasets=None, include_positive: bool = False) -> int:
    """Adds the new candidates to path; returns how many were added."""
    existing = _read_jsonl(path)
    known_ids = {item["id"] for item in existing}
    known_questions = {_normalized(item["question"]) for ds in (DATASETS if datasets is None else datasets)
                       for item in _read_jsonl(ds) if item.get("question")}
    added = []
    for feedback in conversation_store.list_feedback(None if include_positive else "down"):
        # Course answers only: Direct does not search the documents, and a tutor
        # answer mixes the course with a general explanation (its own test set)
        if feedback["mode"] != "rag" or not feedback["question"]:
            continue
        item = to_item(feedback)
        if item["id"] in known_ids or _normalized(item["question"]) in known_questions:
            continue
        known_ids.add(item["id"])
        added.append(item)
    if added:
        with path.open("a", encoding="utf-8") as out:
            for item in added:
                out.write(json.dumps(item, ensure_ascii=False) + "\n")
    return len(added)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[1])
    parser.add_argument("--all", action="store_true", help="also export answers rated up")
    parser.add_argument("--out", type=Path, default=CANDIDATES_PATH)
    args = parser.parse_args()
    conversation_store.init_db()
    added = export(args.out, include_positive=args.all)
    total = len(_read_jsonl(args.out))
    print(f"{added} new candidate(s), {total} in {args.out}")


if __name__ == "__main__":
    main()
