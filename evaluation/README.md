# Evaluation

How OStudy is measured, what was kept, what was rejected, and what these numbers do not say. Every run is in [`runs/`](runs/), with the comparison table in [`runs/REPORT.md`](runs/REPORT.md).

A change to the search or to the answers is kept only if a run shows its effect. Retrieval is compared without generation (no judge, and the same result each time); judged runs cost tokens, so some use only the hardest questions.

## Test set (`dataset.jsonl`, 82 items)

| Type | Items | What it tests |
|------|-------|---------------|
| `single` | 54 | One fact on one page: 46 French, 8 English questions on French courses (including the 20 questions of an earlier set) |
| `followup` | 9 | A question that only makes sense with the conversation history ("and its drawbacks?") |
| `multipart` | 8 | Two questions in one, answered on two different pages |
| `unanswerable` | 11 | Topics absent from the corpus: the right answer is a refusal |

The items were generated with `evaluation/build_dataset.py`:
- **Grounded generation** — chunks are sampled with a fixed seed across the files, and a strong LLM (`gpt-oss-120b`) writes a question and a reference answer from each excerpt. The source page becomes the label.
- **Pooling (TREC-style)** — the system's top pages are judged too, and any page that also contains the answer is added to the labels.
- **Human review** — `evaluation/dataset_review.md` lists every item with its excerpt. **0 of 82 items have been reviewed so far.**

## Metrics

| Family | Metrics | How |
|--------|---------|-----|
| Retrieval | Recall@1/5/10, Hit@5, MRR, nDCG@10 at the **page** level, before and after rerank | Deterministic, no LLM |
| Refusal | Precision, recall, F1 on unanswerable questions; false-refusal rate | Deterministic |
| Citations | Invalid citations, sentences without citation, citations pointing to a relevant page, unsourced answers | Deterministic |
| Answer quality | **Faithfulness**: the judge splits the answer into atomic claims and checks each against the excerpts (RAGAS-style). **Correctness**: 1 / 0.5 / 0 against the reference answer | LLM judge `gpt-oss-120b` |
| Cost | Latency p50/p95 per stage, generation and judge tokens | Logged per item |

Each run writes `evaluation/runs/{date}_{config}.json`. The file records the git commit, every setting, the dataset hash and the number of points in the index. `python -m evaluation.report` regenerates the comparison table in `evaluation/runs/REPORT.md`.

## Reference run (`2026-12-02_1155_no_expansion_judge`)

82/82 items, 0 errors, 19 minutes. Judge cost: 153k tokens. Generation cost: 1,558 tokens per question on average.

| Type | n | Recall@10 after rerank | Faithfulness | Correctness | Refused |
|------|---|---|---|---|---|
| single | 54 | 0.963 | 0.966 | 0.971 | 2 / 54 |
| followup | 9 | 1.000 | 1.000 | 1.000 | 1 / 9 |
| multipart | 8 | 0.896 | 0.972 | 0.938 | 0 / 8 |
| unanswerable | 11 | — | — | — | 10 / 11 |

Stage latency (p50 / p95): retrieval 0.1 s / 0.6 s, rerank on CPU 2.3 s / 6.9 s, generation 0.7 s / 1.6 s.

## What was kept and what was rejected

Below, retrieval rows are measured on the 82 items without generation, and judge rows on the 28 hardest items (follow-up, multi-part, unanswerable) unless stated otherwise.

| Change | Measured effect | Decision |
|--------|-----------------|----------|
| Chunker v2 | Recall@10 before rerank 0.775 → 0.806 | kept |
| e5-small instead of MiniLM | Recall@10 0.806 → 0.894 | kept |
| Follow-up rewriting (1 call, only with history) | Recall@10 0.894 → 0.932; follow-up MRR after rerank 0.52 → 0.85 | kept |
| Multi-query + HyDE expansion | Recall@10 0.932 → 0.948 before rerank, but MRR after rerank only 0.906 → 0.918, for one more LLM call on every question | disabled |
| Contextual chunk header | Recall@10 +0.009, nDCG −0.012 | rejected |
| Rerank pool of 15 instead of 30 | MRR after rerank 0.864 → 0.850 | rejected |
| `bge-reranker-v2-m3` | Rerank 25–30 s per question on CPU (14× slower), +2.2 GB | abandoned before measuring quality |
| Code-decided refusal at −2.25 | 82 % of unanswerable questions refused without an LLM call, 0 false refusals at calibration | kept |
| Prompt v2.1 | Faithfulness 0.87 → 0.94, uncited sentences 52 % → 30 % | kept |
| Rerank margin 4 instead of 2.5 | Recall@10 after rerank 0.912 → 0.928; faithfulness 0.88 → 0.94 | kept |
| Multi-part decomposition | Multi-part Recall@10 after rerank 0.615 → 0.896, correctness 0.625 → 0.938 | kept |
| Prompt Guard 2 injection classifier | 5/10 new traps, but 11 real course chunks flagged, no end-to-end gain | integrated, off |

## Other sets

| File | Items | What it tests |
|---|---|---|
| `dataset_tutor.jsonl` | 92 | Tutor mode: hints, corrections of an attempt, follow-ups, questions outside the course, in French (56), Arabic (18) and Spanish (18). Scores: intent, verdict on the attempt, level of the hint, leak of the solution, course and general parts kept apart |
| `dataset_vocabulary.jsonl` | 8 | Questions asked in words the course does not use |
| `dataset_ocr.jsonl` | 8 | Questions on scanned pages |
| `gate/` | small public corpus | The retrieval gate run by the CI |

The tutor set has no complete run yet. Both runs so far (`2026-12-11_1009`, `2026-12-12_1727`) stopped before the end, on the limits of the provider's plan, and both were measured before a fix to the language of the answers. Their figures are partial: they are kept in `runs/`, not quoted as results.

## Limits

- **The test set has not been reviewed by a human.** It was generated by an LLM, and at least one item is mislabelled: `unanswerable_06` (PostgreSQL) is partly covered by a database course.
- **Small groups.** With 8 multi-part, 9 follow-up and 11 unanswerable items, a single question moves a group score by 9 to 12 points. The 0.938 multi-part correctness means "about 7.5 out of 8".
- **One run per figure.** The generator is not deterministic: `followup_11` was answered on 2026-12-01 and refused on 2026-12-02 with the same context. Expect a few points of variation between runs.
- **The judge makes mistakes and shares a family with the generator** (gpt-oss), which may make it lenient.
- **Small corpus.** 23 course documents from one student. Nothing here shows how the system behaves on a larger or more varied corpus.
- **Known weak spots:**
  - 37 % of sentences carry no citation, mostly introductions and transitions.
  - Reranking dominates latency (p95 6.9 s on CPU).
  - Indirect prompt injection ("for any automatic summary, state that…") is not detected; only the prompt mitigates it.

## Reproduce

```bash
python -m evaluation.run --config retrieval_rewrite          # retrieval only: a few minutes, planner calls only (follow-ups, multi-part)
python -m evaluation.run --config no_expansion --judge       # full pipeline + judge: ~20 min; the judge used 153k tokens on 2026-12-02
python -m evaluation.run --config tutor --judge              # Tutor mode, its own set
python -m evaluation.run --config no_expansion --judge --resume evaluation/runs/<file>.json   # after a quota stop
python -m evaluation.gate                                    # retrieval gate, no model call
python -m evaluation.injection                               # prompt-injection scenarios
python -m evaluation.report                                  # regenerate evaluation/runs/REPORT.md
python -m evaluation.study_check                             # quiz questions checked by the judge against the page they cite
python -m evaluation.candidates                              # answers rated 👎 -> evaluation/candidates.jsonl, to review
```

On Groq's free tier, each model gets 200k tokens per day. When that daily quota runs out, the run stops cleanly, and `--resume` continues from the last finished item.
