import httplib2
import pytest
from googleapiclient.errors import HttpError

from src.ingestion import gdrive_loader

PDF = "application/pdf"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
GDOC = "application/vnd.google-apps.document"


def _file(id_, name, mime=PDF):
    return {"id": id_, "name": name, "mimeType": mime, "modifiedTime": f"t-{id_}"}


def _shortcut(id_, name, target_id):
    return {"id": id_, "name": name, "mimeType": gdrive_loader.SHORTCUT_MIME, "shortcutDetails": {"targetId": target_id}}


class _Request:
    def __init__(self, result):
        self._result = result

    def execute(self):
        if isinstance(self._result, Exception):
            raise self._result
        return self._result


class FakeFiles:
    """Mimics files().list (paginated, PAGE_SIZE items per page), get, get_media, export_media."""

    PAGE_SIZE = 2

    def __init__(self, children: dict, by_id: dict):
        self.children, self.by_id = children, by_id
        self.list_calls, self.export_calls, self.media_calls = 0, [], []

    def list(self, q, fields, orderBy, pageSize, pageToken=None, **options):
        assert options == {"supportsAllDrives": True, "includeItemsFromAllDrives": True}   # shared drives too
        self.list_calls += 1
        items = self.children.get(q.split("'")[1], [])
        start = int(pageToken or 0)
        response = {"files": [dict(i) for i in items[start:start + self.PAGE_SIZE]]}
        if start + self.PAGE_SIZE < len(items):
            response["nextPageToken"] = str(start + self.PAGE_SIZE)
        return _Request(response)

    def get(self, fileId, fields):
        if fileId not in self.by_id:
            return _Request(HttpError(httplib2.Response({"status": "404"}), b"not found"))
        return _Request(dict(self.by_id[fileId]))

    def export_media(self, fileId, mimeType):
        self.export_calls.append((fileId, mimeType))
        return b"exported"

    def get_media(self, fileId):
        self.media_calls.append(fileId)
        return b"binary"


class FakeService:
    def __init__(self, files):
        self._files = files

    def files(self):
        return self._files


@pytest.fixture
def drive(monkeypatch):
    folder = {"id": "F1", "name": "S5", "mimeType": gdrive_loader.FOLDER_MIME, "modifiedTime": ""}
    children = {
        "ROOT": [
            _file("a", "a.pdf"),
            _file("b", "b.pdf"),
            _file("c", "c.pdf"),
            folder,
            _shortcut("s1", "raccourci vers b", "b"),        # doublon de b
            _shortcut("s2", "raccourci vers racine", "ROOT"),  # cycle
            _shortcut("s3", "raccourci casse", "missing"),
            _file("img", "photo.png", "image/png"),            # non supporte
            _shortcut("s4", "raccourci vers e", "e"),          # fichier hors du dossier
        ],
        "F1": [_file("d", "d.docx", DOCX)],
    }
    root = {"id": "ROOT", "name": "Drive", "mimeType": gdrive_loader.FOLDER_MIME, "modifiedTime": ""}
    by_id = {"b": _file("b", "b.pdf"), "ROOT": root, "e": _file("e", "e.pdf")}
    files = FakeFiles(children, by_id)
    builds = []
    monkeypatch.setattr(gdrive_loader, "get_drive_service", lambda account=None: builds.append(1) or FakeService(files))
    files.builds = builds
    return files


def test_listing_follows_pages_folders_and_shortcuts(drive):
    listed = {f["id"]: f for f in gdrive_loader.list_files_recursive("ROOT")}

    assert set(listed) == {"a", "b", "c", "d", "e"}
    assert listed["d"]["path"] == "S5/d.docx"
    assert listed["d"]["format"] == "docx"
    # un raccourci prend l'id et la date de modification de sa cible
    assert listed["e"]["modifiedTime"] == "t-e"


def test_root_folder_with_more_items_than_a_page_is_fully_read(drive):
    gdrive_loader.list_files_recursive("ROOT")
    # ROOT : 9 elements par pages de 2 -> 5 appels ; F1 : 1 appel
    assert drive.list_calls == 6


def test_drive_service_is_built_once_per_listing(drive):
    gdrive_loader.list_files_recursive("ROOT")
    assert len(drive.builds) == 1


@pytest.fixture
def fake_download(monkeypatch):
    class FakeDownloader:
        def __init__(self, buffer, request):
            self.buffer, self.request = buffer, request

        def next_chunk(self):
            self.buffer.write(self.request)
            return None, True

    monkeypatch.setattr(gdrive_loader, "MediaIoBaseDownload", FakeDownloader)


def test_google_docs_are_exported_as_pdf(drive, fake_download):
    assert gdrive_loader.download_file("g1", "notes", GDOC) == b"exported"
    assert drive.export_calls == [("g1", "application/pdf")]


def test_regular_files_are_downloaded_as_is(drive, fake_download):
    assert gdrive_loader.download_file("a", "a.pdf", PDF) == b"binary"
    assert drive.media_calls == ["a"]
