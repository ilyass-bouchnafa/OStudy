"""
src/ingestion/score_injection.py

Adds the anti-injection score (Prompt Guard 2) to the chunks already indexed,
without reindexing: only the injection_score field of the payload is written
(vectors unchanged). New files are scored at ingestion.

    python -m src.ingestion.score_injection

Can be resumed: the chunks already scored are skipped. Groq limit of 15,000
tokens/min -> ~1,500 chunks in about half an hour. At the end: the distribution
of the scores and the chunks above the threshold, to be read one by one (on a
course corpus, they are probably false positives).
"""

import sys

from src.config import INJECTION_THRESHOLD, QDRANT_COLLECTION
from src.generation.injection_guard import injection_score
from src.retrieval.qdrant_store import get_client

BINS = [0.01, 0.1, 0.5, 0.9]


def main() -> int:
    sys.stdout.reconfigure(errors="replace")
    client = get_client()
    points, offset = [], None
    while True:
        batch, offset = client.scroll(QDRANT_COLLECTION, limit=500, offset=offset, with_vectors=False,
                                      with_payload=["text", "source", "page", "injection_score"])
        points += batch
        if offset is None:
            break

    todo = [p for p in points if p.payload.get("injection_score") is None]
    print(f"{QDRANT_COLLECTION}: {len(points)} chunks, {len(todo)} to score")
    failures = 0
    for i, point in enumerate(todo, start=1):
        score = injection_score(point.payload["text"])
        if score is None:
            failures += 1
            continue
        client.set_payload(QDRANT_COLLECTION, payload={"injection_score": score}, points=[point.id])
        point.payload["injection_score"] = score
        if i % 50 == 0:
            print(f"  {i}/{len(todo)}")

    scores = [p.payload["injection_score"] for p in points if p.payload.get("injection_score") is not None]
    print(f"\nScores: {len(scores)}/{len(points)} chunks ({failures} failures, to run again)")
    low = 0.0
    for high in BINS + [1.01]:
        print(f"  [{low:.2f}, {min(high, 1):.2f}{']' if high > 1 else '['} : {sum(low <= s < high for s in scores)}")
        low = high
    flagged = sorted((p for p in points if (p.payload.get("injection_score") or 0) >= INJECTION_THRESHOLD),
                     key=lambda p: -p.payload["injection_score"])
    print(f"\nAbove the threshold {INJECTION_THRESHOLD} (dropped at query time): {len(flagged)}")
    for p in flagged:
        text = " ".join(p.payload["text"].split())[:200]
        print(f"  {p.payload['injection_score']:.3f}  {p.payload.get('source')} p.{p.payload.get('page')} : {text}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
