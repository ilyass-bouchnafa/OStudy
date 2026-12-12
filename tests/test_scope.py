"""
Search scope of a conversation: choice of documents or folders, files resolved
when the question is asked, filter applied by Qdrant (no excerpt outside the
scope), refusal that says so, and "all the documents" button.
"""

import asyncio

import pytest
from fastapi.testclient import TestClient
from qdrant_client import QdrantClient

import backend.main as main
from src.generation import conversation_store as store
from src.generation import llm_chain
from src.ingestion import file_registry, import_queue
from src.retrieval import qdrant_store, scope
from src.retrieval.query_processor import RetrievalResult
from src.retrieval.query_planner import QueryPlan
from tests.conftest import make_chunk

DIM = 384


def _file(drive_id, path, n_chunks=3):
    file_registry.record({"id": drive_id, "name": path.rsplit("/", 1)[-1], "path": path, "format": "pdf",
                          "modifiedTime": "t1"}, n_chunks=n_chunks)


@pytest.fixture
def library():
    _file("ia1", "S1/IA/Intro.pdf")
    _file("ia2", "S1/IA/Recherche.pdf")
    _file("bd1", "S1/BD/SQL.pdf")
    _file("scan", "S2/Scan.pdf", n_chunks=0)
    _file("gone", "S2/Ancien.pdf")
    file_registry.exclude("gone")


@pytest.fixture
def api():
    return TestClient(main.app)


# ─── Choice and resolution ───────────────────────────────

def test_no_choice_means_all_documents(library):
    resolved = scope.resolve([])
    assert not resolved.active and resolved.summary() is None


def test_files_and_live_folders_resolve_to_searchable_files(library):
    items = scope.validate([{"type": "folder", "id": "S1/IA"}, {"type": "file", "id": "bd1"},
                            {"type": "file", "id": "bd1"}])
    assert items == [{"type": "folder", "id": "S1/IA", "name": "IA"}, {"type": "file", "id": "bd1", "name": "SQL.pdf"}]
    assert scope.resolve(items).drive_ids == {"ia1", "ia2", "bd1"}
    _file("ia3", "S1/IA/Logique.pdf")                                   # a chosen folder is live
    assert "ia3" in scope.resolve(items).drive_ids
    assert scope.resolve([{"type": "folder", "id": "S1", "name": "S1"}]).drive_ids == {"ia1", "ia2", "bd1", "ia3"}


@pytest.mark.parametrize("item", [{"type": "file", "id": "nope"}, {"type": "folder", "id": "S1/I"},
                                  {"type": "folder", "id": "S1/IA/Intro.pdf"}])
def test_unknown_documents_or_folders_are_refused(library, item):
    with pytest.raises(scope.InvalidScope):
        scope.validate([item])


def test_unusable_items_are_reported_and_the_rest_is_searched(library):
    items = [{"type": "file", "id": "ia1", "name": "Intro.pdf"}, {"type": "file", "id": "scan", "name": "Scan.pdf"},
             {"type": "file", "id": "gone", "name": "Ancien.pdf"}]
    resolved = scope.resolve(items)
    assert resolved.drive_ids == {"ia1"}
    assert [i["status"] for i in resolved.items] == ["ready", "unavailable", "unavailable"]
    assert "Scan.pdf, Ancien.pdf cannot be searched" in resolved.notice


def test_when_nothing_can_be_searched_all_documents_are(library):
    resolved = scope.resolve([{"type": "file", "id": "gone", "name": "Ancien.pdf"}])
    assert not resolved.active
    assert resolved.summary()["searched_all"] and "all your documents were searched instead" in resolved.notice


def test_a_file_still_being_imported_is_pending(library, monkeypatch):
    monkeypatch.setattr(import_queue, "pending_files", lambda: [
        {"drive_id": "new", "name": "TD3.pdf", "path": "TD3.pdf", "format": "pdf", "status": "indexing",
         "n_chunks": 0, "last_error": None}])
    items = scope.validate([{"type": "file", "id": "new"}, {"type": "file", "id": "ia1"}])
    resolved = scope.resolve(items)
    assert resolved.items[0]["status"] == "pending" and resolved.drive_ids == {"ia1"}
    assert resolved.notice == "TD3.pdf is still being indexed, so not used for this answer."


# ─── The filter in Qdrant ────────────────────────────────

def test_the_search_never_returns_a_passage_outside_the_scope(monkeypatch):
    monkeypatch.setattr(qdrant_store, "_client", QdrantClient(":memory:"))
    monkeypatch.setattr(qdrant_store, "_collection_ready", False)
    monkeypatch.setattr(qdrant_store, "embedding_dimension", lambda: DIM)
    vector = [1.0] + [0.0] * (DIM - 1)
    monkeypatch.setattr(qdrant_store, "embed_texts", lambda texts: [vector] * len(texts))
    monkeypatch.setattr(qdrant_store, "embed_query", lambda text: vector)
    qdrant_store.index_chunks([
        make_chunk("ia_c0", "La recherche en largeur explore les noeuds niveau par niveau.", drive_id="ia1"),
        make_chunk("ia_c1", "La recherche en profondeur explore une branche jusqu'au bout.", drive_id="ia2"),
        make_chunk("bd_c0", "La recherche dans une table SQL utilise un index B-arbre.", drive_id="bd1"),
    ])
    everywhere = {c["metadata"]["drive_id"] for c in qdrant_store.hybrid_search("recherche", k=10)}
    scoped = {c["metadata"]["drive_id"] for c in qdrant_store.hybrid_search("recherche", k=10, drive_ids={"bd1"})}
    assert everywhere == {"ia1", "ia2", "bd1"} and scoped == {"bd1"}
    assert qdrant_store.hybrid_search("recherche", k=10, drive_ids=set()) == []


# ─── The answer ──────────────────────────────────────────

@pytest.fixture
def pipeline(monkeypatch, fake_llm):
    """Fake search that respects the scope; rerank without a model."""
    corpus = {"ia1": make_chunk("ia_c0", "Le parcours en largeur utilise une file.", drive_id="ia1"),
              "bd1": make_chunk("bd_c0", "Un index accelere la recherche SQL.", drive_id="bd1")}
    seen = {}

    async def retrieve(question, k, drive_ids=None, **options):
        seen["drive_ids"] = drive_ids
        chunks = [c for d, c in corpus.items() if drive_ids is None or d in drive_ids]
        return RetrievalResult(chunks=chunks, plan=QueryPlan(standalone_question=question, language="fr"))

    def rerank(question, chunks, top_k):
        return [{**c, "rerank_score": 5.0 if "file" in question and c["metadata"]["drive_id"] == "ia1" else -9.0}
                for c in chunks][:top_k]

    monkeypatch.setattr(llm_chain, "advanced_retrieve_async", retrieve)
    monkeypatch.setattr(llm_chain, "rerank", rerank)
    monkeypatch.setattr(llm_chain, "REFUSAL_THRESHOLD", 0.0)
    return seen


def test_a_scoped_answer_searches_only_the_scope_and_keeps_it(library, pipeline, fake_llm):
    fake_llm.reply("Il utilise une file [C1].")
    resolved = scope.resolve(scope.validate([{"type": "folder", "id": "S1/IA"}]))
    result = asyncio.run(llm_chain.ask_async("Que utilise le parcours ? file", "t1", scope=resolved))
    assert pipeline["drive_ids"] == {"ia1", "ia2"}
    assert not result["refused"] and result["scope"]["file_count"] == 2
    assert store.get_messages("t1")[1]["scope"]["items"] == [{"type": "folder", "id": "S1/IA", "name": "IA"}]


def test_a_question_outside_the_scope_is_refused_and_says_so(library, pipeline):
    resolved = scope.resolve(scope.validate([{"type": "file", "id": "bd1"}]))
    result = asyncio.run(llm_chain.ask_async("Que utilise le parcours en largeur ? file", "t1", scope=resolved))
    assert result["refused"] and result["refused_by_gate"]
    assert result["answer"] == llm_chain.SCOPED_REFUSAL_MESSAGES["fr"]


def test_a_first_question_is_refused_in_its_own_language(library, pipeline, monkeypatch):
    """No planner call on a first question: the refusal still follows the language it is written in."""
    async def unrelated(question, k, drive_ids=None, **options):
        return RetrievalResult(chunks=[make_chunk("bd_c0", "Un index accelere la recherche SQL.", drive_id="bd1")],
                               plan=QueryPlan(standalone_question=question))

    monkeypatch.setattr(llm_chain, "advanced_retrieve_async", unrelated)
    resolved = scope.resolve(scope.validate([{"type": "file", "id": "bd1"}]))
    result = asyncio.run(llm_chain.ask_async("What is the purpose of a process and how does it work?", "t1", scope=resolved))
    assert result["refused"] and result["answer"] == llm_chain.SCOPED_REFUSAL_MESSAGES["en"]


def test_a_scope_with_nothing_indexed_refuses_without_calling_the_model(library, pipeline, monkeypatch):
    async def nothing(question, k, drive_ids=None, **options):
        return RetrievalResult(chunks=[], plan=QueryPlan(standalone_question=question, language="en"))

    monkeypatch.setattr(llm_chain, "advanced_retrieve_async", nothing)
    resolved = scope.resolve(scope.validate([{"type": "file", "id": "bd1"}]))
    result = asyncio.run(llm_chain.ask_async("What is BFS?", "t1", scope=resolved))
    assert result["refused"] and result["answer"] == llm_chain.SCOPED_REFUSAL_MESSAGES["en"]
    assert len(result["message_ids"]) == 2                              # kept in the conversation


# ─── API ─────────────────────────────────────────────────

def test_scope_is_saved_per_conversation(api, library):
    assert api.get("/threads/t1/scope").json() == {"items": [], "file_count": 3, "searched_all": True, "notice": None}
    view = api.put("/threads/t1/scope", json={"items": [{"type": "folder", "id": "S1/IA"}]}).json()
    assert view["file_count"] == 2 and not view["searched_all"]
    assert view["items"] == [{"type": "folder", "id": "S1/IA", "name": "IA", "status": "ready", "file_count": 2}]
    assert api.get("/threads/t1/scope").json() == view
    assert api.get("/threads/t2/scope").json()["items"] == []           # each conversation has its own
    assert api.put("/threads/t1/scope", json={"items": []}).json()["searched_all"]
    assert store.get_scope("t1") == []


def test_invalid_scopes_are_rejected(api, library):
    assert api.put("/threads/t1/scope", json={"items": [{"type": "file", "id": "nope"}]}).status_code == 422
    assert api.put("/threads/t1/scope", json={"items": [{"type": "source", "id": "x"}]}).status_code == 422
    too_many = [{"type": "file", "id": str(i)} for i in range(201)]
    assert api.put("/threads/t1/scope", json={"items": too_many}).status_code == 422


def test_chat_uses_the_saved_scope_unless_asked_to_search_everything(api, library, monkeypatch):
    seen = []

    async def fake_ask(question, thread_id, scope=None, mode="rag"):
        seen.append(scope)
        return {"answer": "ok", "sources": [], "refused": False, "unsourced": False, "message_ids": [1, 2],
                "scope": scope.summary() if scope else None}

    monkeypatch.setattr(main, "ask_async", fake_ask)
    api.put("/threads/t1/scope", json={"items": [{"type": "file", "id": "bd1"}]})
    body = api.post("/chat", json={"message": "q", "thread_id": "t1"}).json()
    assert seen[-1].drive_ids == {"bd1"} and body["scope"]["items"][0]["name"] == "SQL.pdf"
    body = api.post("/chat", json={"message": "q", "thread_id": "t1", "search_all": True}).json()
    assert seen[-1] is None and body["scope"] is None
    assert store.get_scope("t1") != []                                  # the scope stays chosen


def test_clearing_a_conversation_forgets_its_scope(api, library):
    api.put("/threads/t1/scope", json={"items": [{"type": "file", "id": "bd1"}]})
    api.post("/clear", json={"thread_id": "t1"})
    assert store.get_scope("t1") == []
