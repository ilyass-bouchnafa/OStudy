import threading

import pytest

from src.ingestion import sync_manager


def _drive_file(id_, modified="t1"):
    return {"id": id_, "name": f"{id_}.pdf", "mimeType": "application/pdf", "path": f"{id_}.pdf",
            "format": "pdf", "modifiedTime": modified}


@pytest.fixture
def fake(monkeypatch):
    """Remplace Drive et Qdrant ; enregistre les appels dans l'ordre."""
    calls = []
    state = {"indexed": {}, "drive": [], "fail_download": set()}

    def download(drive_id, name, mime):
        if drive_id in state["fail_download"]:
            raise OSError("download failed")
        return b"bytes"

    monkeypatch.setattr(sync_manager, "get_indexed_file_state", lambda: dict(state["indexed"]))
    monkeypatch.setattr(sync_manager, "list_files_recursive", lambda folder: list(state["drive"]))
    monkeypatch.setattr(sync_manager, "download_file", download)
    monkeypatch.setattr(sync_manager, "ingest_drive_file",
                        lambda f, b: calls.append(("index", f["id"])) or [f"{f['id']}_p1_c0"])
    monkeypatch.setattr(sync_manager, "delete_stale_chunks",
                        lambda drive_id, keep_uids: calls.append(("delete_stale", drive_id, tuple(keep_uids))))
    monkeypatch.setattr(sync_manager, "delete_chunks_by_drive_id", lambda drive_id: calls.append(("delete", drive_id)))
    state["calls"] = calls
    return state


def test_new_modified_and_unchanged_files(fake):
    fake["indexed"] = {"same": "t1", "changed": "t1"}
    fake["drive"] = [_drive_file("same"), _drive_file("changed", "t2"), _drive_file("new")]

    stats = sync_manager.smart_sync()

    assert (stats["new"], stats["updated"], stats["skipped"], stats["deleted"]) == (1, 1, 1, 0)


def test_modified_file_is_indexed_before_its_stale_chunks_are_deleted(fake):
    fake["indexed"] = {"changed": "t1"}
    fake["drive"] = [_drive_file("changed", "t2")]

    sync_manager.smart_sync()

    assert fake["calls"] == [("index", "changed"), ("delete_stale", "changed", ("changed_p1_c0",))]


def test_failed_download_keeps_the_old_version(fake):
    fake["indexed"] = {"changed": "t1"}
    fake["drive"] = [_drive_file("changed", "t2")]
    fake["fail_download"] = {"changed"}

    stats = sync_manager.smart_sync()

    assert fake["calls"] == []
    assert len(stats["errors"]) == 1


def test_files_removed_from_drive_are_removed_from_the_index(fake):
    fake["indexed"] = {"kept": "t1", "gone": "t1"}
    fake["drive"] = [_drive_file("kept")]

    stats = sync_manager.smart_sync()

    assert stats["deleted"] == 1
    assert ("delete", "gone") in fake["calls"]


def test_empty_listing_never_wipes_the_index(fake):
    fake["indexed"] = {"a": "t1", "b": "t1"}
    fake["drive"] = []

    stats = sync_manager.smart_sync()

    assert stats["deleted"] == 0
    assert not [c for c in fake["calls"] if c[0] == "delete"]
    assert stats["errors"]


def test_force_all_reindexes_but_still_removes_deleted_files(fake):
    fake["indexed"] = {"a": "t1", "gone": "t1"}
    fake["drive"] = [_drive_file("a")]

    stats = sync_manager.smart_sync(force_all=True)

    assert (stats["updated"], stats["deleted"]) == (1, 1)


def test_concurrent_sync_is_refused(fake, monkeypatch):
    started, release = threading.Event(), threading.Event()

    def slow_listing(folder):
        started.set()
        release.wait(5)
        return []

    monkeypatch.setattr(sync_manager, "list_files_recursive", slow_listing)
    first = threading.Thread(target=sync_manager.smart_sync)
    first.start()
    started.wait(5)

    assert sync_manager.smart_sync()["already_running"] is True
    assert sync_manager.get_auto_sync_status()["syncing"] is True

    release.set()
    first.join(5)
    assert sync_manager.smart_sync()["already_running"] is False


def test_last_result_is_recorded_for_manual_syncs_too(fake):
    fake["drive"] = [_drive_file("new")]
    sync_manager.smart_sync()
    status = sync_manager.get_auto_sync_status()
    assert status["last_result"]["new"] == 1
    assert status["last_time"]
