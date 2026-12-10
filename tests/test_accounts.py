"""Accounts: creating one, signing in with a password or with Google, sessions, sign-out."""
from contextlib import closing
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from backend import accounts_routes, main
from src import accounts, config, workspace

pytestmark = pytest.mark.real_sessions

PASSWORD = "correct horse battery"


@pytest.fixture
def client():
    return TestClient(main.app)


def register(client, email="ines@example.com", password=PASSWORD, **extra):
    return client.post("/auth/register", json={"email": email, "password": password, **extra})


# ─── Passwords ───────────────────────────────────────────

def test_a_password_is_kept_as_a_salted_hash_never_as_itself():
    first, second = accounts.hash_password(PASSWORD), accounts.hash_password(PASSWORD)
    assert PASSWORD not in first and first != second            # a new salt each time
    assert accounts.check_password(PASSWORD, first) and accounts.check_password(PASSWORD, second)
    assert not accounts.check_password("wrong horse battery", first)
    assert not accounts.check_password(PASSWORD, None) and not accounts.check_password(PASSWORD, "garbage")


# ─── Creating an account ─────────────────────────────────

def test_the_first_account_owns_the_computer_and_the_next_ones_get_their_own_workspace(client):
    assert client.get("/auth/methods").json() == {"password": True, "google": False, "mail": False, "first": True}
    first = register(client)
    assert first.status_code == 201
    assert first.json() == {"email": "ines@example.com", "name": None, "password": True, "google": False,
                            "computer_owner": True, "email_verified": False, "photo": False}
    cookie = first.headers["set-cookie"]
    assert accounts_routes.SESSION_COOKIE in cookie and "HttpOnly" in cookie and "samesite=lax" in cookie.lower()
    assert client.get("/auth/me").json()["email"] == "ines@example.com"     # signed in at once

    second = register(TestClient(main.app), email="Yanis@Example.com ", name="Yanis")
    assert second.json()["computer_owner"] is False and second.json()["email"] == "yanis@example.com"
    owners = {u["email"]: u["workspace"] for u in _users()}
    assert owners["ines@example.com"] == workspace.LOCAL and workspace.valid(owners["yanis@example.com"])
    assert owners["yanis@example.com"] != workspace.LOCAL
    assert client.get("/auth/methods").json()["first"] is False


@pytest.mark.parametrize("email, password, status, code", [
    ("not-an-address", PASSWORD, 400, "invalid_email"),
    ("ines@example.com", "short", 400, "weak_password"),
])
def test_a_wrong_address_or_a_short_password_is_refused_with_its_reason(client, email, password, status, code):
    response = register(client, email=email, password=password)
    assert (response.status_code, response.json()["code"]) == (status, code)
    assert accounts.count() == 0 and "set-cookie" not in response.headers


def test_an_address_already_used_is_refused(client):
    register(client)
    again = register(TestClient(main.app), email="INES@example.com")
    assert (again.status_code, again.json()["code"]) == (409, "email_taken")
    assert accounts.count() == 1


# ─── Signing in and out ──────────────────────────────────

def test_sign_in_says_the_same_for_an_unknown_address_and_a_wrong_password(client):
    register(client)
    fresh = TestClient(main.app)
    unknown = fresh.post("/auth/login", json={"email": "nobody@example.com", "password": PASSWORD})
    wrong = fresh.post("/auth/login", json={"email": "ines@example.com", "password": "wrong horse battery"})
    assert unknown.status_code == wrong.status_code == 401
    assert unknown.json() == wrong.json() == {"detail": "Wrong email or password.", "code": "wrong_credentials"}
    assert fresh.get("/auth/me").status_code == 401

    right = fresh.post("/auth/login", json={"email": " Ines@Example.com", "password": PASSWORD})
    assert right.status_code == 200 and fresh.get("/auth/me").json()["computer_owner"] is True


def test_too_many_wrong_passwords_wait_a_few_minutes(client):
    register(client)
    for _ in range(accounts.MAX_FAILURES):
        client.post("/auth/login", json={"email": "ines@example.com", "password": "wrong horse battery"})
    blocked = client.post("/auth/login", json={"email": "ines@example.com", "password": PASSWORD})
    assert (blocked.status_code, blocked.json()["code"]) == (429, "too_many_attempts")


def test_the_database_keeps_only_a_fingerprint_of_the_session(client):
    register(client)
    token = client.cookies.get(accounts_routes.SESSION_COOKIE)
    with closing(accounts._connect()) as conn:
        stored = [row[0] for row in conn.execute("SELECT token_hash FROM sessions")]
    assert token and token not in stored and len(stored) == 1


def test_signing_out_ends_the_session_for_good(client):
    register(client)
    token = client.cookies.get(accounts_routes.SESSION_COOKIE)
    assert client.post("/auth/logout").json() == {"signed_out": True}
    assert client.get("/auth/me").status_code == 401
    replay = TestClient(main.app, cookies={accounts_routes.SESSION_COOKIE: token})
    assert replay.get("/auth/me").status_code == 401 and replay.get("/threads").status_code == 401


def test_without_a_session_the_data_routes_answer_401_and_health_only_its_status(client):
    for path in ("/files", "/threads", "/settings", "/skills", "/sources", "/imports", "/accounts"):
        assert client.get(path).status_code == 401, path
    assert client.post("/chat", json={"message": "bonjour"}).status_code == 401
    assert client.get("/health").json() == {"status": "ok", "sync": None, "indexed_files": None, "drive": None,
                                            "llm": None, "signed_in": False}


def test_every_data_route_needs_a_session():
    """No route but sign-in and /health can be reached without an account (a new route included)."""
    from fastapi.routing import APIRoute
    anonymous = TestClient(main.app)
    open_routes = []
    for route in main.app.routes:
        if not isinstance(route, APIRoute) or route.path.startswith(accounts_routes.PUBLIC_PATHS):
            continue
        path = route.path
        for name in route.param_convertors:
            path = path.replace("{" + name + "}", "x")
        for method in route.methods:
            if anonymous.request(method, path).status_code != 401:
                open_routes.append(f"{method} {route.path}")
    assert open_routes == []


def test_reading_data_outside_any_account_fails_when_the_server_is_strict():
    from src.generation import conversation_store
    workspace.set_strict(True)
    with pytest.raises(workspace.NoWorkspace):
        conversation_store.list_threads()
    with workspace.using(workspace.LOCAL):
        assert conversation_store.list_threads() == []


# ─── Google ──────────────────────────────────────────────

@pytest.fixture
def google(monkeypatch):
    monkeypatch.setattr(config, "GOOGLE_OAUTH_CLIENT_ID", "client-id.apps.googleusercontent.com")
    monkeypatch.setattr(config, "GOOGLE_OAUTH_CLIENT_SECRET", "secret")
    monkeypatch.setattr(config, "FRONTEND_URL", "http://localhost:3000")
    who = {"sub": "g-123", "email": "ines@example.com", "email_verified": True, "name": "Inès"}
    seen = {}

    def identity(code, redirect_uri):
        seen.update(code=code, redirect_uri=redirect_uri)
        return dict(who)
    monkeypatch.setattr(accounts_routes, "_google_identity", identity)
    return who, seen


def _through_google(client):
    start = client.get("/auth/google/start", follow_redirects=False)
    assert start.status_code == 303
    query = parse_qs(urlparse(start.headers["location"]).query)
    return query, client.get("/auth/google/callback", params={"code": "c0de", "state": query["state"][0]},
                             follow_redirects=False)


def test_without_its_oauth_client_google_is_not_offered(client):
    assert client.get("/auth/methods").json()["google"] is False
    assert client.get("/auth/google/start", follow_redirects=False).status_code == 404


def test_google_asks_only_for_the_address_and_signs_in(client, google):
    assert client.get("/auth/methods").json()["google"] is True
    query, back = _through_google(client)
    assert query["scope"] == ["openid email profile"] and query["client_id"] == ["client-id.apps.googleusercontent.com"]
    assert query["redirect_uri"][0].endswith("/auth/google/callback")
    assert back.status_code == 303 and back.headers["location"] == "http://localhost:3000/"
    assert client.get("/auth/me").json() == {"email": "ines@example.com", "name": "Inès", "password": False,
                                             "google": True, "computer_owner": True,
                                             "email_verified": True, "photo": False}
    assert google[1]["code"] == "c0de"


def test_a_password_account_with_the_same_verified_address_is_linked_to_google(client, google):
    register(client)
    _, back = _through_google(TestClient(main.app))
    assert back.headers["location"] == "http://localhost:3000/"
    assert accounts.count() == 1 and _users()[0]["google"] is True
    password_only = client.post("/auth/login", json={"email": "ines@example.com", "password": PASSWORD})
    assert password_only.status_code == 200                       # the password still works


def test_a_google_account_without_password_is_told_to_use_google(client, google):
    _through_google(client)
    response = TestClient(main.app).post("/auth/login", json={"email": "ines@example.com", "password": PASSWORD})
    assert (response.status_code, response.json()["code"]) == (401, "google_account")


def test_a_forged_or_cancelled_return_from_google_signs_no_one_in(client, google):
    client.get("/auth/google/start", follow_redirects=False)
    forged = client.get("/auth/google/callback", params={"code": "c0de", "state": "not-mine"}, follow_redirects=False)
    assert forged.headers["location"].endswith("#signin=google_failed")
    cancelled = client.get("/auth/google/callback", params={"error": "access_denied"}, follow_redirects=False)
    assert cancelled.headers["location"].endswith("#signin=google_cancelled")
    assert accounts.count() == 0 and client.get("/auth/me").status_code == 401


def test_behind_the_proxy_of_the_docker_image_google_comes_back_through_api(client, google):
    proxy = {"host": "localhost:8080", "x-forwarded-prefix": "/api"}
    start = client.get("/auth/google/start", headers=proxy, follow_redirects=False)
    query = parse_qs(urlparse(start.headers["location"]).query)
    assert query["redirect_uri"] == ["http://localhost:8080/api/auth/google/callback"]
    assert "path=/api/auth/google" in start.headers["set-cookie"].lower()
    state = query["state"][0]
    client.cookies.clear()
    back = client.get("/auth/google/callback", params={"code": "c0de", "state": state}, headers=proxy,
                      cookies={accounts_routes.STATE_COOKIE: state}, follow_redirects=False)
    assert back.headers["location"] == "http://localhost:3000/"
    assert google[1]["redirect_uri"] == "http://localhost:8080/api/auth/google/callback"


@pytest.mark.parametrize("prefix", ["api", "/api?x=1", "//evil.example", "/a b"])
def test_a_prefix_that_is_not_a_plain_path_is_ignored(client, google, prefix):
    start = client.get("/auth/google/start", headers={"x-forwarded-prefix": prefix}, follow_redirects=False)
    assert parse_qs(urlparse(start.headers["location"]).query)["redirect_uri"] == [
        "http://testserver/auth/google/callback"]


def _users() -> list[dict]:
    with closing(accounts._connect()) as conn:
        ids = [row[0] for row in conn.execute("SELECT id FROM users ORDER BY created_at")]
    return [accounts.get(i) for i in ids]
