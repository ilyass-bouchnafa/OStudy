"""
Several Google accounts: each Drive folder is read with its own account; the
main account (token.json, the Drive folder of .env) is left as it is.
"""

import datetime
import json

import pytest
from fastapi.testclient import TestClient

import backend.main as main
from src import config, workspace
from src.ingestion import auth, file_registry, gdrive_loader, google_accounts, sources, sync_manager
from src.ingestion.gdrive_loader import SCOPES, DriveAuthRequired


def _creds(scopes=SCOPES, refresh_token="r"):
    from google.oauth2.credentials import Credentials
    return Credentials(token="access", refresh_token=refresh_token, token_uri="https://oauth2.googleapis.com/token",
                       client_id="id", client_secret="secret", scopes=scopes,
                       expiry=datetime.datetime.utcnow() + datetime.timedelta(hours=1))


class FakeFlow:
    def __init__(self, creds):
        self.creds = creds
        self.options = None

    def run_local_server(self, port, **options):
        self.options = options
        return self.creds


@pytest.fixture
def google(tmp_path, monkeypatch):
    """The main token in tmp_path, Google's page answered by `who` (the address of the account chosen)."""
    secret = tmp_path / "credentials.json"
    secret.write_text("{}", encoding="utf-8")
    main_token = tmp_path / "token.json"
    gdrive_loader.save_token(_creds(), str(main_token))
    monkeypatch.setattr(gdrive_loader, "TOKEN_FILE", str(main_token))
    monkeypatch.setattr(auth, "TOKEN_FILE", str(main_token))
    monkeypatch.setattr(auth, "CREDENTIALS_FILE", str(secret))
    monkeypatch.setattr(google_accounts, "_main_email_tried", set())
    state = {"who": "perso@gmail.com", "main": "ecole@univ.ma", "flow": None}
    monkeypatch.setattr(gdrive_loader, "account_email",
                        lambda account=None, creds=None: state["who"] if creds is not None else state["main"])

    def flow(path, scopes):
        state["flow"] = FakeFlow(_creds())
        return state["flow"]

    monkeypatch.setattr(auth.InstalledAppFlow, "from_client_secrets_file", flow)
    return state


def _connect(google, who):
    google["who"] = who
    auth.authorize(another=True)
    return {a["email"].lower(): a for a in google_accounts.all_accounts()}


def test_another_account_is_asked_which_account_and_gets_its_own_token(google):
    accounts = _connect(google, "perso@gmail.com")
    assert google["flow"].options["prompt"] == "select_account consent"
    assert list(accounts) == ["ecole@univ.ma", "perso@gmail.com"]          # the main one first, its address asked once
    perso = accounts["perso@gmail.com"]
    assert perso["state"] == "connected" and not perso["main"]
    token = json.loads(open(gdrive_loader.token_file(perso["id"]), encoding="utf-8").read())
    assert token["refresh_token"] == "r"


def test_an_account_connected_again_keeps_its_place(google):
    first = _connect(google, "perso@gmail.com")["perso@gmail.com"]["id"]
    again = _connect(google, "Perso@Gmail.com")
    assert len(again) == 2 and again["perso@gmail.com"]["id"] == first

    main_again = _connect(google, "ecole@univ.ma")                      # the main account chosen: its token renewed
    assert len(main_again) == 2 and main_again["ecole@univ.ma"]["main"]


def test_the_main_account_state_does_not_wait_for_another_account(google, monkeypatch):
    class Waiting:
        def is_alive(self):
            return True
    monkeypatch.setattr(config, "GOOGLE_DRIVE_FOLDER_ID", "main-folder")
    monkeypatch.setattr(auth, "_connect_thread", Waiting())
    monkeypatch.setattr(auth, "_connect_another", True)
    monkeypatch.setattr(auth, "_connect_workspace", workspace.current())   # asked by the account served now
    assert auth.drive_status()["state"] == "connected"
    assert auth.accounts_connect_status()["connecting"] is True


def test_a_failed_connection_of_another_account_is_said_to_it_only(google, monkeypatch):
    monkeypatch.setattr(config, "GOOGLE_DRIVE_FOLDER_ID", "main-folder")

    def refused(path, scopes):
        return FakeFlow(_creds(scopes=SCOPES[:1]))       # a box unchecked on Google's page
    monkeypatch.setattr(auth.InstalledAppFlow, "from_client_secrets_file", refused)
    auth.start_connect(another=True)
    auth._connect_thread.join(5)
    status = auth.accounts_connect_status()
    assert status["connecting"] is False and "Permission not granted" in status["error"]
    assert auth.drive_status()["message"] is None


def test_an_account_whose_token_was_refused_needs_reconnecting(google, monkeypatch):
    perso = _connect(google, "perso@gmail.com")["perso@gmail.com"]["id"]
    monkeypatch.setattr(gdrive_loader, "_load_credentials",
                        lambda creds=None, path=None: (_ for _ in ()).throw(DriveAuthRequired("Revoked.")))
    with pytest.raises(DriveAuthRequired):
        gdrive_loader.get_drive_service(perso)
    assert google_accounts.state(perso) == {"state": "not_authorized", "message": "Revoked."}
    assert google_accounts.state("main")["state"] == "connected"


def test_removing_an_account_deletes_its_token_only(google):
    perso = _connect(google, "perso@gmail.com")["perso@gmail.com"]["id"]
    google_accounts.remove(perso)
    assert [a["email"] for a in google_accounts.all_accounts()] == ["ecole@univ.ma"]
    with pytest.raises(ValueError):
        google_accounts.remove("main")


# ─── Drive folders read with their account ───────────────

class FakeDrive:
    """files().get / files().list / about() of one account."""

    def __init__(self, calls, account):
        self.calls, self.account = calls, account

    def files(self):
        return self

    def get(self, fileId, **kwargs):
        self.calls.append(("get", self.account, fileId))
        return _Run({"id": fileId, "name": "S8 Perso", "mimeType": gdrive_loader.FOLDER_MIME, "trashed": False})

    def list(self, q, **kwargs):
        self.calls.append(("list", self.account, q))
        return _Run({"files": [{"id": "f1", "name": "Algo"}, {"id": "f2", "name": "Maths"}]})


class _Run:
    def __init__(self, value):
        self.value = value

    def execute(self):
        return self.value


@pytest.fixture
def drives(google, monkeypatch):
    calls = []
    monkeypatch.setattr(gdrive_loader, "get_drive_service", lambda account=None: FakeDrive(calls, account or "main"))
    return calls


def test_a_drive_folder_is_read_with_the_account_chosen(google, drives, monkeypatch):
    perso = _connect(google, "perso@gmail.com")["perso@gmail.com"]["id"]
    source = sources.add_drive_folder("1AbCdEfGhIjKlMnOp", account=perso)
    assert source.account == perso and source.name == "S8 Perso"
    assert drives[-1] == ("get", perso, "1AbCdEfGhIjKlMnOp")
    assert sources.get_source(source.id).account == perso

    listed, downloaded = [], []
    monkeypatch.setattr(gdrive_loader, "list_files_recursive", lambda folder, account=None: listed.append(account) or [
        {"id": "x1", "name": "x1.pdf", "path": "TP/x1.pdf", "format": "pdf", "modifiedTime": "t1",
         "mimeType": "application/pdf"}])
    monkeypatch.setattr(sync_manager, "download_file",
                        lambda file_id, name, mime, account=None: downloaded.append(account) or b"bytes")
    monkeypatch.setattr(sync_manager, "DRIVE_CACHE_DIR", "")
    files = sources.list_files(source)
    assert listed == [perso] and files[0]["path"] == "S8 Perso/TP/x1.pdf"
    assert sources.read_bytes({**files[0]}) == b"bytes" and downloaded == [perso]


def test_an_unknown_account_cannot_read_a_folder(google, drives):
    with pytest.raises(sources.SourceError, match="not connected"):
        sources.add_drive_folder("1AbCdEfGhIjKlMnOp", account="acc-unknown")


def test_the_folders_of_an_account_are_listed_to_choose_one(google, drives):
    assert gdrive_loader.list_folders("root", "main") == [{"id": "f1", "name": "Algo"}, {"id": "f2", "name": "Maths"}]
    gdrive_loader.list_folders("shared", "main")
    gdrive_loader.list_folders("1AbCdEfG", "main")
    queries = [q for kind, _, q in drives if kind == "list"]
    assert queries[0].startswith("'root' in parents and mimeType=")
    assert queries[1].startswith("sharedWithMe and ")
    assert queries[2].startswith("'1AbCdEfG' in parents and ")
    with pytest.raises(ValueError):
        gdrive_loader.list_folders("x' or name contains '", "main")         # never inside the query


# ─── API ─────────────────────────────────────────────────

@pytest.fixture
def api(google, monkeypatch):
    monkeypatch.setattr(main, "start_background_sync", lambda **_: True)
    return TestClient(main.app)


def test_api_lists_accounts_with_the_folders_read_with_them(api, google, drives, monkeypatch):
    monkeypatch.setattr(config, "GOOGLE_DRIVE_FOLDER_ID", "main-folder")
    perso = _connect(google, "perso@gmail.com")["perso@gmail.com"]["id"]
    added = api.post("/sources/drive", json={"link": "1AbCdEfGhIjKlMnOp", "account": perso})
    assert added.status_code == 201 and added.json()["account_email"] == "perso@gmail.com"

    seen = api.get("/accounts").json()
    assert [(a["email"], a["sources"]) for a in seen["accounts"]] == [("ecole@univ.ma", ["Google Drive"]), ("perso@gmail.com", ["S8 Perso"])]
    assert api.delete(f"/accounts/{perso}").status_code == 409                # its folder first
    api.delete(f"/sources/{added.json()['id']}")
    assert api.delete(f"/accounts/{perso}").json() == {"id": perso}
    assert api.delete("/accounts/main").status_code == 400
    assert api.delete("/accounts/acc-unknown").status_code == 404


def test_api_starts_the_connection_of_another_account(api, monkeypatch):
    started = []
    monkeypatch.setattr(auth, "start_connect", lambda another=False: started.append(another) or True)
    assert api.post("/accounts/connect").json() == {"started": True} and started == [True]


def test_api_lists_the_folders_of_an_account(api, drives):
    assert api.get("/accounts/main/folders", params={"parent": "shared"}).json() == {
        "folders": [{"id": "f1", "name": "Algo"}, {"id": "f2", "name": "Maths"}]}
    assert api.get("/accounts/main/folders", params={"parent": "a b"}).status_code == 400
    assert api.get("/accounts/acc-unknown/folders").status_code == 404


def test_the_main_drive_folder_is_read_with_the_main_account(google, monkeypatch):
    monkeypatch.setattr(config, "GOOGLE_DRIVE_FOLDER_ID", "main-folder")
    accounts = []
    monkeypatch.setattr(gdrive_loader, "list_files_recursive", lambda folder, **kw: accounts.append(kw) or [])
    sources.list_files(sources.main_source())
    assert accounts == [{}]
    assert file_registry.MAIN_SOURCE == "drive"


def test_another_account_can_be_connected_from_the_command_line(monkeypatch, tmp_path, capsys):
    from src.ingestion import auth
    secret = tmp_path / "credentials.json"
    secret.write_text("{}")
    monkeypatch.setattr(auth, "CREDENTIALS_FILE", str(secret))
    asked = []

    def authorize(another=False, timeout_seconds=None):
        asked.append(another)
        auth._connected_email = "ecole@example.org"
        return object()

    monkeypatch.setattr(auth, "authorize", authorize)
    assert auth.main(["--another"]) == 0 and asked == [True]
    assert "ecole@example.org" in capsys.readouterr().out
