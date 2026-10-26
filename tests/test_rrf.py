from src.retrieval.rrf import reciprocal_rank_fusion
from tests.conftest import make_chunk


def test_document_ranked_well_in_several_lists_comes_first():
    a, b, c = make_chunk("a"), make_chunk("b"), make_chunk("c")
    fused = reciprocal_rank_fusion([[a, b, c], [b, c, a], [b, a]])
    assert [x["metadata"]["chunk_uid"] for x in fused] == ["b", "a", "c"]


def test_duplicates_are_merged_by_chunk_uid():
    fused = reciprocal_rank_fusion([[make_chunk("a")], [make_chunk("a")]])
    assert len(fused) == 1
    assert fused[0]["score"] == round(2 / 61, 5)


def test_top_n_limits_output():
    lists = [[make_chunk(str(i)) for i in range(10)]]
    assert len(reciprocal_rank_fusion(lists, top_n=3)) == 3


def test_inputs_are_not_mutated():
    a = make_chunk("a")
    reciprocal_rank_fusion([[a]])
    assert "score" not in a
