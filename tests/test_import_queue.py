"""
Import de plusieurs fichiers : doublons par empreinte du contenu, indexation
en arriere-plan sous le verrou du sync, etat visible dans /imports et /files.
Drive et l'indexation sont remplaces par des faux ; registre reel (isole).
"""

import hashlib
import threading

import pytest
from fastapi.testclient import TestClient

import backend.main as main
from src import config
from src.ingestion import drive_uploader, file_registry, gdrive_loader, import_queue, sync_manager


@pytest.fixture
def drive(monkeypatch):
    """Faux Drive (un id par envoi) et fausse indexation (1 chunk, 0 pour un fichier 'vide')."""
    state = {"uploads": [], "indexed": [], "gate": None}

    def upload(file_bytes, file_name, file_extension):
        state["uploads"].append(file_name)
        return {"id": f"id{len(state['uploads'])}", "name": file_name, "modifiedTime": "2026-12-03T10:00:00.000Z"}

    def ingest(meta, data):
        if state["gate"] is not None:
            state["gate"].wait(5)
        if b"broken" in data:
            raise ValueError("parser internals")
        n = 0 if b"scan" in data else 1
        file_registry.record(meta, n_chunks=n, content_hash=hashlib.sha256(data).hexdigest())
        state["indexed"].append(meta["name"])
        return [f"{meta['id']}_c{i}" for i in range(n)]

    monkeypatch.setattr(drive_uploader, "upload_file_to_drive", upload)
    monkeypatch.setattr(sync_manager, "ingest_drive_file", ingest)
    return state


@pytest.fixture
def api():
    return TestClient(main.app)


def _send(api, name, content):
    return api.post("/upload", files={"file": (name, content)})


def test_a_batch_imports_each_file_and_reports_each_one(api, drive):
    replies = [_send(api, name, content).json() for name, content in [
        ("cours1.pdf", b"cours un"), ("copie.pdf", b"cours un"), ("scan.pdf", b"scan"), ("casse.docx", b"broken")]]
    assert [r["status"] for r in replies] == ["queued", "duplicate", "queued", "queued"]
    assert replies[1]["duplicate_of"] == "cours1.pdf"
    assert drive["uploads"] == ["cours1.pdf", "scan.pdf", "casse.docx"]         # le doublon n'est pas envoye
    assert _send(api, "notes.exe", b"x").status_code == 400                       # refuse avant tout envoi

    assert import_queue.wait_idle()
    jobs = {j["file_name"]: j for j in api.get("/imports").json()}
    assert (jobs["cours1.pdf"]["status"], jobs["cours1.pdf"]["chunks"]) == ("indexed", 1)
    assert jobs["scan.pdf"]["status"] == "empty"
    assert jobs["casse.docx"]["status"] == "error" and "internals" not in jobs["casse.docx"]["error"]
    assert jobs["copie.pdf"]["status"] == "duplicate"
    statuses = {f["name"]: f["status"] for f in api.get("/files").json()}
    assert statuses == {"cours1.pdf": "indexed", "scan.pdf": "empty", "casse.docx": "error"}


def test_files_being_indexed_are_listed_and_skipped_by_the_sync(api, drive):
    drive["gate"] = threading.Event()
    _send(api, "a.pdf", b"aaa")
    _send(api, "b.pdf", b"bbb")
    listed = {f["name"]: f["status"] for f in api.get("/files").json()}
    assert set(listed) == {"a.pdf", "b.pdf"} and set(listed.values()) <= {"queued", "indexing"}
    assert import_queue.pending_ids() == {"id1", "id2"}
    drive["gate"].set()
    assert import_queue.wait_idle()
    assert import_queue.pending_ids() == set() and drive["indexed"] == ["a.pdf", "b.pdf"]


def test_indexing_waits_for_a_running_sync(api, drive):
    with sync_manager._sync_lock:
        _send(api, "a.pdf", b"aaa")
        assert not import_queue.wait_idle(0.3)
        assert api.get("/imports").json()[0]["status"] == "queued"
    assert import_queue.wait_idle()
    assert drive["indexed"] == ["a.pdf"]


def test_the_sent_file_is_cached_for_the_viewer_and_the_sync(api, drive):
    _send(api, "a.pdf", b"contenu du cours")
    assert import_queue.wait_idle()
    path = sync_manager.cache_path("id1", "2026-12-03T10:00:00.000Z")
    assert path.read_bytes() == b"contenu du cours"


def test_a_file_already_in_the_documents_is_a_duplicate(api, drive):
    file_registry.record({"id": "old", "name": "IA.pdf", "path": "S1/IA.pdf", "format": "pdf",
                          "modifiedTime": "t1"}, n_chunks=3, content_hash=hashlib.sha256(b"cours IA").hexdigest())
    reply = _send(api, "IA (1).pdf", b"cours IA").json()
    assert reply["status"] == "duplicate" and reply["duplicate_of"] == "S1/IA.pdf" and reply["drive_id"] == "old"
    assert drive["uploads"] == []


def test_files_indexed_before_content_hashes_are_recognized_from_the_cache(api, drive):
    file_registry.record({"id": "old", "name": "IA.pdf", "path": "IA.pdf", "format": "pdf", "modifiedTime": "t1"},
                         n_chunks=3)
    sync_manager.store_in_cache("old", "t1", b"cours IA")
    assert _send(api, "IA.pdf", b"cours IA").json()["status"] == "duplicate"


def test_the_same_content_sent_twice_at_once_is_uploaded_once(api, drive, monkeypatch):
    sending = threading.Event()
    release = threading.Event()

    def slow_upload(file_bytes, file_name, file_extension):
        sending.set()
        release.wait(5)
        return {"id": "id1", "name": file_name, "modifiedTime": "t1"}

    monkeypatch.setattr(drive_uploader, "upload_file_to_drive", slow_upload)
    first = threading.Thread(target=_send, args=(api, "a.pdf", b"meme contenu"))
    first.start()
    assert sending.wait(5)
    assert _send(api, "a-copie.pdf", b"meme contenu").json()["status"] == "duplicate"
    release.set()
    first.join(5)


def test_too_many_waiting_files_are_refused(api, drive, monkeypatch):
    monkeypatch.setattr(import_queue, "MAX_PENDING", 1)
    drive["gate"] = threading.Event()
    assert _send(api, "a.pdf", b"aaa").json()["status"] == "queued"
    response = _send(api, "b.pdf", b"bbb")
    assert response.status_code == 429 and "waiting" in response.json()["detail"]
    drive["gate"].set()


def test_sync_skips_files_the_import_queue_will_index(monkeypatch, drive):
    drive["gate"] = threading.Event()
    import_queue.submit(b"aaa", "a.pdf", ".pdf")
    listing = [{"id": "id1", "name": "a.pdf", "mimeType": "application/pdf", "path": "a.pdf", "format": "pdf",
                "modifiedTime": "2026-12-03T10:00:00.000Z"}]
    monkeypatch.setattr(gdrive_loader, "list_files_recursive", lambda folder: listing)
    monkeypatch.setattr(config, "GOOGLE_DRIVE_FOLDER_ID", "main-folder")
    monkeypatch.setattr(sync_manager, "count_points", lambda: 0)
    stats = sync_manager._run_sync(force_all=False)
    assert (stats["new"], stats["skipped"]) == (0, 1)
    drive["gate"].set()
    assert import_queue.wait_idle() and drive["indexed"] == ["a.pdf"]
