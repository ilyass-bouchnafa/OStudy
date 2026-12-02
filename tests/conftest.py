import os
import tempfile

# Avant tout import de src.* : llm_chain cree (et migre) la base des
# conversations a l'import ; les tests ne doivent jamais toucher la vraie.
os.environ["CONVERSATIONS_DB"] = os.path.join(tempfile.mkdtemp(prefix="driverag_tests_"), "conversations.db")

import pytest  # noqa: E402

from src.ingestion import file_registry  # noqa: E402


@pytest.fixture(autouse=True)
def isolated_conversations(tmp_path, monkeypatch):
    """Aucun test n'ecrit dans la vraie base data/conversations.db."""
    from src.generation import conversation_store
    monkeypatch.setattr(conversation_store, "DB_PATH", tmp_path / "conversations.db")
    conversation_store.init_db()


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
