"""
evaluation/calibrate_refusal.py

Choisit le seuil du refus decide par le code (REFUSAL_THRESHOLD, TODO 3.6)
a partir d'une execution d'evaluation qui contient le meilleur score du
reranker de CHAQUE question, avec et sans reponse :

    python -m evaluation.calibrate_refusal evaluation/runs/<execution>.json

Regle evaluee : "refuser si best_rerank_score < seuil". Positif = question
sans reponse (unanswerable). Pour chaque seuil candidat (milieux entre deux
scores observes) :
    precision  = refus justifies / refus
    rappel     = questions sans reponse refusees / questions sans reponse
    faux refus = questions AVEC reponse refusees / questions avec reponse

Seuil recommande : meilleur F1 parmi ceux dont le taux de faux refus reste
sous MAX_FALSE_REFUSAL. Par defaut 0 % : la baseline montre que le prompt
refuse deja 100 % des questions sans reponse, donc la porte ne corrige pas
d'erreur, elle economise un appel LLM et plusieurs secondes. Refuser a tort
une question qui a une reponse serait pire que laisser le prompt refuser
lui-meme les questions restantes. Avec 11 questions sans reponse, le seuil
est indicatif : le relire a chaque nouveau reranker, embedder ou chunking.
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
    # A F1 egal, le seuil le plus BAS (moins de risque de faux refus)
    best = max(allowed, key=lambda row: (row["f1"], -row["threshold"]), default=None)
    return best, table


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    report = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    answerable, unanswerable = scores_by_class(report)
    if not unanswerable:
        print("Aucune question sans reponse dans cette execution : impossible de calibrer.")
        return 1
    best, table = calibrate(answerable, unanswerable)
    print(f"{len(answerable)} questions avec reponse, {len(unanswerable)} sans reponse "
          f"(collection {report['settings'].get('qdrant_collection')}, reranker {report['settings'].get('reranker_model')})")
    print(f"Score max des questions SANS reponse : {max(unanswerable):.2f} ; "
          f"score min des questions AVEC reponse : {min(answerable):.2f}")
    for row in table:
        if row["f1"] and row["false_refusal_rate"] <= 2 * MAX_FALSE_REFUSAL:
            mark = "  <== recommande" if row is best else ""
            print(f"  seuil {row['threshold']:6.2f} | F1 {row['f1']:.2f} | rappel {row['recall']:.2f} | "
                  f"faux refus {row['false_refusal_rate']:.1%}{mark}")
    if best:
        print(f"\nREFUSAL_THRESHOLD={best['threshold']:.2f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
