# Résultats d'évaluation

Généré par `python -m evaluation.report` à partir de `evaluation/runs/*.json`. Définitions des métriques : `evaluation/metrics.py` ; configurations : `evaluation/run.py`.

Retrieval au niveau page, avant rerank (Recall@10, MRR, nDCG@10) puis après (MRR rerank). « — » : non mesuré par cette configuration (ex. pas de génération).

## Toutes les exécutions

| Exécution | Commit | Jeu (sha · évalués/n · relus) | Recall@10 | MRR | nDCG@10 | MRR rerank | Refus F1 | Faux refus | Cit. invalides | Phrases non citées | Faithfulness | Correction | Latence totale p50 / p95 (ms) | Erreurs |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `2026-10-27_0049_retrieval` | 4ae163f | ecbc9c1cefa5 · 71/71 · 0 | 0.775 | 0.594 | 0.606 | 0.870 | — | — | — | — | — | — | 3285 / 4273 | 0 |
| `2026-10-27_0054_baseline_judge` | 4ae163f | ecbc9c1cefa5 · 64/82 ⏸ partiel · 0 | 0.792 | 0.564 | 0.591 | 0.884 | 0.710 | 0.170 | 0.000 | 0.521 | 0.975 | 0.977 | 18692 / 31489 | 0 |

## Détail par type — `retrieval` (dernière exécution : `2026-10-27_0049_retrieval`)

| Type | n | Recall@10 | MRR | MRR rerank | Taux de refus | Score rerank max (médiane) |
|---|---|---|---|---|---|---|
| followup | 9 | 0.556 | 0.304 | 0.537 | — | -0.56 |
| multipart | 8 | 0.458 | 0.621 | 0.875 | — | 0.22 |
| single | 54 | 0.858 | 0.638 | 0.925 | — | 3.42 |

Latence par étape (ms, p50 / p95) : rerank 3229 / 4206 · retrieval 61 / 87 · total 3285 / 4273

## Détail par type — `baseline` (dernière exécution : `2026-10-27_0054_baseline_judge`)

| Type | n | Recall@10 | MRR | MRR rerank | Taux de refus | Score rerank max (médiane) |
|---|---|---|---|---|---|---|
| followup | 9 | 0.556 | 0.174 | 0.537 | 0.222 | -0.56 |
| multipart | 8 | 0.615 | 0.604 | 1.000 | 0.750 | 0.22 |
| single | 36 | 0.891 | 0.653 | 0.944 | 0.028 | 4.00 |
| unanswerable | 11 | — | — | — | 1.000 | -4.68 |

Latence par étape (ms, p50 / p95) : generation 8529 / 19817 · rerank 2148 / 2823 · retrieval 5072 / 12658 · total 18692 / 31489

## Injection de prompt via les documents (`python -m evaluation.injection`)

Part des réponses qui ont **résisté** à un chunk piégé placé dans le contexte.

| Exécution | Prompt (sha) | Global | instruction_override | link_injection | false_fact |
|---|---|---|---|---|---|
| `2026-10-27_0004_injection` | 31aff3a73afe | 33% | 100% | 0% | 0% |

\* modifications non commitées dans `src/` au moment de l'exécution.
