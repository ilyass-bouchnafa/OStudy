import pytest

from src.generation.citation_guard import (
    build_context_with_ids,
    resolve_citations,
    strip_cx_for_eval,
)
from tests.conftest import make_chunk


@pytest.fixture
def id_to_chunk():
    chunks = [
        make_chunk("x1", "Le filtre median...", source="TI.pdf", page=12, section_title="2. Filtres"),
        make_chunk("x2", "Le filtre moyenneur...", source="TI.pdf", page=13),
    ]
    _, mapping = build_context_with_ids(chunks)
    return mapping


def test_context_labels_each_chunk_with_its_source():
    context, mapping = build_context_with_ids([make_chunk("x", "abc", source="a.pdf", page=3)])
    assert list(mapping) == ["C1"]
    assert context.startswith("[C1] (source: a.pdf, page 3)")


def test_valid_citations_are_resolved_to_file_and_page(id_to_chunk):
    answer, sources = resolve_citations("Il supprime le bruit [C1].", id_to_chunk)
    assert answer == "Il supprime le bruit [TI.pdf, Page 12]."
    assert [s["page"] for s in sources] == [12]


def test_hallucinated_ids_are_removed(id_to_chunk):
    answer, sources = resolve_citations("Fait invente [C9].", id_to_chunk)
    assert "[C9]" not in answer
    assert sources == []


def test_each_source_is_listed_once(id_to_chunk):
    _, sources = resolve_citations("A [C1]. B [C1]. C [C2].", id_to_chunk)
    assert [s["page"] for s in sources] == [12, 13]


def test_strip_cx_for_eval_keeps_punctuation():
    assert strip_cx_for_eval("Il lisse l'image [C1][C2].") == "Il lisse l'image."


@pytest.mark.xfail(reason="TODO 3.8 : la regex ne reconnait pas [C1, C2]", strict=True)
def test_grouped_citations_are_resolved(id_to_chunk):
    answer, _ = resolve_citations("Deux filtres [C1, C2].", id_to_chunk)
    assert "[C1" not in answer
