from src.ingestion import file_registry as registry


def _meta(id_, modified="t1"):
    return {"id": id_, "name": f"{id_}.pdf", "path": f"S5/{id_}.pdf", "format": "pdf", "modifiedTime": modified}


def test_indexed_and_empty_files_are_up_to_date_errors_are_retried():
    registry.record(_meta("a"), n_chunks=12)
    registry.record(_meta("scanned"), n_chunks=0)
    registry.record_error(_meta("broken"), "download failed")

    assert registry.sync_state() == {"a": "t1", "scanned": "t1"}
    assert registry.known_ids() == {"a", "scanned", "broken"}
    statuses = {f["drive_id"]: f["status"] for f in registry.list_files()}
    assert statuses == {"a": "indexed", "scanned": "empty", "broken": "error"}


def test_failed_update_keeps_the_previous_chunk_count():
    registry.record(_meta("a"), n_chunks=12)
    registry.record_error(_meta("a", "t2"), "timeout")

    (entry,) = registry.list_files()
    assert (entry["status"], entry["n_chunks"], entry["last_error"]) == ("error", 12, "timeout")
    assert registry.count_indexed() == 1


def test_successful_retry_clears_the_error():
    registry.record_error(_meta("a"), "timeout")
    registry.record(_meta("a", "t2"), n_chunks=3)

    (entry,) = registry.list_files()
    assert (entry["status"], entry["last_error"]) == ("indexed", None)
    assert registry.sync_state() == {"a": "t2"}


def test_remove_clear_and_counts():
    registry.record(_meta("a"), n_chunks=1)
    registry.record(_meta("b"), n_chunks=0)
    assert registry.count_indexed() == 1 and not registry.is_empty()

    registry.remove("a")
    assert registry.known_ids() == {"b"}
    registry.clear()
    assert registry.is_empty()


def test_excluded_file_leaves_the_registry_until_restored():
    registry.record(_meta("a"), n_chunks=3)
    assert registry.exclude("a") is True
    assert registry.known_ids() == set() and registry.excluded_ids() == {"a"}
    assert [(f["drive_id"], f["status"]) for f in registry.list_files()] == [("a", "excluded")]

    assert registry.restore("a") is True
    assert registry.excluded_ids() == set() and registry.list_files() == []
    assert registry.exclude("unknown") is False and registry.restore("a") is False
