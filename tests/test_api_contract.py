"""Response models, input validation, error messages and startup of the API."""

import httpx
import pytest
from fastapi.testclient import TestClient

import backend.main as main
from src.config import MAX_MESSAGE_CHARS
from src.generation import llm_direct
from src.ingestion import drive_uploader
from src.ingestion.gdrive_loader import DriveAuthRequired


@pytest.fixture
def client():
    return TestClient(main.app)


def _chat_returning(monkeypatch, result=None, error=None):
    async def fake_ask(question, thread_id, scope=None, mode="rag"):
        if error:
            raise error
        return result

    monkeypatch.setattr(main, "ask_async", fake_ask)


def test_chat_response_keeps_only_declared_fields(client, monkeypatch):
    _chat_returning(monkeypatch, {
        "answer": "Le filtre median [TI.pdf, Page 12].",
        "answer_for_eval": "internal", "raw_contexts": ["chunk text"],
        "sources": [{"file": "TI.pdf", "drive_id": "d1", "path": "S1/TI.pdf", "page": 12, "section_title": None,
                     "total_pages": 40, "format": "pdf", "score": 3.2, "text": "not exposed"}],
        "refused": False, "unsourced": False, "message_ids": [7, 8],
    })
    body = client.post("/chat", json={"message": "filtre median ?", "thread_id": "t"}).json()
    assert set(body) == {"answer", "sources", "refused", "unsourced", "message_ids", "mode", "thread_id", "model",
                         "notice", "truncated", "scope", "suggestions", "verdict", "policy", "segments", "tutor_state", "study",
                         "learned", "suggest_test"}
    assert body["sources"][0]["page"] == 12 and "text" not in body["sources"][0]
    assert body["message_ids"] == [7, 8] and body["thread_id"] == "t"


@pytest.mark.parametrize("payload", [
    {"message": ""},
    {"message": "x" * (MAX_MESSAGE_CHARS + 1)},
    {"message": "bonjour", "mode": "agent"},
])
def test_invalid_chat_requests_are_rejected(client, payload):
    assert client.post("/chat", json=payload).status_code == 422


def test_unknown_error_is_logged_and_hidden_from_the_client(client, monkeypatch, caplog):
    _chat_returning(monkeypatch, error=RuntimeError("secret path C:/Users/x/credentials.json"))
    response = client.post("/chat", json={"message": "q"})
    assert response.status_code == 500
    detail = response.json()["detail"]
    assert "credentials" not in detail and detail.startswith("Answering failed. See the server log (error ")
    error_id = detail.split("error ")[1].rstrip(").")
    assert error_id in caplog.text and "credentials.json" in caplog.text


def _status_error(cls, status):
    request = httpx.Request("POST", "https://api.example/chat")
    return cls("provider message", response=httpx.Response(status, request=request), body=None)


def test_rate_limit_gives_429_with_a_plain_message(client, monkeypatch):
    import openai
    _chat_returning(monkeypatch, error=_status_error(openai.RateLimitError, 429))
    response = client.post("/chat", json={"message": "q"})
    assert response.status_code == 429 and "rate limit" in response.json()["detail"]


def test_direct_mode_error_is_an_http_error_not_an_answer(client, monkeypatch):
    async def failing_llm(messages, temperature=None, role="rag"):
        raise RuntimeError("boom")

    monkeypatch.setattr(llm_direct, "call_llm", failing_llm)
    monkeypatch.setattr(llm_direct, "get_history", lambda *args, **kwargs: [])
    response = client.post("/chat", json={"message": "Combien font deux et deux ?", "mode": "direct"})
    assert response.status_code == 500 and "boom" not in response.json()["detail"]


def test_upload_without_drive_token_explains_the_auth_command(client, monkeypatch):
    def no_token(file_bytes, file_name, file_extension):
        raise DriveAuthRequired("No Google Drive token. Authorize once with: python -m src.ingestion.auth")

    monkeypatch.setattr(drive_uploader, "upload_file_to_drive", no_token)
    response = client.post("/upload", files={"file": ("cours.pdf", b"%PDF")})
    assert response.status_code == 503 and "python -m src.ingestion.auth" in response.json()["detail"]
    assert client.get("/imports").json() == []                     # nothing was left pending


def test_upload_refused_by_drive_gives_403(client, monkeypatch):
    def refused(*args):
        raise PermissionError("Google Drive refused to add the file to the indexed folder (403)")

    monkeypatch.setattr(drive_uploader, "upload_file_to_drive", refused)
    response = client.post("/upload", files={"file": ("cours.pdf", b"%PDF")})
    assert response.status_code == 403 and "refused" in response.json()["detail"]


def test_indexing_failure_after_upload_is_a_generic_error(client, monkeypatch):
    from src.ingestion import import_queue, sync_manager

    monkeypatch.setattr(drive_uploader, "upload_file_to_drive",
                        lambda *args: {"id": "d1", "name": "cours.pdf", "modifiedTime": "2026-12-03T10:00:00Z"})

    def broken_ingest(meta, data):
        raise ValueError("pdf parser internals")

    monkeypatch.setattr(sync_manager, "ingest_drive_file", broken_ingest)
    body = client.post("/upload", files={"file": ("cours.pdf", b"%PDF")}).json()
    assert body["drive_id"] == "d1" and body["status"] == "queued"
    assert import_queue.wait_idle()
    job = client.get("/imports").json()[0]
    assert job["status"] == "error" and job["error"] == import_queue.INDEXING_FAILED
    assert "internals" not in str(client.get("/imports").json())
    assert next(f for f in client.get("/files").json() if f["drive_id"] == "d1")["status"] == "error"


def test_unsupported_upload_format_is_refused_before_reading(client, monkeypatch):
    from src.ingestion import import_queue

    monkeypatch.setattr(import_queue, "submit", lambda *args: pytest.fail("must not upload"))
    response = client.post("/upload", files={"file": ("../evil.exe", b"MZ")})
    assert response.status_code == 400 and ".exe" in response.json()["detail"]


def test_startup_preloads_models_and_stops_the_sync_thread_on_shutdown(monkeypatch):
    events = []
    monkeypatch.setattr(main, "start_auto_sync", lambda interval_seconds: events.append("sync started"))
    monkeypatch.setattr(main, "stop_auto_sync", lambda: events.append("sync stopped"))
    monkeypatch.setattr(main, "get_embedder", lambda: events.append("embedder"))
    monkeypatch.setattr(main, "get_reranker", lambda: events.append("reranker"))
    monkeypatch.setattr(main, "PRELOAD_MODELS", True)

    with TestClient(main.app) as client:
        assert client.get("/openapi.json").status_code == 200
        for thread in main.threading.enumerate():
            if thread.name == "preload-models":
                thread.join(5)
    assert events[0] == "sync started" and events[-1] == "sync stopped"
    assert {"embedder", "reranker"} <= set(events)


def test_every_route_declares_a_response_model():
    from fastapi.routing import APIRoute

    def declared(route):
        # a binary route (PDF of the viewer) declares its content type
        return route.response_model is not None or "content" in route.responses.get(200, {})

    # Hidden routes are the browser's redirects to and from Google's sign-in page, not JSON
    routes = [r for r in main.app.routes if isinstance(r, APIRoute) and r.include_in_schema]
    assert routes and all(declared(r) for r in routes), [r.path for r in routes if not declared(r)]


def test_reopened_conversation_has_both_modes_with_sources_and_flags(client, tmp_path, monkeypatch):
    from src.generation import conversation_store as store

    monkeypatch.setattr(store, "DB_PATH", tmp_path / "conversations.db")
    store.init_db()
    source = {"file": "TI.pdf", "drive_id": "d1", "path": "S1/TI.pdf", "page": 3, "score": 2.5}
    store.append_message("t1", "human", "filtre median ?")
    store.append_message("t1", "ai", "Un filtre [TI.pdf, Page 3].", sources=[source])
    store.append_message("t1", "human", "et le BGP ?")
    store.append_message("t1", "ai", "Je ne trouve pas.", refused=True)
    store.append_message("t1", "human", "explique le BGP", mode="direct")
    store.append_message("t1", "ai", "BGP est...", mode="direct")

    history = client.get("/history/t1").json()
    assert [(m["role"], m["mode"]) for m in history] == [
        ("user", "rag"), ("assistant", "rag"), ("user", "rag"), ("assistant", "rag"),
        ("user", "direct"), ("assistant", "direct")]
    assert history[1]["sources"][0]["page"] == 3 and history[3]["refused"] is True
    assert [t["thread_id"] for t in client.get("/threads").json()] == ["t1"]
