"""The account from the settings: name and photo, password, sessions, deletion."""
import pytest
from fastapi.testclient import TestClient

from backend import accounts_routes, main
from src import accounts, workspace

pytestmark = pytest.mark.real_sessions

PASSWORD = "correct horse battery"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64
FIREFOX = "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:140.0) Gecko/20100101 Firefox/140.0"
PHONE = "Mozilla/5.0 (Linux; Android 15) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Mobile Safari/537.36"


def signed_in(email="ines@example.com", agent=FIREFOX, register=True):
    client = TestClient(main.app, headers={"user-agent": agent})
    path = "/auth/register" if register else "/auth/login"
    assert client.post(path, json={"email": email, "password": PASSWORD}).status_code in (200, 201)
    return client


def test_the_name_and_the_photo_are_changed_from_the_settings():
    client = signed_in()
    assert client.patch("/auth/me", json={"name": "  Inès  "}).json()["name"] == "Inès"
    assert client.get("/auth/me").json()["name"] == "Inès"

    assert client.get("/auth/me/photo").status_code == 404
    view = client.put("/auth/me/photo", files={"file": ("me.png", PNG, "image/png")}).json()
    assert view["photo"] is True
    shown = client.get("/auth/me/photo")
    assert shown.content == PNG and shown.headers["content-type"] == "image/png"
    assert client.delete("/auth/me/photo").json()["photo"] is False
    assert not any(accounts._photos().iterdir())                 # the file left with it


@pytest.mark.parametrize("name, data, kind, reason", [
    ("me.gif", b"GIF89a" + b"\x00" * 10, "image/gif", "PNG, JPEG or WebP"),
    ("me.png", b"<svg onload=alert(1)>", "image/png", "not the image it claims"),
    ("big.png", PNG + b"\x00" * accounts.MAX_PHOTO_BYTES, "image/png", "2 MB"),
], ids=["gif", "disguised", "too-big"])
def test_a_photo_that_is_not_a_small_image_is_refused(name, data, kind, reason):
    response = signed_in().put("/auth/me/photo", files={"file": (name, data, kind)})
    assert response.status_code == 400 and reason in response.json()["detail"]


def test_changing_the_password_asks_the_current_one_and_ends_the_other_sessions():
    laptop = signed_in()
    phone = signed_in(agent=PHONE, register=False)
    wrong = laptop.post("/auth/password", json={"current": "not it at all", "new": "a brand new secret"})
    assert wrong.status_code == 403
    assert laptop.post("/auth/password", json={"current": PASSWORD, "new": "short"}).status_code == 400

    assert laptop.post("/auth/password", json={"current": PASSWORD, "new": "a brand new secret"}).status_code == 200
    assert laptop.get("/auth/me").status_code == 200                 # this session goes on
    assert phone.get("/auth/me").status_code == 401                  # the other one ended
    again = TestClient(main.app).post("/auth/login", json={"email": "ines@example.com", "password": "a brand new secret"})
    assert again.status_code == 200


def test_an_account_made_with_google_sets_a_password_without_an_old_one():
    user = accounts.google_account("google-1", "lina@example.com", True, "Lina")
    assert user["email_verified"] is True
    client = TestClient(main.app)
    client.cookies.set(accounts_routes.SESSION_COOKIE, accounts.new_session(user["id"]))
    assert client.post("/auth/password", json={"new": "a brand new secret"}).json()["password"] is True


def test_the_sessions_are_listed_by_device_and_the_others_can_be_signed_out():
    laptop = signed_in()
    phone = signed_in(agent=PHONE, register=False)
    listed = laptop.get("/auth/sessions").json()["sessions"]
    assert sorted(s["device"] for s in listed) == ["Chrome on Android", "Firefox on Windows"]
    assert [s["device"] for s in listed if s["current"]] == ["Firefox on Windows"]

    other = next(s for s in listed if not s["current"])
    assert laptop.delete(f"/auth/sessions/{other['id']}").json() == {"ended": 1}
    assert phone.get("/auth/me").status_code == 401
    assert laptop.delete(f"/auth/sessions/{other['id']}").status_code == 404

    signed_in(agent=PHONE, register=False)
    assert laptop.post("/auth/sessions/end-others").json() == {"ended": 1}
    assert [s["current"] for s in laptop.get("/auth/sessions").json()["sessions"]] == [True]


def test_a_session_of_another_account_cannot_be_ended():
    signed_in()
    yanis = signed_in(email="yanis@example.com")
    ines = signed_in(register=False)
    target = ines.get("/auth/sessions").json()["sessions"][0]["id"]
    assert yanis.delete(f"/auth/sessions/{target}").status_code == 404


class FakeQdrant:
    def __init__(self, fail=False):
        self.fail, self.dropped = fail, []

    def collection_exists(self, name):
        if self.fail:
            raise ConnectionError("qdrant is down")
        return True


@pytest.fixture
def qdrant(monkeypatch):
    from src.retrieval import qdrant_store
    fake = FakeQdrant()
    monkeypatch.setattr(qdrant_store, "get_client", lambda: fake)
    monkeypatch.setattr(qdrant_store, "drop_collection", lambda: fake.dropped.append(workspace.collection()))
    return fake


def test_deleting_an_account_erases_its_workspace_and_signs_out(qdrant, tmp_path, monkeypatch):
    monkeypatch.setattr(workspace, "USERS_DIR", tmp_path / "users")
    signed_in()                                                       # the computer owner
    yanis = signed_in(email="yanis@example.com")
    ws = next(u for u in [accounts.get(i) for i in _ids()] if u["email"] == "yanis@example.com")["workspace"]
    (workspace.folder(ws) / "notes.db").write_bytes(b"notes")

    assert yanis.post("/auth/delete", json={"confirmation": "not it at all"}).status_code == 403
    assert (workspace.USERS_DIR / ws).is_dir()
    done = yanis.post("/auth/delete", json={"confirmation": PASSWORD})
    assert done.json() == {"signed_out": True}
    assert qdrant.dropped == [workspace.collection(ws)]
    assert not (workspace.USERS_DIR / ws).exists()
    assert yanis.get("/auth/me").status_code == 401
    assert TestClient(main.app).post("/auth/login", json={"email": "yanis@example.com",
                                                          "password": PASSWORD}).status_code == 401


def test_the_computer_owner_and_an_unreachable_index_keep_the_account(qdrant, tmp_path, monkeypatch):
    monkeypatch.setattr(workspace, "USERS_DIR", tmp_path / "users")
    owner = signed_in()
    refused = owner.post("/auth/delete", json={"confirmation": PASSWORD})
    assert refused.status_code == 409 and refused.json()["code"] == "computer_owner"

    yanis = signed_in(email="yanis@example.com")
    qdrant.fail = True
    assert yanis.post("/auth/delete", json={"confirmation": PASSWORD}).status_code == 503
    assert yanis.get("/auth/me").status_code == 200


def test_a_google_account_confirms_its_deletion_with_its_address(qdrant, tmp_path, monkeypatch):
    monkeypatch.setattr(workspace, "USERS_DIR", tmp_path / "users")
    signed_in()
    user = accounts.google_account("google-2", "lina@example.com", True, "Lina")
    client = TestClient(main.app)
    client.cookies.set(accounts_routes.SESSION_COOKIE, accounts.new_session(user["id"]))
    assert client.post("/auth/delete", json={"confirmation": "someone@example.com"}).status_code == 403
    assert client.post("/auth/delete", json={"confirmation": " Lina@Example.com "}).status_code == 200


def test_device_names():
    assert accounts.device(FIREFOX) == "Firefox on Windows"
    assert accounts.device(PHONE) == "Chrome on Android"
    assert accounts.device("") == "Unknown device"


def _ids():
    from contextlib import closing
    with closing(accounts._connect()) as conn:
        return [row[0] for row in conn.execute("SELECT id FROM users")]


def test_deleting_an_account_erases_what_ostudy_knew_about_the_student(qdrant, tmp_path, monkeypatch):
    from src import learner_store
    monkeypatch.setattr(workspace, "USERS_DIR", tmp_path / "users")
    signed_in()
    yanis = signed_in(email="yanis@example.com")
    yanis.put("/learner/answers", json={"question": "age", "value": "18_plus"})
    ws = next(u for u in [accounts.get(i) for i in _ids()] if u["email"] == "yanis@example.com")["workspace"]
    assert (workspace.folder(ws) / "learner.db").exists()
    yanis.post("/auth/delete", json={"confirmation": PASSWORD})
    assert not (workspace.USERS_DIR / ws).exists()
    with workspace.using(ws):                       # the same workspace id again: nothing left
        assert learner_store.profile() == {}
