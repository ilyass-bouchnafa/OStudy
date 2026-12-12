from evaluation import metrics
from evaluation.calibrate_refusal import calibrate, evaluate_threshold, scores_by_class
from src.generation.llm_chain import REFUSAL_MESSAGES


def test_separable_scores_give_a_perfect_threshold():
    best, _ = calibrate(answerable=[2.0, 3.5, 5.0], unanswerable=[-6.0, -4.5])
    assert -4.5 < best["threshold"] < 2.0
    assert best["f1"] == 1.0 and best["false_refusal_rate"] == 0.0


def test_false_refusals_are_capped():
    # an unanswerable near miss has a high score: catching it would cost too many false refusals
    answerable = [-1.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0]
    best, _ = calibrate(answerable, unanswerable=[-5.0, 1.5])  # default: 0 false refusals
    assert best["false_refusal_rate"] == 0.0 and best["recall"] == 0.5


def test_threshold_metrics():
    row = evaluate_threshold(0.0, answerable=[-1.0, 1.0], unanswerable=[-2.0, 2.0])
    assert (row["precision"], row["recall"], row["false_refusal_rate"]) == (0.5, 0.5, 0.5)


def test_scores_are_split_by_type_and_errors_ignored():
    report = {"items": [{"type": "single", "best_rerank_score": 3.0},
                        {"type": "unanswerable", "best_rerank_score": -4.0},
                        {"type": "single", "best_rerank_score": None},
                        {"type": "single", "error": "boom", "best_rerank_score": 1.0}]}
    assert scores_by_class(report) == ([3.0], [-4.0])


def test_every_localized_refusal_is_detected_by_the_metrics():
    assert all(metrics.is_refusal(message) for message in REFUSAL_MESSAGES.values())
