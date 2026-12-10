"""
Two accounts on one server never see each other's documents, searches,
conversations, settings, keys, skills, usage or Drive tokens.
Ines makes the first account (the computer's owner, workspace "local");
Yanis the second one (his own workspace).
"""
from contextlib import closing

import pytest
from fastapi.testclient import TestClient
from qdrant_client import QdrantClient

from backend import main
from src import accounts, settings_store, skills, usage_store, workspace
from src.generation import conversation_store
from src.ingestion import file_registry, gdrive_loader, import_queue, sources
from src.llm import client as llm_client
from src.retrieval import qdrant_store
from tests.conftest import make_chunk

pytestmark = pytest.mark.real_sessions

DIM = 8
PASSWORD = "correct horse battery"


@pytest.fixture
def two():
    """(ines, yanis): a signed-in client each, and their workspace ids."""
    ines, yanis = TestClient(main.app), TestClient(main.app)
    assert ines.post("/auth/register", json={"email": "ines@example.com", "password": PASSWORD}).status_code == 201
    assert yanis.post("/auth/register", json={"email": "yanis@example.com", "password": PASSWORD}).status_code == 201
    workspace.set_strict(True)          # as the server runs: no data outside an account
    return ines, yanis, _workspace_of("ines@example.com"), _workspace_of("yanis@example.com")


def _workspace_of(email: str) -> str:
    with closing(accounts._connect()) as conn:
        return conn.execute("SELECT workspace FROM users WHERE email = ?", (email,)).fetchone()[0]


@pytest.fixture
def memory_qdrant(monkeypatch):
    monkeypatch.setattr(qdrant_store, "_client", QdrantClient(":memory:"))
    monkeypatch.setattr(qdrant_store, "_collection_ready", False)
    monkeypatch.setattr(qdrant_store, "_ready_others", set())
    monkeypatch.setattr(qdrant_store, "embedding_dimension", lambda: DIM)
    vector = [1.0] + [0.0] * (DIM - 1)
    monkeypatch.setattr(qdrant_store, "embed_texts", lambda texts: [vector] * len(texts))
    monkeypatch.setattr(qdrant_store, "embed_query", lambda text: vector)


def _record_file(drive_id: str, name: str) -> None:
    file_registry.record({"id": drive_id, "name": name, "path": name, "format": "pdf", "modifiedTime": "1",
                          "source_id": file_registry.MAIN_SOURCE}, n_chunks=1)


def test_the_first_account_keeps_the_existing_data(two):
    ines, yanis, local, other = two
    assert local == workspace.LOCAL and other != local
    with workspace.using(local):
        _record_file("old1", "Cours existant.pdf")
    assert [f["name"] for f in ines.get("/files").json()] == ["Cours existant.pdf"]
    assert yanis.get("/files").json() == []


def test_documents_and_search_stay_in_their_account(two, memory_qdrant):
    ines, yanis, local, other = two
    # The same Drive file indexed by both: same chunk ids, two collections, nothing overwritten
    with workspace.using(local):
        qdrant_store.index_chunks([make_chunk("same_c0", "Le TCP garantit l'ordre des paquets.", drive_id="d1")])
        _record_file("d1", "Reseaux.pdf")
    with workspace.using(other):
        qdrant_store.index_chunks([make_chunk("same_c0", "Le systeme de fichiers ext4 journalise.", drive_id="d1")])
        _record_file("d2", "Systemes.pdf")

    with workspace.using(local):
        found = qdrant_store.hybrid_search("paquets fichiers", k=10)
        assert [c["text"] for c in found] == ["Le TCP garantit l'ordre des paquets."]
    with workspace.using(other):
        found = qdrant_store.hybrid_search("paquets fichiers", k=10)
        assert [c["text"] for c in found] == ["Le systeme de fichiers ext4 journalise."]
        assert qdrant_store.count_points() == 1
    assert [f["name"] for f in ines.get("/files").json()] == ["Reseaux.pdf"]
    assert [f["name"] for f in yanis.get("/files").json()] == ["Systemes.pdf"]
    assert yanis.get("/files/d1/view").status_code == 404               # Ines's file, asked by its id


def test_conversations_and_feedback_stay_in_their_account(two):
    ines, yanis, local, other = two
    with workspace.using(local):
        conversation_store.append_message("t-ines", "human", "Qu'est-ce que le TCP ?")
        answer_id = conversation_store.append_message("t-ines", "ai", "Un protocole fiable.")
    assert [t["thread_id"] for t in ines.get("/threads").json()] == ["t-ines"]
    assert yanis.get("/threads").json() == []
    assert yanis.get("/history/t-ines").json() == []                    # her conversation, asked by its id
    assert yanis.put(f"/messages/{answer_id}/feedback", json={"thread_id": "t-ines", "rating": "up"}).status_code \
        == 404
    with workspace.using(local):
        assert conversation_store.list_feedback() == []


def test_keys_settings_skills_and_usage_stay_in_their_account(two):
    ines, yanis, local, other = two
    assert yanis.put("/settings/keys/groq", json={"api_key": "gsk_yanis_0123456789abcdef"}).status_code == 200
    groq = lambda c: next(p for p in c.get("/settings").json()["providers"] if p["name"] == "groq")  # noqa: E731
    assert groq(yanis)["key_source"] == "settings"
    assert groq(ines)["key_source"] != "settings"
    with workspace.using(local):
        assert settings_store.get_api_key("groq") is None

    oral = {"name": "Oral", "description": "Un script", "instructions": "Ecris un script oral de deux minutes.",
            "input_mode": "topic", "length": "short"}
    assert yanis.post("/skills", json=oral).status_code == 201
    assert "Oral" not in [s["name"] for s in ines.get("/skills").json()]
    with workspace.using(other):
        usage_store.record("groq", "openai/gpt-oss-20b", "rag", {"prompt_tokens": 10, "completion_tokens": 5})
    with workspace.using(local):
        assert usage_store.daily_usage() == [] and skills.list_skills() == ines.get("/skills").json()


def test_each_key_has_its_own_client(two, monkeypatch):
    _, _, local, other = two
    made = []
    monkeypatch.setattr(llm_client, "_make_client", lambda provider, asynchronous, api_key=None: made.append(api_key)
                        or object())
    with workspace.using(local):
        settings_store.set_api_key("groq", "gsk_ines_0123456789abcdef")
        mine = llm_client.get_client("groq")
    with workspace.using(other):
        settings_store.set_api_key("groq", "gsk_yanis_0123456789abcdef")
        his = llm_client.get_client("groq")
    assert mine is not his and made == ["gsk_ines_0123456789abcdef", "gsk_yanis_0123456789abcdef"]


def test_drive_tokens_and_imports_stay_in_their_account(two, tmp_path, monkeypatch):
    ines, yanis, local, other = two
    monkeypatch.setattr(gdrive_loader, "TOKEN_FILE", str(tmp_path / "credentials" / "token.json"))
    with workspace.using(other):
        his_token = gdrive_loader.token_file()
    with workspace.using(local):
        assert gdrive_loader.token_file() != his_token
    assert other in his_token and str(workspace.USERS_DIR) in his_token

    # Yanis has no Drive folder of .env: his import is kept in his own folder
    monkeypatch.setattr(import_queue, "_ensure_worker", lambda: None)
    with workspace.using(other):
        job = import_queue.submit(b"Le cours de Yanis.", "Notes.txt", ".txt")
        source = sources.imports_source()
        assert (workspace.USERS_DIR / other / "imports" / "Notes.txt").read_bytes() == b"Le cours de Yanis."
    assert job["status"] == import_queue.QUEUED
    assert [j["file_name"] for j in yanis.get("/imports").json()] == ["Notes.txt"]
    assert ines.get("/imports").json() == []
    assert source.id not in [s["id"] for s in ines.get("/sources").json()]


def test_only_the_computer_owner_reads_the_computer_folders(two, tmp_path):
    ines, yanis, local, other = two
    folder = tmp_path / "Cours"
    folder.mkdir()
    refused = yanis.post("/sources/local", json={"path": str(folder)})
    assert refused.status_code == 403
    assert yanis.get("/sources/browse", params={"path": str(tmp_path)}).status_code == 403
    assert ines.get("/sources/browse", params={"path": str(tmp_path)}).status_code == 200


def test_what_ostudy_knows_about_a_student_stays_in_their_account(two):
    ines, yanis, _, other = two
    assert ines.put("/learner/answers", json={"question": "age", "value": "18_plus"}).status_code == 200
    ines.put("/learner/answers", json={"question": "length", "value": "short"})
    ines.post("/learner/questionnaire/skip-all")
    assert [i["question"] for i in ines.get("/learner/profile").json()["items"]] == ["age", "length"]

    assert yanis.get("/learner/profile").json()["items"] == []
    assert yanis.get("/learner/questionnaire").json()["completed"] is False
    assert yanis.get("/learner/export").json()["answers"] == []
    yanis.post("/learner/erase")
    assert len(ines.get("/learner/profile").json()["items"]) == 2
    assert (workspace.folder(other) / "learner.db").exists()
