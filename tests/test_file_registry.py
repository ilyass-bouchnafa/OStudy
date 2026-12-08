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


def test_a_registry_from_before_the_reading_rules_is_migrated(tmp_path, monkeypatch):
    import sqlite3
    db = tmp_path / "old.db"
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE files (drive_id TEXT PRIMARY KEY, name TEXT NOT NULL, path TEXT NOT NULL, "
                     "format TEXT NOT NULL, modified_time TEXT NOT NULL, status TEXT NOT NULL, "
                     "n_chunks INTEGER NOT NULL DEFAULT 0, last_error TEXT, updated_at REAL NOT NULL)")
        conn.execute("INSERT INTO files VALUES ('scan', 'Cours.pdf', 'Cours.pdf', 'pdf', 't1', 'empty', 0, NULL, 0)")
        conn.execute("INSERT INTO files VALUES ('notes', 'n.md', 'n.md', 'md', 't1', 'indexed', 3, NULL, 0)")
    monkeypatch.setattr(registry, "DB_PATH", db)
    assert registry.read_with_older_rules(2, ("pdf", "gdoc")) == {"scan"}     # only PDFs are read again
    registry.set_extraction_version("scan", 2)
    assert registry.read_with_older_rules(2, ("pdf",)) == set()


def _record(id_, path):
    registry.record({"id": id_, "name": path.rsplit("/", 1)[-1], "path": path, "format": "pdf", "modifiedTime": "t"},
                    n_chunks=1)


def test_an_exam_belongs_to_the_folder_it_is_filed_in():
    assert registry.default_course("SE/QCM.pdf") == "SE"
    assert registry.default_course("SE/Annales/DS1 2024.pdf") == "SE"      # a folder of exams: the course is above
    assert registry.default_course("Annales/DS1.pdf") is None and registry.default_course("QCM.pdf") is None


def test_an_exam_course_is_its_folder_unless_the_user_chooses_another():
    _record("qcm", "SE/QCM_VF.pdf")
    _record("chap4", "SE/Chap4.pdf")
    _record("root", "QCM_root.pdf")
    _record("crypto", "CYBER/Crypto.pdf")
    files = {f["drive_id"]: f for f in registry.list_files()}
    assert files["qcm"]["exam_for"] == {"type": "folder", "id": "SE", "name": "SE"} and files["qcm"]["exam_for_auto"]
    assert files["root"]["exam_for"] is None and files["chap4"]["exam_for"] is None   # not an exam
    assert registry.exams_for({"chap4"}) == {"qcm"} and registry.exams_for({"crypto"}) == set()

    registry.set_exam_course("root", "folder", "CYBER")
    registry.set_exam_course("qcm", "none")
    assert registry.exams_for({"crypto"}) == {"root"} and registry.exams_for({"chap4"}) == set()
    registry.set_exam_course("qcm", "file", "chap4")
    assert registry.exams_for({"chap4"}) == {"qcm"}
    registry.set_exam_course("qcm", None)                    # back to its folder
    assert {f["drive_id"]: f for f in registry.list_files()}["qcm"]["exam_for_auto"] is True
