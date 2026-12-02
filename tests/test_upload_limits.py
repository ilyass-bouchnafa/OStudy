"""Limites de taille de /upload et /transcribe (413), sans Drive ni Whisper."""

import pytest
from fastapi.testclient import TestClient

import backend.main as main
from src.ingestion import drive_uploader


@pytest.fixture
def calls(monkeypatch):
    seen = {"upload": 0, "transcribe": 0}

    def fake_upload(file_bytes, file_name, file_extension):
        seen["upload"] += 1
        return {"upload": {"id": "x", "webViewLink": "l"}, "chunks": 1, "error": None}

    def fake_transcribe(data):
        seen["transcribe"] += 1
        return {"text": "ok", "language": "fr", "language_probability": 1.0}

    monkeypatch.setattr(drive_uploader, "upload_and_ingest", fake_upload)
    monkeypatch.setattr(main, "transcribe_audio", fake_transcribe)
    monkeypatch.setattr(main, "MAX_UPLOAD_BYTES", 1000)
    monkeypatch.setattr(main, "MAX_AUDIO_BYTES", 1000)
    return seen


def _post(path, field, size, filename="cours.pdf", headers=None):
    return TestClient(main.app).post(path, files={field: (filename, b"x" * size)}, headers=headers or {})


def test_file_under_the_limit_is_accepted(calls):
    assert _post("/upload", "file", 900).status_code == 200
    assert calls["upload"] == 1


def test_file_over_the_limit_is_refused_by_the_handler(calls):
    response = _post("/upload", "file", 5000)   # sous la marge multipart : verifie par la lecture bornee
    assert response.status_code == 413 and "File too large" in response.json()["detail"]
    assert calls["upload"] == 0


def test_huge_body_is_refused_before_being_read(calls):
    response = _post("/upload", "file", 200_000)   # Content-Length au-dela de limite + marge
    assert response.status_code == 413
    assert calls["upload"] == 0


def test_audio_over_the_limit_is_refused(calls):
    response = _post("/transcribe", "audio", 5000, filename="note.webm")
    assert response.status_code == 413
    assert calls["transcribe"] == 0


def test_refusal_carries_cors_headers_so_the_browser_can_show_it(calls):
    response = _post("/upload", "file", 200_000, headers={"Origin": "http://localhost:3000"})
    assert response.status_code == 413
    assert response.headers.get("access-control-allow-origin") == "http://localhost:3000"
