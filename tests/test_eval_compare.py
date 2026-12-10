"""The comparison of models (evaluation.run --model) and the judge of full summaries (study_check --skill summary)."""
import asyncio
import json

from evaluation import report as report_module
from evaluation import run as runner
from evaluation import study_check
from src.llm import client as llm
from src.llm.providers import ModelRef
from tests.test_eval_run import _write_dataset


def test_a_run_for_one_model_puts_it_first_and_says_so(tmp_path, monkeypatch):
    monkeypatch.setattr(runner, "RUNS_DIR", tmp_path / "runs")
    monkeypatch.setattr(runner, "_settings_snapshot", lambda: {"git_commit": "test"})
    dataset = tmp_path / "dataset.jsonl"
    _write_dataset(dataset, ["q1"])
    seen = []

    async def fake(item, config, run_id, use_judge):
        seen.append(llm.model_for("rag"))
        return {"id": item["id"], "type": "single", "lang": "fr", "timings_ms": {"total_ms": 1}}
    monkeypatch.setattr(runner, "evaluate_item", fake)

    path = asyncio.run(runner.run("baseline", False, None, None, None, dataset_path=dataset,
                                  model="groq:openai/gpt-oss-120b"))

    assert seen == [ModelRef("groq", "openai/gpt-oss-120b")]
    assert path.name.endswith("_baseline_groq-openai-gpt-oss-120b.json")
    assert json.loads(path.read_text(encoding="utf-8"))["model"] == "groq:openai/gpt-oss-120b"


def test_the_report_puts_the_last_run_of_each_model_side_by_side(tmp_path, monkeypatch):
    monkeypatch.setattr(report_module, "RUNS_DIR", tmp_path)
    monkeypatch.setattr(report_module, "REPORT_PATH", tmp_path / "REPORT.md")
    for run_id, model, faithfulness in [("2026-12-10_0900_baseline_judge_a", "groq:a", 0.9),
                                        ("2026-12-10_1000_baseline_judge_a", "groq:a", 0.95),
                                        ("2026-12-10_1100_baseline_judge_b", "gemini:b", 0.8)]:
        summary = runner.summarize([{"id": "s", "type": "single", "lang": "fr", "timings_ms": {"total_ms": 100}}])
        summary["judge"] = {"faithfulness": faithfulness, "correctness": 1.0}
        (tmp_path / f"{run_id}.json").write_text(json.dumps({
            "run_id": run_id, "config_name": "baseline", "judge": True, "model": model,
            "settings": {"git_commit": "abc"}, "dataset": {"sha256": "d", "n_items": 1, "n_reviewed": 0},
            "summary": summary}), encoding="utf-8")

    text = report_module.write_report().read_text(encoding="utf-8")

    table = text[text.index("## Comparatif des modèles"):]
    assert "`groq:a` | `2026-12-10_1000_baseline_judge_a`" in table and "0.950" in table
    assert "`gemini:b`" in table and "`2026-12-10_0900_baseline_judge_a`" not in table


SUMMARY = """# Operating systems

## Processes
- A process is a program in execution with its own memory [Cours.pdf, Page 3].
- A thread shares the memory of its process [Cours.pdf, Page 4][Slides.pptx, Slide 2].

Scheduling decides which process runs. Round-robin gives each one a time slice [Cours.pdf, Page 7]. Short.
| Table | row |
"""


def test_a_summary_is_cut_into_sentences_with_the_pages_they_cite():
    sentences = study_check.summary_sentences(SUMMARY)
    assert [s["refs"] for s in sentences] == [[("Cours.pdf", 3)], [("Cours.pdf", 4), ("Slides.pptx", 2)], [],
                                              [("Cours.pdf", 7)]]
    assert sentences[0]["text"] == "A process is a program in execution with its own memory."
    assert sentences[2]["text"] == "Scheduling decides which process runs."


def test_each_cited_sentence_is_judged_against_the_text_of_its_pages(monkeypatch):
    prompts = []

    def chat_json(system, text):
        prompts.append(text)
        count = text.count("<sentence ")
        return {"verdicts": [{"n": n, "supported": n != 2, "useful": True} for n in range(1, count + 1)]}
    monkeypatch.setattr(study_check.eval_llm, "chat_json", chat_json)
    monkeypatch.setattr(study_check, "SUMMARY_BATCH", 2)
    cited = [s for s in study_check.summary_sentences(SUMMARY) if s["refs"]]
    pages = {("Cours.pdf", 3): "Un processus est un programme en execution.", ("Cours.pdf", 4): "Threads..."}

    verdicts = study_check.judge_summary(cited, pages)

    assert len(prompts) == 2                                           # 3 sentences, 2 a call
    assert "Un processus est un programme" in prompts[0] and "(not found)" in prompts[0]   # Slide 2 not indexed
    assert [v["supported"] for v in verdicts] == [True, False, True]
    summary = study_check.summarize([{"asked": 4, "questions": verdicts}])
    assert summary["supported"] == round(2 / 3, 3)
