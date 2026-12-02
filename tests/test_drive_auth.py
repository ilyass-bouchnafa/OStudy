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

    def run_local_server(self, port):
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
