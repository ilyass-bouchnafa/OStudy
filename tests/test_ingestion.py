import io
import sys

from src.ingestion import sync_manager


def test_ingest_drive_file_propagates_drive_metadata_to_chunks(monkeypatch):
    indexed = []
    monkeypatch.setattr(sync_manager, "index_chunks", indexed.extend)

    file_meta = {
        "id": "DRV42",
        "name": "notes.md",
        "path": "Cours/S5/notes.md",
        "format": "md",
        "modifiedTime": "2026-10-26T10:00:00Z",
    }
    uids = sync_manager.ingest_drive_file(file_meta, b"# Filtres\n\nLe filtre median supprime le bruit.")

    assert uids == ["DRV42_p1_c0"]
    assert len(indexed) == 1
    meta = indexed[0]["metadata"]
    assert meta["drive_id"] == "DRV42"
    assert meta["chunk_uid"] == "DRV42_p1_c0"
    assert meta["drive_path"] == "Cours/S5/notes.md"
    assert meta["drive_modified_time"] == "2026-10-26T10:00:00Z"


def test_ingestion_does_not_depend_on_console_encoding(monkeypatch):
    # Sortie redirigee sous Windows = cp1252 : un print() d'emoji ou d'un nom
    # de fichier arabe levait UnicodeEncodeError et faisait echouer
    # l'ingestion de chaque fichier (reindexation du 26/10/2026).
    cp1252_stdout = io.TextIOWrapper(io.BytesIO(), encoding="cp1252", errors="strict")
    monkeypatch.setattr(sys, "stdout", cp1252_stdout)
    monkeypatch.setattr(sync_manager, "index_chunks", lambda chunks: None)

    file_meta = {"id": "DRV1", "name": "مرشح.md", "path": "مرشح.md", "format": "md", "modifiedTime": ""}
    assert len(sync_manager.ingest_drive_file(file_meta, b"# Titre\n\nContenu.")) == 1
