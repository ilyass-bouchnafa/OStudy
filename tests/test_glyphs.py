"""Bullets and symbols of the private use area are removed from the extracted text, nothing else."""

from src.ingestion.glyphs import clean_glyphs


def test_bullets_glued_to_words_become_spaces():
    raw = "Organisation logique du SGF\nNom et extension\nL’extension peut être \nObligatoire"
    assert clean_glyphs(raw) == "Organisation logique du SGF\nNom et extension\nL’extension peut être\nObligatoire"


def test_symbols_inside_a_line_leave_one_space():
    assert clean_glyphs("x  3 et yz") == "x 3 et y z"


def test_a_text_without_them_is_returned_as_it_is():
    text = "Un i-nœud regroupe les métadonnées.  Deux espaces restent.\n\n  Indentation gardée."
    assert clean_glyphs(text) is text


def test_other_scripts_and_symbols_are_kept():
    text = " شفرة قيصر : x ≤ 3, α → β, ∑ xᵢ"
    assert clean_glyphs(text) == "شفرة قيصر : x ≤ 3, α → β, ∑ xᵢ"


def test_extracted_pages_come_out_clean(monkeypatch):
    from src.ingestion import file_router

    class Loader:
        def __init__(self, path):
            pass

        def load(self):
            from langchain.schema import Document
            return [Document(page_content="Obligatoire\nExigée par un logiciel", metadata={"page": 0})]

    monkeypatch.setattr(file_router, "PyPDFLoader", Loader)
    monkeypatch.setattr(file_router, "_ocr_blank_pages", lambda *args: {})
    pages = file_router.extract_text_from_bytes(b"%PDF", "SGF.pdf", "pdf")
    assert pages[0]["text"] == "Obligatoire\nExigée par un logiciel" and pages[0]["page"] == 1


def test_the_index_is_cleaned_in_place_and_only_where_needed(monkeypatch):
    from qdrant_client import QdrantClient

    from src.ingestion import clean_glyphs_index
    from src.retrieval import qdrant_store
    from tests.conftest import make_chunk
    dim = qdrant_store.embedding_dimension()
    monkeypatch.setattr(qdrant_store, "_client", QdrantClient(":memory:"))
    monkeypatch.setattr(qdrant_store, "embed_texts", lambda texts: [[1.0] + [0.0] * (dim - 1)] * len(texts))
    monkeypatch.setattr(clean_glyphs_index, "embed_texts", lambda texts: [[0.0, 1.0] + [0.0] * (dim - 2)] * len(texts))
    qdrant_store.index_chunks([make_chunk("a", "Obligatoire"), make_chunk("b", "Facultative")])
    name = qdrant_store._collection()
    assert clean_glyphs_index.clean_collection(name, dry_run=True) == (2, 1)
    assert clean_glyphs_index.clean_collection(name) == (2, 1)
    points = {p.payload["chunk_uid"]: p for p in qdrant_store.get_client().scroll(name, with_vectors=True)[0]}
    assert points["a"].payload["text"] == "Obligatoire" and points["b"].payload["text"] == "Facultative"
    assert points["a"].vector[qdrant_store.DENSE_VECTOR_NAME][1] > 0.9          # computed again
    assert points["b"].vector[qdrant_store.DENSE_VECTOR_NAME][0] > 0.9          # untouched
    assert clean_glyphs_index.clean_collection(name) == (2, 0)
