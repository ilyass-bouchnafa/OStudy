"""PDF viewer: the cited file is served from the local Drive cache, with the passage to highlight."""

import pytest
from fastapi.testclient import TestClient

import backend.main as main
from src.ingestion import sync_manager
from src.generation.citation_guard import EXCERPT_CHARS, resolve_citations
from src.ingestion import file_registry
from tests.conftest import make_chunk

PDF = b"%PDF-1.4 fake"


@pytest.fixture
def api():
    return TestClient(main.app)


def _register(drive_id, name, fmt):
    file_registry.record({"id": drive_id, "name": name, "path": f"S1/{name}", "format": fmt,
                          "modifiedTime": "2026-11-30T20:51:57.000Z"}, n_chunks=3)


def test_a_known_pdf_is_served_inline_from_the_cache(api, monkeypatch):
    _register("d1", "Cours réseaux.pdf", "pdf")
    asked = []
    monkeypatch.setattr(sync_manager, "download_cached", lambda meta: asked.append(meta) or PDF)
    response = api.get("/files/d1/content")
    assert response.status_code == 200 and response.content == PDF
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["content-disposition"] == "inline; filename*=UTF-8''Cours%20r%C3%A9seaux.pdf"
    assert asked == [{"id": "d1", "name": "Cours réseaux.pdf", "path": "S1/Cours réseaux.pdf",
                      "mimeType": "application/pdf", "modifiedTime": "2026-11-30T20:51:57.000Z", "source_id": "drive"}]


def test_a_google_document_is_served_as_its_pdf_export(api, monkeypatch):
    _register("g1", "Notes", "gdoc")
    asked = []
    monkeypatch.setattr(sync_manager, "download_cached", lambda meta: asked.append(meta) or PDF)
    response = api.get("/files/g1/content")
    assert response.status_code == 200 and asked[0]["mimeType"] == "application/vnd.google-apps.document"
    assert "Notes.pdf" in response.headers["content-disposition"]


@pytest.mark.parametrize("drive_id, status", [
    ("unknown", 404),                 # jamais un fichier hors du registre
    ("..%2F..%2F.env", 404),
    ("w1", 415),                      # Word : pas de visionneuse, le lien Drive reste
])
def test_only_registered_pdfs_are_served(api, monkeypatch, drive_id, status):
    _register("w1", "TD.docx", "docx")
    monkeypatch.setattr(sync_manager, "download_cached", lambda meta: pytest.fail("must not download"))
    assert api.get(f"/files/{drive_id}/content").status_code == status


def test_drive_errors_are_reported_without_details(api, monkeypatch):
    from src.ingestion.gdrive_loader import DriveAuthRequired

    _register("d1", "Cours.pdf", "pdf")

    def unauthorized(meta):
        raise DriveAuthRequired("Google Drive is not authorized. Run: python -m src.ingestion.auth")

    monkeypatch.setattr(sync_manager, "download_cached", unauthorized)
    response = api.get("/files/d1/content")
    assert response.status_code == 503 and "python -m src.ingestion.auth" in response.json()["detail"]


def test_each_cited_source_carries_its_passage():
    long_text = "Le filtre median remplace chaque pixel par la mediane. " * 60
    chunks = {"C1": make_chunk("u1", long_text, drive_id="d1", page=12)}
    _, sources = resolve_citations("Le filtre median [C1].", chunks)
    assert sources[0]["excerpt"] == long_text[:EXCERPT_CHARS] and sources[0]["page"] == 12
