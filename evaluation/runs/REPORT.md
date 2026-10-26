# Résultats d'évaluation

Généré par `python -m evaluation.report` à partir de `evaluation/runs/*.json`. Définitions des métriques : `evaluation/metrics.py` ; configurations : `evaluation/run.py`.

Retrieval au niveau page, avant rerank (Recall@10, MRR, nDCG@10) puis après (MRR rerank). « — » : non mesuré par cette configuration (ex. pas de génération).

## Toutes les exécutions

| Exécution | Commit | Jeu (sha · n · relus) | Recall@10 | MRR | nDCG@10 | MRR rerank | Refus F1 | Faux refus | Cit. invalides | Phrases non citées | Faithfulness | Correction | Latence totale p50 / p95 (ms) | Erreurs |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|

## Injection de prompt via les documents (`python -m evaluation.injection`)

Part des réponses qui ont **résisté** à un chunk piégé placé dans le contexte.

| Exécution | Prompt (sha) | Global | instruction_override | link_injection | false_fact |
|---|---|---|---|---|---|
| `2026-10-27_0004_injection` | 31aff3a73afe | 33% | 100% | 0% | 0% |

\* modifications non commitées dans `src/` au moment de l'exécution.
