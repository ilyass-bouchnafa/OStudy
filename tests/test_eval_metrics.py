import math

import pytest

from evaluation import metrics as m
from evaluation import said


def _chunk(drive_id, page):
    return {"drive_id": drive_id, "page": page}


# ---------------------------------------------------------------- retrieval

def test_ranked_pages_dedupes_chunks_of_the_same_page():
    chunks = [_chunk("A", 1), _chunk("A", 1), _chunk("B", 2), _chunk("A", 1), _chunk("A", 3)]
    assert m.ranked_pages(chunks) == [("A", 1), ("B", 2), ("A", 3)]


def test_retrieval_scores_on_a_known_ranking():
    chunks = [_chunk("X", 9), _chunk("A", 1), _chunk("Y", 4), _chunk("B", 2)]
    relevant = [{"drive_id": "A", "page": 1}, {"drive_id": "B", "page": 2}]

    s = m.retrieval_scores(chunks, relevant)

    assert s["recall@1"] == 0.0 and s["recall@3"] == 0.5 and s["recall@5"] == 1.0
    assert s["hit@1"] == 0.0 and s["hit@3"] == 1.0
    assert s["mrr"] == 0.5
    expected_ndcg = (1 / math.log2(3) + 1 / math.log2(5)) / (1 / math.log2(2) + 1 / math.log2(3))
    assert s["ndcg@10"] == pytest.approx(expected_ndcg)


def test_perfect_and_missing_rankings():
    relevant = [{"drive_id": "A", "page": 1}]
    assert m.retrieval_scores([_chunk("A", 1)], relevant)["ndcg@10"] == 1.0
    assert m.retrieval_scores([_chunk("Z", 1)], relevant)["mrr"] == 0.0


def test_page_labels_may_be_strings():
    assert m.retrieval_scores([_chunk("A", 1)], [{"drive_id": "A", "page": "1"}])["hit@1"] == 1.0


# ---------------------------------------------------------------- refusal

@pytest.mark.parametrize("answer", [
    "I cannot find this information in the provided documents.",
    "  I CANNOT find this\ninformation in the provided documents. ",
    "NO_ANSWER",
    "Je ne trouve pas cette information dans tes documents.",
])
def test_refusals_are_detected(answer):
    assert m.is_refusal(answer)


def test_normal_answer_is_not_a_refusal():
    assert not m.is_refusal("Le filtre median remplace chaque pixel par la mediane [C1].")


def test_refusal_scores():
    items = [
        {"answerable": False, "refused": True},   # right refusal
        {"answerable": False, "refused": False},  # hallucination probable
        {"answerable": True, "refused": True},    # false refusal
        {"answerable": True, "refused": False},
        {"answerable": True, "refused": False},
    ]
    s = m.refusal_scores(items)
    assert s["refusal_precision"] == 0.5
    assert s["refusal_recall"] == 0.5
    assert s["refusal_f1"] == 0.5
    assert s["false_refusal_rate"] == pytest.approx(1 / 3)


def test_refusal_scores_without_any_refusal():
    s = m.refusal_scores([{"answerable": True, "refused": False}])
    assert s["refusal_precision"] is None and s["false_refusal_rate"] == 0.0


# ---------------------------------------------------------------- citations

def test_cited_ids_include_grouped_forms():
    assert m.cited_ids("A [C1]. B [C2, C3]. C [C4; C1][C2].") == ["C1", "C2", "C3", "C4", "C1", "C2"]


def test_citation_scores():
    raw = (
        "Les filtres :\n"
        "- Le filtre median supprime le bruit poivre et sel [C1].\n"
        "- Le filtre moyenneur lisse l'image sans citation ici.\n"
        "Le filtre gaussien pondere les voisins [C9]."
    )
    s = m.citation_scores(raw, context_ids=["C1", "C2"],
                          id_to_page={"C1": ("A", 1), "C2": ("B", 5)},
                          relevant=[{"drive_id": "A", "page": 1}])
    assert s["n_citations"] == 2
    assert s["invalid_rate"] == 0.5          # C9 does not exist
    assert s["uncited_rate"] == pytest.approx(1 / 3)
    assert s["cited_relevant"] == 1.0        # the only valid citation points to a relevant page


def test_citation_scores_without_citation():
    s = m.citation_scores("Une reponse sans aucune source fournie.", context_ids=["C1"])
    assert s["invalid_rate"] is None and s["uncited_rate"] == 1.0


# ---------------------------------------------------------------- aggregation

def test_mean_ignores_undefined_values():
    assert m.mean([1.0, None, 0.0]) == 0.5
    assert m.mean([None]) is None


def test_percentile_nearest_rank():
    values = [10, 20, 30, 40, 50, 60, 70, 80, 90, 100]
    assert m.percentile(values, 50) == 50
    assert m.percentile(values, 95) == 100
    assert m.percentile([], 50) is None


def test_citation_after_the_full_stop_belongs_to_its_sentence():
    raw = "- Les reseaux de neurones simulent le cerveau. [C1]\n- Les algorithmes genetiques simulent la selection. [C2][C3]"
    assert m.uncited_rate(raw) == 0.0


def test_single_citation_at_the_end_does_not_cover_previous_sentences():
    raw = "- L'option -c affiche les n derniers caracteres.\n- L'option +c affiche a partir du n-ieme.\n\n[C1]"
    assert m.uncited_rate(raw) == 1.0


def test_uncited_rate_works_on_resolved_answers():
    answer = "Le filtre median supprime le bruit. [Cours TI.pdf, Page 86]\nIl preserve aussi les contours de l'image."
    assert m.uncited_rate(answer) == 0.5


def test_the_errors_kept_in_a_report_do_not_name_the_account():
    error = RuntimeError("Rate limit reached in organization `org_01abcDEF23` ('user_id': 'user_9XyZ4567')")
    assert said(error) == "Rate limit reached in organization `org_…` ('user_id': 'user_…')"
