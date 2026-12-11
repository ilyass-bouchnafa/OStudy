"""The tutor test set stays well formed: every type, every language, values the code knows."""
import json
from collections import Counter
from pathlib import Path

from src.retrieval.query_planner import INTENTS

ITEMS = [json.loads(line) for line in
         (Path(__file__).parent.parent / "evaluation" / "dataset_tutor.jsonl").read_text(encoding="utf-8").splitlines()
         if line.strip()]
TYPES = {"simpler", "prerequisite", "misconception", "mixed", "answer_check", "in_course", "off_course",
         "course_differs", "exercise_first"}
VERDICTS = {"in_course", "partial", "not_in_course"}


def test_at_least_ten_items_per_type_and_two_in_arabic_and_in_spanish():
    assert set(Counter(i["type"] for i in ITEMS)) == TYPES
    for kind in TYPES:
        of_kind = [i for i in ITEMS if i["type"] == kind]
        assert len(of_kind) >= 10, kind
        assert sum(i["lang"] == "ar" for i in of_kind) >= 2 and sum(i["lang"] == "es" for i in of_kind) >= 2, kind


def test_every_item_uses_values_the_code_knows():
    assert len({i["id"] for i in ITEMS}) == len(ITEMS)
    for item in ITEMS:
        assert item["mode"] == "tutor" and item["question"].strip(), item["id"]
        assert item["expected_intent"] in INTENTS, item["id"]
        verdict = item["expected_verdict"]
        assert verdict is None or set(verdict if isinstance(verdict, list) else [verdict]) <= VERDICTS, item["id"]
        assert all(isinstance(r["drive_id"], str) and isinstance(r["page"], int) for r in item["relevant"]), item["id"]
        assert all(turn["role"] in ("user", "assistant") and turn["content"] for turn in item["history"]), item["id"]


def test_exercises_never_show_their_solution_and_off_course_items_have_no_page():
    for item in ITEMS:
        if item["type"] == "exercise_first":
            assert item.get("must_not_include") and item.get("expected_rung") == 1, item["id"]
        if item["type"] == "off_course":
            assert item["relevant"] == [] and item["expected_verdict"] == "not_in_course", item["id"]
