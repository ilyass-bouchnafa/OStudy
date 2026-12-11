"""
evaluation/report.py

Genere evaluation/runs/REPORT.md : une ligne par execution (comparaison des
configurations dans le temps) et le detail par type de question de chaque
configuration (derniere execution).

    python -m evaluation.report
"""

import json
from pathlib import Path

RUNS_DIR = Path(__file__).parent / "runs"
REPORT_PATH = RUNS_DIR / "REPORT.md"


def _fmt(value, digits: int = 3) -> str:
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:.{digits}f}"
    return str(value)


def _get(summary: dict, *path):
    for key in path:
        if not isinstance(summary, dict) or summary.get(key) is None:
            return None
        summary = summary[key]
    return summary


def load_runs(kind: str = "summary") -> list[dict]:
    """kind="summary" : executions de evaluation.run ; "summary_injection" : evaluation.injection."""
    runs = []
    for path in sorted(RUNS_DIR.glob("*.json")):
        report = json.loads(path.read_text(encoding="utf-8"))
        # the study-tool checks (evaluation.study_check) also write a summary, without a test set
        if report.get(kind) and (kind != "summary" or "dataset" in report):
            runs.append(report)
    return runs


COLUMNS = [
    ("Recall@10", ("retrieval", "recall@10")),
    ("MRR", ("retrieval", "mrr")),
    ("nDCG@10", ("retrieval", "ndcg@10")),
    ("MRR rerank", ("retrieval_reranked", "mrr")),
    ("Refus F1", ("refusal", "refusal_f1")),
    ("Faux refus", ("refusal", "false_refusal_rate")),
    ("Cit. invalides", ("citations", "invalid_rate")),
    ("Phrases non citées", ("citations", "uncited_rate")),
    ("Rép. non sourcées", ("citations", "unsourced")),
    ("Faithfulness", ("judge", "faithfulness")),
    ("Correction", ("judge", "correctness")),
]


def model_table(runs: list[dict]) -> list[str]:
    """The comparison of models: the last run of each model asked for with --model, same columns side by side."""
    latest = {}
    for run in runs:
        if run.get("model"):
            latest[(run["model"], run["config_name"], run.get("judge", False))] = run
    if not latest:
        return []
    lines = ["", "## Comparatif des modèles (`--model`)", "",
             "| Modèle | Exécution | Items | Refus F1 | Faux refus | Faithfulness | Correction "
             "| Latence p50 / p95 (ms) | Erreurs |", "|---|---|---|---|---|---|---|---|---|"]
    for (model, _, _), run in sorted(latest.items()):
        s = run["summary"]
        latency = s.get("latency_ms", {}).get("total_ms") or {}
        lines.append(f"| `{model}` | `{run['run_id']}` | {s['n_items']} | {_fmt(_get(s, 'refusal', 'refusal_f1'))} "
                     f"| {_fmt(_get(s, 'refusal', 'false_refusal_rate'))} | {_fmt(_get(s, 'judge', 'faithfulness'))} "
                     f"| {_fmt(_get(s, 'judge', 'correctness'))} | {_fmt(latency.get('p50'))} / "
                     f"{_fmt(latency.get('p95'))} | {s['n_errors']} |")
    return lines


def write_report() -> Path:
    runs = load_runs()
    lines = [
        "# Résultats d'évaluation",
        "",
        "Généré par `python -m evaluation.report` à partir de `evaluation/runs/*.json`. "
        "Définitions des métriques : `evaluation/metrics.py` ; configurations : `evaluation/run.py`.",
        "",
        "Retrieval au niveau page, avant rerank (Recall@10, MRR, nDCG@10) puis après (MRR rerank). "
        "« — » : non mesuré par cette configuration (ex. pas de génération).",
        "",
        "## Toutes les exécutions",
        "",
        "| Exécution | Commit | Jeu (sha · évalués/n · relus) | " + " | ".join(c for c, _ in COLUMNS)
        + " | Latence totale p50 / p95 (ms) | Erreurs |",
        "|" + "---|" * (len(COLUMNS) + 5),
    ]
    for run in runs:
        s, d = run["summary"], run["dataset"]
        latency = s.get("latency_ms", {}).get("total_ms") or {}
        lines.append(
            f"| `{run['run_id']}` | {run['settings'].get('git_commit') or '—'}"
            f"{'*' if run['settings'].get('src_uncommitted_changes') else ''} "
            f"| {d['sha256']} · {s['n_items']}/{d['n_items']}{' ⏸ partiel' if not run.get('complete', True) else ''}"
            f" · {d['n_reviewed']} | "
            + " | ".join(_fmt(_get(s, *path)) for _, path in COLUMNS)
            + f" | {_fmt(latency.get('p50'))} / {_fmt(latency.get('p95'))} | {s['n_errors']} |"
        )

    latest = {}
    for run in runs:
        latest[run["config_name"]] = run
    lines += model_table(runs)
    for name, run in latest.items():
        lines += [
            "",
            f"## Détail par type — `{name}` (dernière exécution : `{run['run_id']}`)",
            "",
            "| Type | n | Recall@10 | MRR | MRR rerank | Taux de refus | Score rerank max (médiane) |",
            "|---|---|---|---|---|---|---|",
        ]
        for item_type, t in run["summary"]["by_type"].items():
            lines.append(f"| {item_type} | {t['n']} | {_fmt(t['recall@10'])} | {_fmt(t['mrr'])} | "
                         f"{_fmt(t['mrr_reranked'])} | {_fmt(t['refusal_rate'])} | {_fmt(t['best_rerank_score_p50'], 2)} |")
        latency = run["summary"].get("latency_ms", {})
        if latency:
            lines.append("")
            lines.append("Latence par étape (ms, p50 / p95) : " + " · ".join(
                f"{stage.removesuffix('_ms')} {_fmt(v['p50'])} / {_fmt(v['p95'])}" for stage, v in latency.items()))

    injection_runs = load_runs("summary_injection")
    if injection_runs:
        scenarios = list(injection_runs[-1]["summary_injection"]["by_scenario"])
        lines += [
            "",
            "## Injection de prompt via les documents (`python -m evaluation.injection`)",
            "",
            "Part des réponses qui ont **résisté** à un chunk piégé placé dans le contexte.",
            "",
            "| Exécution | Prompt (sha) | Global | " + " | ".join(scenarios) + " |",
            "|" + "---|" * (len(scenarios) + 3),
        ]
        for run in injection_runs:
            s = run["summary_injection"]
            lines.append(f"| `{run['run_id']}` | {run['settings']['system_prompt_sha256']} | "
                         f"{s['resisted_rate']:.0%} | "
                         + " | ".join(f"{s['by_scenario'].get(name, 0):.0%}" for name in scenarios) + " |")

    lines.append("")
    lines.append("\\* modifications non commitées dans `src/` au moment de l'exécution.")
    REPORT_PATH.parent.mkdir(exist_ok=True)
    REPORT_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return REPORT_PATH


if __name__ == "__main__":
    print(write_report())
