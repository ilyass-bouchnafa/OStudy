"""
Sources: the main Drive folder, added Drive folders and folders of this PC,
synced together; the files of a PC folder are read where they are.
"""

import threading

import pytest
from fastapi.testclient import TestClient

import backend.main as main
from src import config
from src.ingestion import file_registry, gdrive_loader, sources, sync_manager
from src.retrieval import qdrant_store


@pytest.fixture
def index(monkeypatch):
    """Qdrant and the reading of files replaced: what is indexed, what is deleted."""
    state = {"drive": [], "indexed": [], "deleted": [], "texts": {}}

    def extract(file_bytes, name, fmt):
        state["texts"][name] = file_bytes
        return [{"text": file_bytes.decode("utf-8", "replace") or "vide", "page": 1, "source": name, "total_pages": 1}]

    monkeypatch.setattr(config, "GOOGLE_DRIVE_FOLDER_ID", "main-folder")
    monkeypatch.setattr(gdrive_loader, "list_files_recursive", lambda folder: [dict(f) for f in state["drive"]])
    monkeypatch.setattr(sync_manager, "download_file",
                        lambda drive_id, name, mime: f"Contenu du cours {drive_id} sur Drive.".encode())
    monkeypatch.setattr(sync_manager, "DRIVE_CACHE_DIR", "")
    monkeypatch.setattr(sync_manager, "extract_text_from_bytes", extract)
    monkeypatch.setattr(sync_manager, "index_chunks",
                        lambda chunks: chunks and state["indexed"].append(chunks[0]["metadata"]["drive_id"]))
    monkeypatch.setattr(sync_manager, "delete_stale_chunks", lambda drive_id, keep_uids: None)
    monkeypatch.setattr(sync_manager, "delete_chunks_by_drive_id", lambda drive_id: state["deleted"].append(drive_id))
    monkeypatch.setattr(qdrant_store, "delete_chunks_by_drive_id", lambda drive_id: state["deleted"].append(drive_id))
    monkeypatch.setattr(sync_manager, "count_points", lambda: 1000)
    monkeypatch.setattr(sync_manager, "scan_file_states", lambda: {})
    return state


@pytest.fixture
def courses(tmp_path):
    folder = tmp_path / "Cours S2"
    (folder / "Reseaux").mkdir(parents=True)
    (folder / "Reseaux" / "tcp.txt").write_text("Le protocole TCP garantit la livraison.", encoding="utf-8")
    (folder / "notes.md").write_text("# Notes\nLes threads partagent la memoire.", encoding="utf-8")
    (folder / "photo.jpg").write_bytes(b"jpg")                 # not a document
    (folder / "~$brouillon.docx").write_bytes(b"lock")        # Office's lock file
    (folder / ".cache").mkdir()
    (folder / ".cache" / "hidden.txt").write_text("cache", encoding="utf-8")
    return folder


def _drive_file(id_, modified="t1", path=None):
    return {"id": id_, "name": f"{id_}.pdf", "path": path or f"{id_}.pdf", "format": "pdf",
            "modifiedTime": modified, "mimeType": "application/pdf"}


# ─── Adding ──────────────────────────────────────────────

@pytest.mark.parametrize("text, expected", [
    ("https://drive.google.com/drive/folders/1AbCdEfGhIjKlMnOp?usp=sharing", "1AbCdEfGhIjKlMnOp"),
    ("https://drive.google.com/drive/u/0/folders/1AbCdEfGhIjKlMnOp", "1AbCdEfGhIjKlMnOp"),
    ("https://drive.google.com/open?id=1AbCdEfGhIjKlMnOp", "1AbCdEfGhIjKlMnOp"),
    ("  1AbCdEfGhIjKlMnOp ", "1AbCdEfGhIjKlMnOp"),
])
def test_a_drive_folder_is_given_by_its_link_or_its_id(text, expected):
    assert sources.drive_folder_id(text) == expected


def test_something_else_than_a_drive_folder_is_refused():
    with pytest.raises(sources.SourceError):
        sources.drive_folder_id("mes cours")


def test_the_main_drive_folder_is_listed_first(monkeypatch, courses):
    monkeypatch.setattr(config, "GOOGLE_DRIVE_FOLDER_ID", "main-folder")
    sources.add_local_folder(str(courses))
    listed = sources.all_sources()
    assert [(s.id, s.main) for s in listed][0] == ("drive", True)
    assert listed[1].kind == "local" and listed[1].name == "Cours S2"


def test_a_folder_inside_or_around_a_source_is_refused(courses):
    sources.add_local_folder(str(courses))
    for path in (courses, courses / "Reseaux", courses.parent):
        with pytest.raises(sources.SourceError, match="already read"):
            sources.add_local_folder(str(path))


def test_a_missing_folder_or_a_whole_disk_is_refused(tmp_path):
    with pytest.raises(sources.SourceError, match="does not exist"):
        sources.add_local_folder(str(tmp_path / "nope"))
    with pytest.raises(sources.SourceError, match="whole disk"):
        sources.add_local_folder(tmp_path.anchor)


def test_two_sources_never_share_a_name(tmp_path):
    for parent in ("a", "b"):
        (tmp_path / parent / "Cours").mkdir(parents=True)
    first = sources.add_local_folder(str(tmp_path / "a" / "Cours"))
    second = sources.add_local_folder(str(tmp_path / "b" / "Cours"))
    assert (first.name, second.name) == ("Cours", "Cours (2)")


# ─── Syncing ─────────────────────────────────────────────

def test_a_pc_folder_is_indexed_with_its_documents_only(index, courses):
    source = sources.add_local_folder(str(courses))
    stats = sync_manager.smart_sync()
    assert stats["new"] == 2 and not stats["errors"]
    files = {f["path"]: f for f in file_registry.list_files()}
    assert set(files) == {"Cours S2/Reseaux/tcp.txt", "Cours S2/notes.md"}
    tcp = files["Cours S2/Reseaux/tcp.txt"]
    assert tcp["drive_id"].startswith("local-") and tcp["source_id"] == source.id and tcp["format"] == "txt"
    assert index["texts"]["tcp.txt"] == "Le protocole TCP garantit la livraison.".encode()


def test_a_pc_file_changed_or_deleted_is_seen_at_the_next_sync(index, courses):
    sources.add_local_folder(str(courses))
    sync_manager.smart_sync()
    tcp_id = next(f["drive_id"] for f in file_registry.list_files() if f["name"] == "tcp.txt")

    assert sync_manager.smart_sync()["skipped"] == 2              # nothing changed: nothing read again
    (courses / "notes.md").write_text("# Notes\nUn texte plus long qu'avant.", encoding="utf-8")
    (courses / "Reseaux" / "tcp.txt").unlink()
    stats = sync_manager.smart_sync()
    assert (stats["updated"], stats["deleted"]) == (1, 1)
    assert tcp_id in index["deleted"] and file_registry.get_file(tcp_id) is None


def test_drive_and_pc_folders_are_synced_together(index, courses):
    index["drive"] = [_drive_file("d1", path="S1/d1.pdf")]
    sources.add_local_folder(str(courses))
    stats = sync_manager.smart_sync()
    assert stats["new"] == 3
    by_source = file_registry.source_counts()
    assert by_source["drive"] == 1 and sum(by_source.values()) == 3
    assert file_registry.get_file("d1")["path"] == "S1/d1.pdf"          # the main folder keeps its Drive paths


def test_an_added_drive_folder_has_its_paths_under_its_name(index, monkeypatch):
    with file_registry._connect() as conn:
        conn.execute("INSERT INTO sources (id, kind, name, location, created_at) VALUES ('drive-x', 'drive', 'Big Data', 'folder-x', 1)")
    listings = {"main-folder": [], "folder-x": [_drive_file("x1", path="TP/x1.pdf")]}
    monkeypatch.setattr(gdrive_loader, "list_files_recursive", lambda folder: [dict(f) for f in listings[folder]])
    sync_manager.smart_sync()
    assert file_registry.get_file("x1")["path"] == "Big Data/TP/x1.pdf"
    assert file_registry.get_file("x1")["source_id"] == "drive-x"


def test_a_source_that_cannot_be_read_keeps_its_files_and_does_not_stop_the_others(index, courses, tmp_path):
    other = tmp_path / "Autre"
    other.mkdir()
    (other / "a.txt").write_text("Texte A.", encoding="utf-8")
    sources.add_local_folder(str(courses))
    sources.add_local_folder(str(other))
    sync_manager.smart_sync()

    (courses / "Reseaux" / "tcp.txt").unlink()
    (courses / "notes.md").unlink()                                      # emptied (a sync tool gone wrong?)
    (other / "b.txt").write_text("Texte B.", encoding="utf-8")
    stats = sync_manager.smart_sync()

    assert stats["new"] == 1                                             # the other source goes on
    assert any(e.startswith("Cours S2:") and "vide" in e for e in stats["errors"])
    assert file_registry.source_counts().get(sources.all_sources()[1].id) == 2   # nothing deleted by safety


def test_a_disconnected_folder_is_an_error_of_its_source_only(index, courses):
    source = sources.add_local_folder(str(courses))
    sync_manager.smart_sync()
    with file_registry._connect() as conn:
        conn.execute("UPDATE sources SET location = ? WHERE id = ?", (str(courses) + "-gone", source.id))
    stats = sync_manager.smart_sync()
    assert any(e.startswith("Cours S2:") for e in stats["errors"])
    assert file_registry.source_counts()[source.id] == 2


def test_removing_a_source_removes_its_passages_not_its_folder(index, courses):
    index["drive"] = [_drive_file("d1")]
    source = sources.add_local_folder(str(courses))
    sync_manager.smart_sync()
    local_ids = {f["drive_id"] for f in file_registry.list_files() if f["source_id"] == source.id}

    assert sync_manager.remove_source(source.id) == {"files": 2, "later": False}
    assert set(index["deleted"]) == local_ids
    assert [f["drive_id"] for f in file_registry.list_files()] == ["d1"]
    assert (courses / "notes.md").exists() and sources.get_source(source.id) is None


def test_a_source_removed_during_its_indexing_stops_and_leaves_the_index_after_the_sync(index, courses, monkeypatch):
    source = sources.add_local_folder(str(courses))
    reading, go_on = threading.Event(), threading.Event()
    extract = sync_manager.extract_text_from_bytes

    def slow(file_bytes, name, fmt):
        reading.set()
        go_on.wait(5)
        return extract(file_bytes, name, fmt)

    monkeypatch.setattr(sync_manager, "extract_text_from_bytes", slow)
    running = threading.Thread(target=sync_manager.smart_sync)
    running.start()
    assert reading.wait(5)                                   # the first file of the folder is being read

    assert sync_manager.remove_source(source.id) == {"files": 0, "later": True}
    assert sources.get_source(source.id) is None             # gone from the list at once
    assert source.id in sync_manager.removing_sources()
    go_on.set()
    running.join(5)

    assert len(index["texts"]) == 1                          # the second file was never read
    assert file_registry.list_files() == [] and len(index["deleted"]) == 1
    assert sync_manager.removing_sources() == set()


def test_the_main_drive_folder_cannot_be_removed(monkeypatch):
    monkeypatch.setattr(config, "GOOGLE_DRIVE_FOLDER_ID", "main-folder")
    with pytest.raises(sources.SourceError, match=".env"):
        sync_manager.remove_source("drive")


def test_a_file_path_cannot_leave_its_folder(courses):
    source = sources.add_local_folder(str(courses))
    assert sources.local_file(source, "Cours S2/notes.md") == (courses / "notes.md").resolve()
    with pytest.raises(sources.SourceError):
        sources.local_file(source, "Cours S2/../../secret.txt")


def test_a_source_is_not_named_like_a_folder_of_the_main_drive_folder(tmp_path):
    file_registry.record(_drive_file("d1", path="Cours/d1.pdf"), n_chunks=2)
    (tmp_path / "Cours").mkdir()
    assert sources.add_local_folder(str(tmp_path / "Cours")).name == "Cours (2)"


def test_the_source_of_an_added_file_is_kept_in_its_passages(index, courses, monkeypatch):
    chunks = []
    monkeypatch.setattr(sync_manager, "index_chunks", chunks.extend)
    index["drive"] = [_drive_file("d1")]
    source = sources.add_local_folder(str(courses))
    sync_manager.smart_sync()
    by_file = {c["metadata"]["source"]: c["metadata"].get("source_id") for c in chunks}
    assert by_file == {"d1.pdf": None, "tcp.txt": source.id, "notes.md": source.id}


def test_the_files_of_the_registry_before_sources_come_from_the_main_drive_folder():
    file_registry.record(_drive_file("old"), n_chunks=2)
    assert file_registry.get_file("old")["source_id"] == "drive"


# ─── API ─────────────────────────────────────────────────

@pytest.fixture
def api(index, monkeypatch):
    monkeypatch.setattr(main, "_VIEW_CACHE", {})
    monkeypatch.setattr(main, "start_background_sync", lambda **_: sync_manager.smart_sync() and True)
    return TestClient(main.app)


def test_api_adds_lists_and_removes_a_pc_folder(api, courses):
    added = api.post("/sources/local", json={"path": str(courses)})
    assert added.status_code == 201 and added.json()["kind"] == "local"
    listed = api.get("/sources").json()
    assert [(s["id"], s["files"]) for s in listed] == [("drive", 0), (added.json()["id"], 2)]
    files = api.get("/files").json()
    assert {f["source_id"] for f in files} == {added.json()["id"]}

    removed = api.delete(f"/sources/{added.json()['id']}")
    assert removed.json() == {"id": added.json()["id"], "files": 2, "later": False}
    assert api.get("/files").json() == []


def test_api_refuses_a_bad_folder_and_the_main_source(api, tmp_path):
    assert api.post("/sources/local", json={"path": str(tmp_path / "nope")}).status_code == 400
    assert api.post("/sources/drive", json={"link": "mes cours"}).status_code == 400
    assert api.delete("/sources/drive").status_code == 400
    assert api.delete("/sources/unknown").status_code == 404


def test_api_reads_a_pc_file_from_the_disk(api, courses):
    api.post("/sources/local", json={"path": str(courses)})
    tcp = next(f for f in api.get("/files").json() if f["name"] == "tcp.txt")
    view = api.get(f"/files/{tcp['drive_id']}/view")
    assert view.status_code == 200 and "TCP garantit" in str(view.json())


def test_api_browses_the_folders_of_the_computer(api, courses):
    seen = api.get("/sources/browse", params={"path": str(courses)}).json()
    assert [f["name"] for f in seen["folders"]] == ["Reseaux"]          # hidden folders left out
    assert seen["documents"] == 1 and seen["parent"] == str(courses.parent)
    assert api.get("/sources/browse", params={"path": str(courses / "nope")}).status_code == 400


def test_api_opens_the_folder_window_and_falls_back_without_one(api, monkeypatch, courses):
    monkeypatch.setattr(sources, "pick_folder", lambda: str(courses))
    assert api.post("/sources/pick-folder").json() == {"available": True, "path": str(courses)}
    monkeypatch.setattr(sources, "pick_folder", lambda: None)            # window closed
    assert api.post("/sources/pick-folder").json() == {"available": True, "path": None}

    def no_window():
        raise sources.NoFolderDialog("no screen")
    monkeypatch.setattr(sources, "pick_folder", no_window)
    assert api.post("/sources/pick-folder").json() == {"available": False, "path": None}


def test_the_files_of_a_source_being_removed_are_hidden_at_once(api, courses, monkeypatch):
    added = api.post("/sources/local", json={"path": str(courses)}).json()
    monkeypatch.setattr(sync_manager, "removing_sources", lambda: {added["id"]})
    assert api.get("/files").json() == []


# ─── Progress ────────────────────────────────────────────

def test_the_progress_shows_the_file_being_read_the_next_ones_and_the_ones_done(index, courses, monkeypatch):
    (courses / "zz.txt").write_text("Un troisieme document.", encoding="utf-8")
    source = sources.add_local_folder(str(courses))
    index["drive"] = [_drive_file("d1")]
    reading, go_on = threading.Event(), threading.Event()
    extract = sync_manager.extract_text_from_bytes

    def slow(file_bytes, name, fmt):
        if name == "zz.txt":
            reading.set()
            go_on.wait(5)
        return extract(file_bytes, name, fmt)

    monkeypatch.setattr(sync_manager, "extract_text_from_bytes", slow)
    running = threading.Thread(target=sync_manager.smart_sync)
    running.start()
    try:
        assert reading.wait(5)
        now = sync_manager.progress()
    finally:
        go_on.set()
        running.join(5)

    assert now["drive"]["state"] == "done" and now["drive"]["done"] == 1       # the main folder was read first
    pc = now[source.id]
    assert (pc["state"], pc["total"], pc["done"]) == ("reading", 3, 1)
    assert [(f["name"], f["state"]) for f in pc["files"]] == [
        ("zz.txt", "reading"), ("tcp.txt", "waiting"), ("notes.md", "indexed")]  # being read, next, done

    done = sync_manager.progress()[source.id]
    assert (done["state"], done["done"], done["errors"]) == ("done", 3, 0)
    assert [f["name"] for f in done["files"]] == ["tcp.txt", "zz.txt", "notes.md"]   # most recent first
    monkeypatch.setattr(sync_manager, "SHOW_FINISHED_S", 0)
    assert sync_manager.progress() == {}                                           # gone after the end


def test_the_progress_says_what_failed(index, courses, monkeypatch):
    source = sources.add_local_folder(str(courses))
    extract = sync_manager.extract_text_from_bytes

    def broken(file_bytes, name, fmt):
        if name == "notes.md":
            raise ValueError("fichier abime")
        return extract(file_bytes, name, fmt)

    monkeypatch.setattr(sync_manager, "extract_text_from_bytes", broken)
    sync_manager.smart_sync()
    pc = sync_manager.progress()[source.id]
    assert (pc["done"], pc["errors"]) == (2, 1)
    assert {f["name"]: (f["state"], f["error"]) for f in pc["files"]}["notes.md"] == ("error", "fichier abime")

    sync_manager.smart_sync()                                   # the failed file only is read again
    again = sync_manager.progress()[source.id]
    assert (again["total"], again["up_to_date"]) == (1, 1)


def test_a_source_that_cannot_be_listed_says_so(index, courses):
    source = sources.add_local_folder(str(courses))
    with file_registry._connect() as conn:
        conn.execute("UPDATE sources SET location = ? WHERE id = ?", (str(courses) + "-gone", source.id))
    sync_manager.smart_sync()
    pc = sync_manager.progress()[source.id]
    assert pc["state"] == "error" and "no longer on this computer" in pc["error"]


def test_api_gives_the_progress_of_each_source(api, courses):
    added = api.post("/sources/local", json={"path": str(courses)}).json()      # synced at once in these tests
    listed = {s["id"]: s for s in api.get("/sources").json()}
    assert listed[added["id"]]["progress"]["state"] == "done"
    assert listed[added["id"]]["progress"]["total"] == 2
