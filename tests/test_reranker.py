import pytest

from src.retrieval import reranker
from tests.conftest import make_chunk


class FakeCrossEncoder:
    """Score = valeur numerique placee dans le texte du chunk."""

    def predict(self, pairs):
        return [float(text) for _, text in pairs]


@pytest.fixture(autouse=True)
def fake_model(monkeypatch):
    monkeypatch.setattr(reranker, "get_reranker", FakeCrossEncoder)


def _chunks(*scores):
    return [make_chunk(f"c{i}", str(s)) for i, s in enumerate(scores)]


def test_chunks_are_sorted_and_filtered_relative_to_the_best_score(monkeypatch):
    monkeypatch.setattr(reranker, "RELATIVE_MARGIN", 2.5)
    result = reranker.rerank("q", _chunks(-1.0, 3.0, 0.4, 0.6))
    # meilleur = 3.0, marge 2.5 -> seuil 0.5
    assert [c["rerank_score"] for c in result] == [3.0, 0.6]


def test_an_infinite_margin_keeps_the_top_k(monkeypatch):
    monkeypatch.setattr(reranker, "RELATIVE_MARGIN", float("inf"))
    assert [c["rerank_score"] for c in reranker.rerank("q", _chunks(3.0, -1.0, -7.0))] == [3.0, -1.0, -7.0]


def test_top_k_limits_the_result():
    assert len(reranker.rerank("q", _chunks(5, 5, 5, 5), top_k=2)) == 2


def test_below_the_floor_the_top_k_are_still_returned():
    result = reranker.rerank("q", _chunks(-9.0, -12.0, -20.0), top_k=2)
    assert [c["rerank_score"] for c in result] == [-9.0, -12.0]


def test_scores_are_plain_floats_for_json():
    (chunk,) = reranker.rerank("q", _chunks(1.5))
    assert type(chunk["rerank_score"]) is float


def test_no_chunk_no_model_call():
    assert reranker.rerank("q", []) == []
