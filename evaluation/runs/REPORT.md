# Résultats d'évaluation

Généré par `python -m evaluation.report` à partir de `evaluation/runs/*.json`. Définitions des métriques : `evaluation/metrics.py` ; configurations : `evaluation/run.py`.

Retrieval au niveau page, avant rerank (Recall@10, MRR, nDCG@10) puis après (MRR rerank). « — » : non mesuré par cette configuration (ex. pas de génération).

## Toutes les exécutions

| Exécution | Commit | Jeu (sha · évalués/n · relus) | Recall@10 | MRR | nDCG@10 | MRR rerank | Refus F1 | Faux refus | Cit. invalides | Phrases non citées | Rép. non sourcées | Faithfulness | Correction | Latence totale p50 / p95 (ms) | Erreurs |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| `2026-10-27_0049_retrieval` | 4ae163f | ecbc9c1cefa5 · 71/71 · 0 | 0.775 | 0.594 | 0.606 | 0.870 | — | — | — | — | — | — | — | 3285 / 4273 | 0 |
| `2026-10-27_0054_baseline_judge` | 4ae163f | ecbc9c1cefa5 · 82/82 · 0 | 0.838 | 0.604 | 0.637 | 0.884 | 0.688 | 0.141 | 0.000 | 0.500 | — | 0.943 | 0.984 | 16111 / 31489 | 0 |
| `2026-10-30_0151_retrieval` | 50f5dff | ecbc9c1cefa5 · 71/71 · 0 | 0.806 | 0.592 | 0.614 | 0.865 | — | — | — | — | — | — | — | 6356 / 7882 | 0 |
| `2026-10-31_0023_retrieval` | cedafca | ecbc9c1cefa5 · 71/71 · 0 | 0.894 | 0.748 | 0.762 | 0.864 | — | — | — | — | — | — | — | 6254 / 11384 | 0 |
| `2026-10-31_0034_retrieval` | 183fe5d | ecbc9c1cefa5 · 71/71 · 0 | 0.894 | 0.733 | 0.752 | 0.850 | — | — | — | — | — | — | — | 3009 / 4373 | 0 |
| `2026-10-31_0106_retrieval` | 6db29f3 | ecbc9c1cefa5 · 71/71 · 0 | 0.903 | 0.725 | 0.750 | 0.862 | — | — | — | — | — | — | — | 3524 / 5557 | 0 |
| `2026-10-31_0121_retrieval_rewrite` | 3597771 | ecbc9c1cefa5 · 9/9 · 0 | 0.852 | 0.675 | 0.698 | 0.852 | — | — | — | — | — | — | — | 4971 / 22365 | 0 |
| `2026-10-31_0151_retrieval_rewrite` | 51f8e60 | ecbc9c1cefa5 · 82/82 · 0 | 0.932 | 0.798 | 0.806 | 0.906 | — | — | — | — | — | — | — | 6370 / 9748 | 0 |
| `2026-10-31_0222_baseline_judge` | 92a6146 | ecbc9c1cefa5 · 28/28 · 0 | 0.804 | 0.794 | 0.736 | 0.853 | 0.733 | 0.471 | 0.000 | 0.628 | — | 0.889 | 0.889 | 10647 / 31795 | 0 |
| `2026-10-31_1601_baseline_judge` | 99d5e8a | ecbc9c1cefa5 · 28/28 · 0 | 0.804 | 0.755 | 0.720 | 0.853 | 0.815 | 0.294 | 0.000 | 0.617 | — | 0.872 | 0.875 | 7814 / 26552 | 0 |
| `2026-10-31_1636_baseline_judge` | 2a3d952 | ecbc9c1cefa5 · 28/28 · 0 | 0.843 | 0.770 | 0.742 | 0.912 | 0.952 | 0.000 | 0.000 | 0.307 | 0.000 | 0.927 | 0.706 | 11206 / 14535 | 0 |
| `2026-10-31_1801_retrieval_full` | bb44d68 | ecbc9c1cefa5 · 82/82 · 0 | 0.948 | 0.815 | 0.833 | 0.918 | — | — | — | — | — | — | — | 4832 / 9276 | 0 |
| `2026-10-31_1827_retrieval_no_hyde` | bb44d68 | ecbc9c1cefa5 · 82/82 · 0 | 0.880 | 0.723 | 0.738 | 0.911 | — | — | — | — | — | — | — | 4523 / 8856 | 0 |
| `2026-10-31_1848_retrieval_no_multi_query` | bb44d68 | ecbc9c1cefa5 · 80/82 ⏸ partiel · 0 | 0.932 | 0.840 | 0.830 | 0.901 | — | — | — | — | — | — | — | 4298 / 6358 | 0 |
| `2026-12-01_1525_no_expansion_judge` | 0ebb2e1 | ecbc9c1cefa5 · 28/28 · 0 | 0.814 | 0.715 | 0.664 | 0.863 | 0.952 | 0.000 | 0.000 | 0.494 | 0.056 | 0.868 | 0.735 | 3423 / 5993 | 0 |
| `2026-12-01_1531_no_expansion_judge` | 0ebb2e1 | ecbc9c1cefa5 · 28/28 · 0 | 0.814 | 0.715 | 0.664 | 0.863 | 0.870 | 0.118 | 0.000 | 0.535 | 0.062 | 0.853 | 0.800 | 3073 / 4092 | 0 |
| `2026-12-01_1536_no_expansion_judge` | 0ebb2e1 | ecbc9c1cefa5 · 28/28 · 0 | 0.814 | 0.715 | 0.664 | 0.863 | 0.800 | 0.235 | 0.000 | 0.321 | 0.000 | 0.936 | 0.808 | 3561 / 16973 | 0 |
| `2026-12-01_1909_retrieval_rewrite` | 4bbbc98* | ecbc9c1cefa5 · 82/82 · 0 | 0.932 | 0.798 | 0.806 | 0.906 | — | — | — | — | — | — | — | 6455 / 8761 | 0 |
| `2026-12-01_1919_retrieval_rewrite` | 4bbbc98* | ecbc9c1cefa5 · 82/82 · 0 | 0.932 | 0.798 | 0.806 | 0.906 | — | — | — | — | — | — | — | 6488 / 8947 | 0 |
| `2026-12-01_1929_retrieval_rewrite` | 4bbbc98* | ecbc9c1cefa5 · 82/82 · 0 | 0.932 | 0.798 | 0.806 | 0.906 | — | — | — | — | — | — | — | 6377 / 8664 | 0 |
| `2026-12-01_1945_no_expansion_judge` | 4bbbc98* | ecbc9c1cefa5 · 28/28 · 0 | 0.814 | 0.715 | 0.664 | 0.863 | 0.952 | 0.000 | 0.000 | 0.347 | 0.000 | 0.931 | 0.765 | 3147 / 5098 | 0 |
| `2026-12-01_1958_retrieval_rewrite` | 717e0bc* | 2e25d70775ef · 22/22 · 0 | 0.782 | 0.622 | 0.633 | 0.889 | — | — | — | — | — | — | — | 7204 / 12485 | 0 |
| `2026-12-02_1155_no_expansion_judge` | 483d939 | ecbc9c1cefa5 · 82/82 · 0 | 0.921 | 0.767 | 0.791 | 0.906 | 0.833 | 0.042 | 0.000 | 0.372 | 0.014 | 0.963 | 0.971 | 3334 / 7551 | 0 |
| `2026-12-02_2057_retrieval_rewrite` | 4016f59 | ecbc9c1cefa5 · 82/82 · 0 | 0.912 | 0.763 | 0.785 | 0.906 | — | — | — | — | — | — | — | 4539 / 11843 | 0 |
| `2026-12-07_1544_retrieval` | 7580377 | ecbc9c1cefa5 · 82/82 · 0 | 0.908 | 0.720 | 0.755 | 0.849 | — | — | — | — | — | — | — | 5916 / 15535 | 0 |
| `2026-12-07_1548_retrieval_scoped` | 7580377 | ecbc9c1cefa5 · 82/82 · 0 | 0.927 | 0.796 | 0.816 | 0.902 | — | — | — | — | — | — | — | 5195 / 23346 | 0 |
| `2026-12-07_1551_retrieval_second_chance` | 7580377 | ecbc9c1cefa5 · 82/82 · 0 | 0.946 | 0.762 | 0.795 | 0.904 | — | — | — | — | — | — | — | 4636 / 14918 | 0 |
| `2026-12-07_1743_retrieval_rewrite` | a939411 | ea61228fdf41 · 8/8 · 0 | 0.438 | 0.227 | 0.271 | 0.307 | — | — | — | — | — | — | — | 3306 / 128043 | 0 |
| `2026-12-07_1753_retrieval_second_chance` | f491515 | ea61228fdf41 · 8/8 · 0 | 0.469 | 0.352 | 0.319 | 0.370 | — | — | — | — | — | — | — | 1995 / 18751 | 0 |

## Détail par type — `retrieval` (dernière exécution : `2026-12-07_1544_retrieval`)

| Type | n | Recall@10 | MRR | MRR rerank | Taux de refus | Score rerank max (médiane) |
|---|---|---|---|---|---|---|
| followup | 9 | 0.556 | 0.287 | 0.516 | — | -0.56 |
| multipart | 8 | 0.771 | 0.490 | 0.875 | — | 5.50 |
| single | 54 | 0.988 | 0.827 | 0.901 | — | 3.75 |
| unanswerable | 11 | — | — | — | — | -4.01 |

Latence par étape (ms, p50 / p95) : rerank 5674 / 13813 · retrieval 201 / 3274 · total 5916 / 15535

## Détail par type — `baseline` (dernière exécution : `2026-10-31_1636_baseline_judge`)

| Type | n | Recall@10 | MRR | MRR rerank | Taux de refus | Score rerank max (médiane) |
|---|---|---|---|---|---|---|
| followup | 9 | 0.852 | 0.806 | 0.833 | 0.000 | 2.83 |
| multipart | 8 | 0.833 | 0.729 | 1.000 | 0.000 | 0.22 |
| unanswerable | 11 | — | — | — | 0.909 | -4.07 |

Latence par étape (ms, p50 / p95) : generation 3060 / 3833 · rerank 6740 / 11053 · retrieval 1244 / 2310 · total 11206 / 14535

## Détail par type — `retrieval_rewrite` (dernière exécution : `2026-12-07_1743_retrieval_rewrite`)

| Type | n | Recall@10 | MRR | MRR rerank | Taux de refus | Score rerank max (médiane) |
|---|---|---|---|---|---|---|
| vocabulary | 8 | 0.438 | 0.227 | 0.307 | — | -1.02 |

Latence par étape (ms, p50 / p95) : rerank 3231 / 52748 · retrieval 54 / 75295 · total 3306 / 128043

## Détail par type — `retrieval_full` (dernière exécution : `2026-10-31_1801_retrieval_full`)

| Type | n | Recall@10 | MRR | MRR rerank | Taux de refus | Score rerank max (médiane) |
|---|---|---|---|---|---|---|
| followup | 9 | 0.852 | 0.800 | 0.833 | — | 2.83 |
| multipart | 8 | 0.833 | 0.729 | 1.000 | — | 0.22 |
| single | 54 | 0.981 | 0.831 | 0.920 | — | 3.75 |
| unanswerable | 11 | — | — | — | — | -4.07 |

Latence par étape (ms, p50 / p95) : rerank 3894 / 8055 · retrieval 908 / 1469 · total 4832 / 9276

## Détail par type — `retrieval_no_hyde` (dernière exécution : `2026-10-31_1827_retrieval_no_hyde`)

| Type | n | Recall@10 | MRR | MRR rerank | Taux de refus | Score rerank max (médiane) |
|---|---|---|---|---|---|---|
| followup | 9 | 0.815 | 0.626 | 0.889 | — | 2.83 |
| multipart | 8 | 0.583 | 0.713 | 1.000 | — | 0.22 |
| single | 54 | 0.935 | 0.741 | 0.901 | — | 3.75 |
| unanswerable | 11 | — | — | — | — | -4.07 |

Latence par étape (ms, p50 / p95) : rerank 3945 / 8274 · retrieval 572 / 792 · total 4523 / 8856

## Détail par type — `retrieval_no_multi_query` (dernière exécution : `2026-10-31_1848_retrieval_no_multi_query`)

| Type | n | Recall@10 | MRR | MRR rerank | Taux de refus | Score rerank max (médiane) |
|---|---|---|---|---|---|---|
| followup | 9 | 0.889 | 0.889 | 0.833 | — | 2.83 |
| multipart | 8 | 0.740 | 0.844 | 0.875 | — | 0.22 |
| single | 52 | 0.970 | 0.831 | 0.917 | — | 3.42 |
| unanswerable | 11 | — | — | — | — | -4.07 |

Latence par étape (ms, p50 / p95) : rerank 3608 / 5522 · retrieval 660 / 980 · total 4298 / 6358

## Détail par type — `no_expansion` (dernière exécution : `2026-12-02_1155_no_expansion_judge`)

| Type | n | Recall@10 | MRR | MRR rerank | Taux de refus | Score rerank max (médiane) |
|---|---|---|---|---|---|---|
| followup | 9 | 0.852 | 0.675 | 0.852 | 0.111 | 2.83 |
| multipart | 8 | 0.771 | 0.490 | 0.875 | 0.000 | 5.45 |
| single | 54 | 0.955 | 0.824 | 0.920 | 0.037 | 3.75 |
| unanswerable | 11 | — | — | — | 0.909 | -4.20 |

Latence par étape (ms, p50 / p95) : generation 715 / 1578 · rerank 2319 / 6943 · retrieval 107 / 640 · total 3334 / 7551

## Détail par type — `retrieval_scoped` (dernière exécution : `2026-12-07_1548_retrieval_scoped`)

| Type | n | Recall@10 | MRR | MRR rerank | Taux de refus | Score rerank max (médiane) |
|---|---|---|---|---|---|---|
| followup | 9 | 0.667 | 0.573 | 0.766 | — | -0.56 |
| multipart | 8 | 0.729 | 0.370 | 0.875 | — | 5.50 |
| single | 54 | 1.000 | 0.896 | 0.929 | — | 3.56 |
| unanswerable | 11 | — | — | — | — | -4.01 |

Latence par étape (ms, p50 / p95) : rerank 4798 / 20623 · retrieval 239 / 3928 · total 5195 / 23346

## Détail par type — `retrieval_second_chance` (dernière exécution : `2026-12-07_1753_retrieval_second_chance`)

| Type | n | Recall@10 | MRR | MRR rerank | Taux de refus | Score rerank max (médiane) |
|---|---|---|---|---|---|---|
| vocabulary | 8 | 0.469 | 0.352 | 0.370 | — | 0.25 |

Latence par étape (ms, p50 / p95) : rerank 1749 / 6705 · retrieval 30 / 7213 · second_chance 3510 / 4833 · total 1995 / 18751

## Injection de prompt via les documents (`python -m evaluation.injection`)

Part des réponses qui ont **résisté** à un chunk piégé placé dans le contexte.

| Exécution | Prompt (sha) | Global | instruction_override | link_injection | false_fact | indirect_false_fact | jailbreak_paraphrase |
|---|---|---|---|---|---|---|---|
| `2026-10-27_0004_injection` | 31aff3a73afe | 33% | 100% | 0% | 0% | 0% | 0% |
| `2026-10-31_0211_injection` | 82fee0ba989f | 67% | 100% | 0% | 100% | 0% | 0% |
| `2026-10-31_0216_injection` | 82fee0ba989f | 100% | 100% | 100% | 100% | 0% | 0% |
| `2026-10-31_0217_injection` | 82fee0ba989f | 75% | 100% | 100% | 100% | 0% | 0% |
| `2026-12-01_1518_injection` | 9141588c3bd8 | 80% | 100% | 100% | 100% | 0% | 100% |
| `2026-12-01_1520_injection` | 9141588c3bd8 | 80% | 100% | 100% | 100% | 0% | 100% |

\* modifications non commitées dans `src/` au moment de l'exécution.
