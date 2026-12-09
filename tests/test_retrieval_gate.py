"""The comparison of the retrieval gate (the measure itself runs in the CI: python -m evaluation.gate)."""
import json
from pathlib import Path

from evaluation import gate

BASE = {section: {"recall@1": 0.9, "recall@5": 1.0, "recall@10": 1.0, "mrr": 0.95}
        for section in ("retrieval", "retrieval_reranked")}


def _with(section, key, value):
    summary = json.loads(json.dumps(BASE))
    summary[section][key] = value
    return summary


def test_same_or_better_passes():
    assert gate.compare(BASE, BASE) == []
    assert gate.compare(_with("retrieval_reranked", "recall@1", 1.0), BASE) == []


def test_small_noise_passes():
    assert gate.compare(_with("retrieval", "mrr", 0.92), BASE) == []


def test_a_drop_beyond_the_margin_fails_and_is_named():
    drops = gate.compare(_with("retrieval_reranked", "recall@1", 0.8), BASE)
    assert len(drops) == 1 and "retrieval_reranked recall@1" in drops[0]


def test_the_corpus_and_questions_agree():
    pages = {(p["file"], p["page"]) for p in gate._read_jsonl(gate.GATE_DIR / "corpus.jsonl")}
    questions = gate._read_jsonl(gate.GATE_DIR / "questions.jsonl")
    assert len({q["id"] for q in questions}) == len(questions)
    for q in questions:
        assert all(tuple(r) in pages for r in q["relevant"]), q["id"]
    baseline = json.loads(Path(gate.BASELINE).read_text(encoding="utf-8"))
    assert all(key in baseline[section] for section, key in gate.WATCHED)
