"""
Tests du sync : vrai ingest_drive_file (extraction factice -> vrai chunker)
et vrai registre de fichiers (isole par conftest) ; Drive et Qdrant sont
remplaces par des faux qui enregistrent les appels dans l'ordre.
"""

import threading

import pytest

from src import config
from src.ingestion import file_registry, gdrive_loader, sync_manager


def _drive_file(id_, modified="t1"):
    return {"id": id_, "name": f"{id_}.pdf", "mimeType": "application/pdf", "path": f"{id_}.pdf",
            "format": "pdf", "modifiedTime": modified}


@pytest.fixture
def fake(monkeypatch):
    calls = []
    state = {"drive": [], "fail_download": set(), "empty": set(), "ocr": set(), "extracted": [], "points": 1000,
             "qdrant_files": {}}

    def download(drive_id, name, mime):
        if drive_id in state["fail_download"]:
            raise OSError("download failed")
        return drive_id.encode()

    def extract(file_bytes, name, fmt):
        drive_id = file_bytes.decode()
        state["extracted"].append(drive_id)
        if drive_id in state["ocr"]:   # page sans texte, lue par OCR
            return [{"text": f"Cours scanne {drive_id}.", "page": 1, "source": name, "total_pages": 1, "ocr": True}]
        if drive_id in state["empty"]:
            return []  # PDF scanne : aucun texte
        return [{"text": f"Contenu du cours {drive_id}.", "page": 1, "source": name, "total_pages": 1}]

    monkeypatch.setattr(gdrive_loader, "list_files_recursive", lambda folder: [dict(f) for f in state["drive"]])
    monkeypatch.setattr(config, "GOOGLE_DRIVE_FOLDER_ID", "main-folder")
    monkeypatch.setattr(sync_manager, "download_file", download)
    monkeypatch.setattr(sync_manager, "DRIVE_CACHE_DIR", "")  # pas de cache disque dans ces tests
    monkeypatch.setattr(sync_manager, "extract_text_from_bytes", extract)
    monkeypatch.setattr(sync_manager, "index_chunks",
                        lambda chunks: chunks and calls.append(("index", chunks[0]["metadata"]["drive_id"])))
    monkeypatch.setattr(sync_manager, "delete_stale_chunks",
                        lambda drive_id, keep_uids: calls.append(("delete_stale", drive_id, tuple(keep_uids))))
    monkeypatch.setattr(sync_manager, "delete_chunks_by_drive_id", lambda drive_id: calls.append(("delete", drive_id)))
    monkeypatch.setattr(sync_manager, "count_points", lambda: state["points"])
    monkeypatch.setattr(sync_manager, "scan_file_states", lambda: state["qdrant_files"])
    state["calls"] = calls
    return state


def _already_indexed(*ids, modified="t1"):
    for id_ in ids:
        file_registry.record(_drive_file(id_, modified), n_chunks=1)


def test_new_modified_and_unchanged_files(fake):
    _already_indexed("same", "changed")
    fake["drive"] = [_drive_file("same"), _drive_file("changed", "t2"), _drive_file("new")]

    stats = sync_manager.smart_sync()

    assert (stats["new"], stats["updated"], stats["skipped"], stats["deleted"]) == (1, 1, 1, 0)
    assert file_registry.sync_state() == {"same": "t1", "changed": "t2", "new": "t1"}


def test_modified_file_is_indexed_before_its_stale_chunks_are_deleted(fake):
    _already_indexed("changed")
    fake["drive"] = [_drive_file("changed", "t2")]

    sync_manager.smart_sync()

    assert fake["calls"] == [("index", "changed"), ("delete_stale", "changed", ("changed_p1_c0",))]


def test_failed_download_keeps_the_old_version_and_is_retried(fake):
    _already_indexed("changed")
    fake["drive"] = [_drive_file("changed", "t2")]
    fake["fail_download"] = {"changed"}

    stats = sync_manager.smart_sync()
    assert fake["calls"] == [] and len(stats["errors"]) == 1
    assert file_registry.list_files()[0]["status"] == "error"

    fake["fail_download"] = set()
    assert sync_manager.smart_sync()["updated"] == 1  # retente, puis reussi


def test_file_without_text_is_not_downloaded_again(fake):
    fake["drive"] = [_drive_file("scanned")]
    fake["empty"] = {"scanned"}

    assert sync_manager.smart_sync()["new"] == 1
    assert file_registry.list_files()[0]["status"] == "empty"
    assert sync_manager.smart_sync()["skipped"] == 1  # avant : retelecharge a chaque sync


def test_files_removed_from_drive_are_removed_from_index_and_registry(fake):
    _already_indexed("kept", "gone")
    fake["drive"] = [_drive_file("kept")]

    stats = sync_manager.smart_sync()

    assert stats["deleted"] == 1
    assert ("delete", "gone") in fake["calls"]
    assert file_registry.known_ids() == {"kept"}


def test_empty_listing_never_wipes_the_index(fake):
    _already_indexed("a", "b")
    fake["drive"] = []

    stats = sync_manager.smart_sync()

    assert stats["deleted"] == 0 and stats["errors"]
    assert not [c for c in fake["calls"] if c[0] == "delete"]


def test_force_all_reindexes_but_still_removes_deleted_files(fake):
    _already_indexed("a", "gone")
    fake["drive"] = [_drive_file("a")]

    stats = sync_manager.smart_sync(force_all=True)

    assert (stats["updated"], stats["deleted"]) == (1, 1)


def test_registry_is_rebuilt_from_qdrant_when_empty(fake):
    fake["qdrant_files"] = {"a": {"id": "a", "name": "a.pdf", "path": "a.pdf", "format": "pdf",
                                  "modifiedTime": "t1", "n_chunks": 7}}
    fake["drive"] = [_drive_file("a")]

    stats = sync_manager.smart_sync()

    assert stats["skipped"] == 1  # pas de retelechargement de tout le Drive
    assert file_registry.list_files()[0]["n_chunks"] == 7


def test_registry_is_reset_when_qdrant_is_empty(fake):
    _already_indexed("a")
    fake["points"] = 0
    fake["drive"] = [_drive_file("a")]

    assert sync_manager.smart_sync()["new"] == 1  # reindexe au lieu d'etre saute


def test_concurrent_sync_is_refused(fake, monkeypatch):
    started, release = threading.Event(), threading.Event()

    def slow_listing(folder):
        started.set()
        release.wait(5)
        return []

    monkeypatch.setattr(gdrive_loader, "list_files_recursive", slow_listing)
    first = threading.Thread(target=sync_manager.smart_sync)
    first.start()
    started.wait(5)

    assert sync_manager.smart_sync()["already_running"] is True
    assert sync_manager.get_auto_sync_status()["syncing"] is True

    release.set()
    first.join(5)
    assert sync_manager.smart_sync()["already_running"] is False


def test_a_source_added_during_a_sync_is_read_right_after_it(fake, monkeypatch):
    """Adding a folder while another source syncs: it shows as queued, and a second pass
    reads it as soon as the first ends (not at the next automatic sync, 30 min later)."""
    started, release, listings = threading.Event(), threading.Event(), []

    def slow_then_quick(folder):
        listings.append(folder)
        if len(listings) == 1:
            started.set()
            release.wait(5)
        return []

    monkeypatch.setattr(gdrive_loader, "list_files_recursive", slow_then_quick)
    first = threading.Thread(target=sync_manager.smart_sync)
    first.start()
    started.wait(5)

    assert sync_manager.start_background_sync(source_id="new-folder") is False
    assert sync_manager.progress()["new-folder"]["state"] == "queued"

    release.set()
    first.join(5)
    assert len(listings) == 2                          # the second pass ran in the same thread
    assert sync_manager.lock().acquire(blocking=False)  # and the lock was given back
    sync_manager.lock().release()


def test_last_result_is_recorded_for_manual_syncs_too(fake):
    fake["drive"] = [_drive_file("new")]
    sync_manager.smart_sync()
    status = sync_manager.get_auto_sync_status()
    assert status["last_result"]["new"] == 1
    assert status["last_time"]


def test_download_cache_hits_until_the_file_changes(tmp_path, monkeypatch):
    downloads = []
    monkeypatch.setattr(sync_manager, "DRIVE_CACHE_DIR", str(tmp_path))
    monkeypatch.setattr(sync_manager, "download_file", lambda i, n, m: downloads.append(i) or f"v{len(downloads)}".encode())

    v1 = _drive_file("a", "2026-10-30T10:00:00.000Z")
    assert sync_manager.download_cached(v1) == b"v1"
    assert sync_manager.download_cached(v1) == b"v1"          # cache : pas de 2e telechargement
    assert downloads == ["a"]

    v2 = _drive_file("a", "2026-10-31T09:00:00.000Z")         # fichier modifie
    assert sync_manager.download_cached(v2) == b"v2"
    assert len(list(tmp_path.glob("a_*.bin"))) == 1           # l'ancienne version est purgee


def test_excluded_file_is_removed_from_the_index_and_not_synced_again(fake):
    _already_indexed("keep", "drop")
    fake["drive"] = [_drive_file("keep"), _drive_file("drop", "t2")]   # modifie sur Drive

    assert sync_manager.exclude_file("drop") is True
    stats = sync_manager.smart_sync()

    assert ("delete", "drop") in fake["calls"]
    assert ("index", "drop") not in fake["calls"]
    assert stats["deleted"] == 0 and "drop" not in file_registry.sync_state()


def test_excluding_a_file_is_refused_while_a_sync_runs(fake):
    _already_indexed("a")
    with sync_manager._sync_lock:
        with pytest.raises(sync_manager.SyncInProgress):
            sync_manager.exclude_file("a")
    assert file_registry.known_ids() == {"a"}


def test_restored_file_is_synced_again(fake, monkeypatch):
    _already_indexed("a")
    started = []
    monkeypatch.setattr(sync_manager, "start_background_sync", lambda **_: started.append(True))
    sync_manager.exclude_file("a")
    assert sync_manager.restore_file("a") is True and started == [True]
    fake["drive"] = [_drive_file("a")]
    assert sync_manager.smart_sync()["new"] == 1


# ─── Files read before OCR existed ─────────────────────────

def test_an_unchanged_scan_read_before_ocr_is_indexed_at_the_next_sync(fake):
    file_registry.record(_drive_file("scan"), n_chunks=0)            # "empty", read without OCR
    fake["drive"] = [_drive_file("scan")]
    fake["ocr"] = {"scan"}

    stats = sync_manager.smart_sync()

    assert stats["updated"] == 1
    assert fake["calls"] == [("index", "scan"), ("delete_stale", "scan", ("scan_p1_c0",))]
    assert {f["drive_id"]: f["status"] for f in file_registry.list_files()} == {"scan": "indexed"}
    fake["calls"].clear()
    fake["extracted"].clear()
    assert sync_manager.smart_sync()["skipped"] == 1 and fake["extracted"] == []   # not read a third time


def test_an_unchanged_pdf_with_nothing_for_ocr_is_read_once_and_not_reindexed(fake):
    _already_indexed("cours")                                         # extraction version 1
    fake["drive"] = [_drive_file("cours")]

    assert sync_manager.smart_sync()["skipped"] == 1
    assert fake["calls"] == [] and fake["extracted"] == ["cours"]     # read, nothing to re-embed
    fake["extracted"].clear()
    sync_manager.smart_sync()
    assert fake["extracted"] == []                                    # the new version is remembered


def test_files_indexed_with_the_current_rules_are_not_read_again(fake):
    file_registry.record(_drive_file("recent"), n_chunks=1, extraction_version=sync_manager.EXTRACTION_VERSION)
    fake["drive"] = [_drive_file("recent")]
    sync_manager.smart_sync()
    assert fake["extracted"] == []
