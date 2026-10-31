import pytest

from src.ingestion import file_registry


@pytest.fixture(autouse=True)
def isolated_file_registry(tmp_path, monkeypatch):
    """Aucun test n'ecrit dans le vrai registre data/file_registry.db."""
    monkeypatch.setattr(file_registry, "DB_PATH", tmp_path / "file_registry.db")


@pytest.fixture(autouse=True)
def no_injection_classifier(monkeypatch):
    """Aucun test n'appelle le classifieur d'injection (Groq) a l'ingestion."""
    from src.generation import injection_guard
    monkeypatch.setattr(injection_guard, "INJECTION_CLASSIFIER", False)


def make_chunk(uid: str, text: str = "texte", **meta) -> dict:
    """Chunk au format produit par qdrant_store.hybrid_search()."""
    metadata = {
        "chunk_uid": uid,
        "source": meta.pop("source", "cours.pdf"),
        "page": meta.pop("page", 1),
        **meta,
    }
    return {"text": text, "metadata": metadata}
