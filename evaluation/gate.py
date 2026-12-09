"""
evaluation/gate.py

Retrieval regression gate, for the CI: a small public corpus (six short
courses written for it, evaluation/gate/corpus.jsonl) indexed in an in-memory
Qdrant with the real chunker, embedder, sparse encoder and reranker, then the
questions of evaluation/gate/questions.jsonl searched the way the app does
(hybrid search, then reranking; no language model, no network but the model
download). Deterministic and fast: a change of the search code that loses
pages shows here before it reaches the real index.

    python -m evaluation.gate                    # fails (exit 1) on a drop
    python -m evaluation.gate --update-baseline  # after a wanted change

Fails when Recall@1, Recall@10 or MRR (before or after reranking) drops by
more than MAX_DROP from evaluation/gate/baseline.json.
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path

GATE_DIR = Path(__file__).parent / "gate"
BASELINE = GATE_DIR / "baseline.json"
MAX_DROP = 0.05          # 5 points
# On 30 passages Recall@10 is almost always 1: Recall@1 and MRR are the ones that move
WATCHED = tuple((section, key) for section in ("retrieval", "retrieval_reranked")
                for key in ("recall@1", "recall@10", "mrr"))


def _read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _index_corpus() -> int:
    from qdrant_client import QdrantClient

    from src.ingestion.chunker import chunk_pages
    from src.retrieval import qdrant_store

    qdrant_store._client = QdrantClient(":memory:")
    qdrant_store._collection_ready = False
    pages = _read_jsonl(GATE_DIR / "corpus.jsonl")
    by_file: dict[str, list[dict]] = {}
    for page in pages:
        by_file.setdefault(page["file"], []).append(page)
    count = 0
    for name, file_pages in by_file.items():
        chunks = chunk_pages([{"source": name, "page": p["page"], "total_pages": len(file_pages), "text": p["text"],
                               "drive_id": name, "drive_path": name, "file_format": "pdf"} for p in file_pages])
        qdrant_store.index_chunks(chunks)
        count += len(chunks)
    return count


def _no_language_model() -> None:
    """The gate measures the search alone: any call to a provider is an error, not a cost."""
    from src.llm import client

    def refuse(*args, **kwargs):
        raise RuntimeError("the retrieval gate never calls a language model")

    client._make_client = refuse


async def _measure() -> dict:
    from evaluation import metrics as m
    from src.config import TOP_K_RERANKED, TOP_K_RETRIEVAL
    from src.generation.llm_chain import _chunk_ref, rerank_retrieval
    from src.retrieval.query_processor import advanced_retrieve_async

    per_question = []
    for item in _read_jsonl(GATE_DIR / "questions.jsonl"):
        relevant = [{"drive_id": f, "page": p} for f, p in item["relevant"]]
        retrieval = await advanced_retrieve_async(item["question"], k=TOP_K_RETRIEVAL,
                                                  use_multi_query=False, use_hyde=False)
        final = rerank_retrieval(retrieval, TOP_K_RERANKED)
        per_question.append({
            "id": item["id"],
            "retrieval": m.retrieval_scores([_chunk_ref(c) for c in retrieval.chunks], relevant),
            "retrieval_reranked": m.retrieval_scores([_chunk_ref(c) for c in final], relevant),
        })
    summary = {section: {key: round(m.mean(q[section][key] for q in per_question), 4)
                         for key in ("recall@1", "recall@5", "recall@10", "mrr")}
               for section in ("retrieval", "retrieval_reranked")}
    summary["n_questions"] = len(per_question)
    summary["missed_after_rerank"] = [q["id"] for q in per_question if q["retrieval_reranked"]["recall@10"] < 1]
    return summary


def compare(summary: dict, baseline: dict, max_drop: float = MAX_DROP) -> list[str]:
    """The metrics that dropped by more than max_drop, said in words (empty: the gate passes)."""
    drops = []
    for section, key in WATCHED:
        before, now = baseline[section][key], summary[section][key]
        if now < before - max_drop:
            drops.append(f"{section} {key}: {before:.3f} -> {now:.3f} (more than {max_drop:.0%} lost)")
    return drops


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--update-baseline", action="store_true", help="write the measure as the new baseline")
    args = parser.parse_args(argv)

    _no_language_model()
    chunks = _index_corpus()
    summary = asyncio.run(_measure())
    print(f"{summary['n_questions']} questions on {chunks} passages")
    for section in ("retrieval", "retrieval_reranked"):
        print(f"  {section:20} " + "  ".join(f"{k} {v:.3f}" for k, v in summary[section].items()))
    if summary["missed_after_rerank"]:
        print(f"  not in the top 10 after reranking: {', '.join(summary['missed_after_rerank'])}")

    if args.update_baseline or not BASELINE.exists():
        BASELINE.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        print(f"Baseline written: {BASELINE}")
        return 0
    drops = compare(summary, json.loads(BASELINE.read_text(encoding="utf-8")))
    for drop in drops:
        print(f"REGRESSION {drop}")
    print("Retrieval gate: " + ("FAILED" if drops else "passed"))
    return 1 if drops else 0


if __name__ == "__main__":
    sys.exit(main())
