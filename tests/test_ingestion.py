from src.ingestion import sync_manager


def test_ingest_drive_file_propagates_drive_metadata_to_chunks(monkeypatch):
    indexed = []
    monkeypatch.setattr(sync_manager, "get_current_bm25_stats", lambda: (None, {}, 0))
    monkeypatch.setattr(sync_manager, "index_chunks", lambda chunks, *args: indexed.extend(chunks))

    file_meta = {
        "id": "DRV42",
        "name": "notes.md",
        "path": "Cours/S5/notes.md",
        "format": "md",
        "modifiedTime": "2026-10-26T10:00:00Z",
    }
    n = sync_manager.ingest_drive_file(file_meta, b"# Filtres\n\nLe filtre median supprime le bruit.")

    assert n == len(indexed) == 1
    meta = indexed[0]["metadata"]
    assert meta["drive_id"] == "DRV42"
    assert meta["chunk_uid"] == "DRV42_p1_c0"
    assert meta["drive_path"] == "Cours/S5/notes.md"
    assert meta["drive_modified_time"] == "2026-10-26T10:00:00Z"
