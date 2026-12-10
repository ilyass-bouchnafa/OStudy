"""Chargement du token Google : JSON seulement, scopes reduits, jamais de navigateur depuis le serveur."""

import datetime
import json

import pytest
from google.auth.exceptions import RefreshError
from google.oauth2.credentials import Credentials

from src.ingestion import auth, gdrive_loader
from src.ingestion.gdrive_loader import SCOPES, DriveAuthRequired


@pytest.fixture
def token_paths(tmp_path, monkeypatch):
    token, legacy = tmp_path / "token.json", tmp_path / "token.pickle"
    monkeypatch.setattr(gdrive_loader, "TOKEN_FILE", str(token))
    monkeypatch.setattr(gdrive_loader, "LEGACY_TOKEN_FILE", str(legacy))
    return token, legacy


def _creds(scopes=SCOPES, expired=False, refresh_token="r"):
    delta = datetime.timedelta(hours=-1 if expired else 1)
    return Credentials(token="access", refresh_token=refresh_token, token_uri="https://oauth2.googleapis.com/token",
                       client_id="id", client_secret="secret", scopes=scopes,
                       expiry=datetime.datetime.utcnow() + delta)


def test_valid_json_token_is_loaded(token_paths):
    token, _ = token_paths
    gdrive_loader.save_token(_creds(), str(token))
    assert gdrive_loader._load_credentials().valid


def test_missing_token_asks_for_the_auth_command_instead_of_opening_a_browser(token_paths):
    with pytest.raises(DriveAuthRequired, match="python -m src.ingestion.auth"):
        gdrive_loader._load_credentials()


def test_old_pickle_token_is_never_unpickled(token_paths):
    _, legacy = token_paths
    legacy.write_bytes(b"not a pickle: loading it would raise UnpicklingError")
    with pytest.raises(DriveAuthRequired, match="token.pickle"):
        gdrive_loader._load_credentials()
    assert not hasattr(gdrive_loader, "pickle")


def test_token_with_the_old_full_drive_scope_requires_new_consent(token_paths):
    token, _ = token_paths
    gdrive_loader.save_token(_creds(scopes=["https://www.googleapis.com/auth/drive"]), str(token))
    with pytest.raises(DriveAuthRequired, match="permissions"):
        gdrive_loader._load_credentials()


def test_expired_token_is_refreshed_and_saved(token_paths, monkeypatch):
    token, _ = token_paths
    gdrive_loader.save_token(_creds(expired=True), str(token))

    def fake_refresh(self, request):
        self.token = "new-access"
        self.expiry = datetime.datetime.utcnow() + datetime.timedelta(hours=1)

    monkeypatch.setattr(Credentials, "refresh", fake_refresh)
    assert gdrive_loader._load_credentials().token == "new-access"
    assert json.loads(token.read_text(encoding="utf-8"))["token"] == "new-access"


def test_a_token_held_open_for_a_moment_is_still_replaced(token_paths, monkeypatch):
    """Windows: an antivirus or a second server reading token.json makes the replacement
    fail with WinError 5 for a moment; the save tries again instead of failing."""
    token, _ = token_paths
    real_replace, refusals = gdrive_loader.os.replace, []

    def busy_twice(src, dst):
        if len(refusals) < 2:
            refusals.append(dst)
            raise PermissionError(5, "Access is denied")
        real_replace(src, dst)

    monkeypatch.setattr(gdrive_loader.os, "replace", busy_twice)
    monkeypatch.setattr(gdrive_loader.time, "sleep", lambda _: None)
    gdrive_loader.save_token(_creds(), str(token))
    assert len(refusals) == 2 and json.loads(token.read_text(encoding="utf-8"))["token"] == "access"
    assert not list(token.parent.glob("*.tmp"))     # no temporary file left behind


def test_a_refreshed_token_that_cannot_be_saved_still_works(token_paths, monkeypatch):
    token, _ = token_paths
    gdrive_loader.save_token(_creds(expired=True), str(token))

    def fake_refresh(self, request):
        self.token = "new-access"
        self.expiry = datetime.datetime.utcnow() + datetime.timedelta(hours=1)

    def locked(src, dst):
        raise PermissionError(5, "Access is denied")

    monkeypatch.setattr(Credentials, "refresh", fake_refresh)
    monkeypatch.setattr(gdrive_loader.os, "replace", locked)
    monkeypatch.setattr(gdrive_loader.time, "sleep", lambda _: None)
    assert gdrive_loader._load_credentials().token == "new-access"
    assert not list(token.parent.glob("*.tmp"))


def test_revoked_token_asks_for_the_auth_command(token_paths, monkeypatch):
    token, _ = token_paths
    gdrive_loader.save_token(_creds(expired=True), str(token))

    def revoked(self, request):
        raise RefreshError("invalid_grant")

    monkeypatch.setattr(Credentials, "refresh", revoked)
    with pytest.raises(DriveAuthRequired, match="revoked"):
        gdrive_loader._load_credentials()


class FakeFlow:
    def __init__(self, creds):
        self.creds = creds

    def run_local_server(self, port, **options):
        self.options = options
        return self.creds


@pytest.fixture
def auth_paths(token_paths, tmp_path, monkeypatch):
    secret = tmp_path / "credentials.json"
    secret.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(auth, "CREDENTIALS_FILE", str(secret))
    monkeypatch.setattr(auth, "TOKEN_FILE", str(token_paths[0]))
    monkeypatch.setattr(gdrive_loader, "TOKEN_FILE", str(token_paths[0]))
    return token_paths[0]


def test_auth_command_saves_a_json_token(auth_paths, monkeypatch):
    creds = _creds()
    creds._granted_scopes = SCOPES
    monkeypatch.setattr(auth.InstalledAppFlow, "from_client_secrets_file", lambda path, scopes: FakeFlow(creds))
    assert auth.main() == 0
    assert set(json.loads(auth_paths.read_text(encoding="utf-8"))["scopes"]) == set(SCOPES)


def test_auth_command_refuses_a_partial_consent(auth_paths, monkeypatch):
    creds = _creds()
    creds._granted_scopes = [SCOPES[1]]   # lecture du Drive decochee
    monkeypatch.setattr(auth.InstalledAppFlow, "from_client_secrets_file", lambda path, scopes: FakeFlow(creds))
    assert auth.main() == 1
    assert not auth_paths.exists()


# ─── State shown by the app, and "Reconnect Google Drive" ─

@pytest.fixture
def drive_paths(auth_paths, monkeypatch):
    monkeypatch.setattr(auth.config, "GOOGLE_DRIVE_FOLDER_ID", "folder")
    monkeypatch.setattr(gdrive_loader, "_auth_problem", None)
    monkeypatch.setattr(auth, "_connect_error", None)
    monkeypatch.setattr(auth, "_connect_thread", None)
    return auth_paths


def test_drive_state_needs_a_folder_a_client_and_a_token(drive_paths, monkeypatch, tmp_path):
    assert auth.drive_status()["state"] == "not_authorized"            # client secret, no token yet
    gdrive_loader.save_token(_creds())
    assert auth.drive_status() == {"state": "connected", "message": None}
    gdrive_loader.save_token(_creds(scopes=["https://www.googleapis.com/auth/drive"]))
    assert auth.drive_status()["state"] == "not_authorized"            # old permissions
    monkeypatch.setattr(auth.config, "GOOGLE_DRIVE_FOLDER_ID", None)
    assert auth.drive_status()["state"] == "not_configured"


def test_a_token_google_refused_stays_disconnected_until_a_new_one_is_saved(drive_paths, monkeypatch):
    gdrive_loader.save_token(_creds(expired=True))
    monkeypatch.setattr(gdrive_loader, "_creds", None)

    def revoked(self, request):
        raise RefreshError("invalid_grant")

    monkeypatch.setattr(Credentials, "refresh", revoked)
    with pytest.raises(DriveAuthRequired):
        gdrive_loader.get_drive_service()
    assert auth.drive_status()["state"] == "not_authorized"
    assert "revoked" in auth.drive_status()["message"]
    monkeypatch.setattr(gdrive_loader, "token_mtime", lambda: -1.0)   # a new token was written since
    assert auth.drive_status()["state"] == "connected"


def test_reconnecting_from_the_app_saves_the_token_and_reports_a_partial_consent(drive_paths, monkeypatch):
    creds = _creds()
    creds._granted_scopes = SCOPES
    flow = FakeFlow(creds)
    monkeypatch.setattr(auth.InstalledAppFlow, "from_client_secrets_file", lambda path, scopes: flow)
    assert auth.start_connect()
    auth._connect_thread.join(5)
    assert auth.drive_status()["state"] == "connected" and drive_paths.exists()
    assert flow.options["timeout_seconds"] == auth.CONNECT_TIMEOUT_S

    drive_paths.unlink()
    creds._granted_scopes = [SCOPES[1]]
    auth.start_connect()
    auth._connect_thread.join(5)
    status = auth.drive_status()
    assert status["state"] == "not_authorized" and "keep every box checked" in status["message"]


def test_health_says_the_drive_state_and_the_app_can_start_the_consent(drive_paths, monkeypatch):
    from fastapi.testclient import TestClient

    import backend.main as main
    client = TestClient(main.app)
    assert client.get("/health").json()["drive"]["state"] == "not_authorized"
    monkeypatch.setattr(auth, "start_connect", lambda: True)
    assert client.post("/drive/connect").json() == {"started": True}
    monkeypatch.setattr(auth, "CREDENTIALS_FILE", str(drive_paths.parent / "missing.json"))
    assert client.post("/drive/connect").status_code == 503
