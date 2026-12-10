"""E-mails of the accounts: checking the address, a forgotten password."""
import re
import time
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from backend import accounts_routes, main
from src import accounts, config, mailer

pytestmark = pytest.mark.real_sessions

PASSWORD = "correct horse battery"


@pytest.fixture
def outbox(monkeypatch):
    """E-mails "sent": (to, subject, body); the reset e-mail is sent at once instead of in a thread."""
    sent = []
    monkeypatch.setattr(mailer, "configured", lambda: True)
    monkeypatch.setattr(mailer, "send", lambda to, subject, body: sent.append((to, subject, body)))

    class Now:
        def __init__(self, target, **_):
            self.target = target

        def start(self):
            self.target()
    monkeypatch.setattr(accounts_routes.threading, "Thread", Now)
    return sent


def link_token(mail, kind):
    return re.search(rf"#{kind}=(\S+)", mail[2]).group(1)


def signed_in(email="ines@example.com", name=None):
    client = TestClient(main.app)
    assert client.post("/auth/register", json={"email": email, "password": PASSWORD, "name": name}).status_code == 201
    return client


def test_the_address_is_confirmed_by_the_link_of_an_email_in_the_language_of_the_interface(outbox):
    client = signed_in(name="Inès")
    assert client.get("/auth/me").json()["email_verified"] is False
    assert client.post("/auth/verify/send", json={"lang": "fr"}).json() == {"sent": True}
    to, subject, body = outbox[0]
    assert to == "ines@example.com" and subject == "Confirmez votre adresse pour OStudy"
    assert "Bonjour Inès" in body and f"{config.FRONTEND_URL}/#verify=" in body

    token = link_token(outbox[0], "verify")
    assert TestClient(main.app).post("/auth/verify", json={"token": token}).json()["email_verified"] is True
    assert client.get("/auth/me").json()["email_verified"] is True
    assert client.post("/auth/verify", json={"token": token}).json()["code"] == "bad_link"     # used once
    assert client.post("/auth/verify/send", json={}).json()["code"] == "already_verified"


def test_only_the_last_link_works_and_a_link_ends(outbox):
    client = signed_in()
    client.post("/auth/verify/send", json={})
    client.post("/auth/verify/send", json={})
    first, last = link_token(outbox[0], "verify"), link_token(outbox[1], "verify")
    assert client.post("/auth/verify", json={"token": first}).status_code == 400
    with closing(accounts._connect()) as conn, conn:
        conn.execute("UPDATE email_tokens SET expires_at = ?", (time.time() - 1,))
    assert client.post("/auth/verify", json={"token": last}).status_code == 400


def test_a_few_emails_at_most_then_wait(outbox):
    client = signed_in()
    for _ in range(accounts.MAX_MAILS):
        assert client.post("/auth/verify/send", json={}).status_code == 200
    refused = client.post("/auth/verify/send", json={})
    assert refused.status_code == 429 and len(outbox) == accounts.MAX_MAILS


def test_without_smtp_the_buttons_say_it_is_not_set_up():
    client = signed_in()
    assert client.get("/auth/methods").json()["mail"] is False
    for path, body in (("/auth/verify/send", {}), ("/auth/reset/request", {"email": "ines@example.com"})):
        response = client.post(path, json=body)
        assert response.status_code == 503 and response.json()["code"] == "mail_off"


def test_a_forgotten_password_is_reset_from_the_link_and_every_session_ends(outbox):
    laptop = signed_in()
    unknown = TestClient(main.app).post("/auth/reset/request", json={"email": "nobody@example.com", "lang": "es"})
    asked = TestClient(main.app).post("/auth/reset/request", json={"email": "Ines@Example.com", "lang": "es"})
    assert unknown.json() == asked.json() == {"sent": True}           # the same answer: no address is revealed
    assert [m[0] for m in outbox] == ["ines@example.com"]
    assert outbox[0][1] == "Elige una nueva contraseña de OStudy"

    phone = TestClient(main.app)
    token = link_token(outbox[0], "reset")
    assert phone.post("/auth/reset", json={"token": token, "password": "short"}).json()["code"] == "weak_password"
    done = phone.post("/auth/reset", json={"token": token, "password": "a brand new secret"})
    assert done.status_code == 200 and done.json()["email_verified"] is True
    assert phone.get("/auth/me").status_code == 200                   # signed in by the reset
    assert laptop.get("/auth/me").status_code == 401                  # every other session ended
    assert phone.post("/auth/reset", json={"token": token, "password": "another new secret"}).status_code == 400


def test_a_link_for_an_address_since_changed_does_not_work(outbox):
    client = signed_in()
    client.post("/auth/verify/send", json={})
    with closing(accounts._connect()) as conn, conn:
        conn.execute("UPDATE users SET email = 'other@example.com'")
    accounts.reset_caches()
    assert client.post("/auth/verify", json={"token": link_token(outbox[0], "verify")}).status_code == 400


class FakeSMTP:
    instances = []

    def __init__(self, host, port, timeout=None, **_):
        self.host, self.port, self.calls = host, port, []
        FakeSMTP.instances.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self, context=None):
        self.calls.append("starttls")

    def login(self, user, password):
        if password != "app-password":
            raise mailer.smtplib.SMTPAuthenticationError(535, b"bad")
        self.calls.append("login")

    def send_message(self, message):
        self.calls.append(("send", message["To"], message["Subject"], message["From"]))


@pytest.fixture
def smtp(monkeypatch):
    FakeSMTP.instances.clear()
    monkeypatch.setattr(mailer.smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(config, "MAIL_API", None)
    monkeypatch.setattr(config, "SMTP_HOST", "smtp.gmail.com")
    monkeypatch.setattr(config, "SMTP_PORT", 587)
    monkeypatch.setattr(config, "SMTP_USER", "sender@example.com")
    monkeypatch.setattr(config, "SMTP_PASSWORD", "app-password")
    monkeypatch.setattr(config, "MAIL_FROM", "sender@example.com")
    return FakeSMTP.instances


def test_smtp_starts_tls_then_signs_in_then_sends(smtp):
    mailer.send("ines@example.com", "Subject", "Body")
    assert smtp[0].host == "smtp.gmail.com" and smtp[0].port == 587
    assert smtp[0].calls == ["starttls", "login", ("send", "ines@example.com", "Subject", "OStudy <sender@example.com>")]


def test_a_wrong_app_password_says_what_to_check(smtp, monkeypatch):
    monkeypatch.setattr(config, "SMTP_PASSWORD", "wrong")
    with pytest.raises(mailer.MailError, match="SMTP_PASSWORD"):
        mailer.send("ines@example.com", "Subject", "Body")


def test_every_language_has_both_emails():
    for kind in ("verify", "reset"):
        for lang in ("en", "fr", "es", "ar", "de"):
            subject, body = mailer.compose(kind, lang, "a@example.com", None, "LINK")
            assert subject and "LINK" in body and "a@example.com" in body and "{" not in body


class _Reply:
    def __init__(self, status):
        self.status_code = status


@pytest.fixture
def api_mail(monkeypatch):
    """A sending service's web API; the calls are kept instead of being sent."""
    sent = []
    monkeypatch.setattr(config, "SMTP_HOST", None)
    monkeypatch.setattr(config, "MAIL_API_KEY", "service-key")
    monkeypatch.setattr(config, "MAIL_FROM", "hello@ostudy.example")

    def post(url, json, headers, timeout):
        sent.append({"url": url, "json": json, "headers": headers})
        return _Reply(201)
    monkeypatch.setattr(mailer.requests, "post", post)
    return sent


@pytest.mark.parametrize("service, url, key_header, text_field", [
    ("brevo", "https://api.brevo.com/v3/smtp/email", "api-key", "textContent"),
    ("resend", "https://api.resend.com/emails", "Authorization", "text"),
])
def test_a_sending_service_takes_the_place_of_smtp(api_mail, monkeypatch, service, url, key_header, text_field):
    monkeypatch.setattr(config, "MAIL_API", service)
    assert mailer.configured()
    mailer.send("ines@example.com", "Confirm", "Open the link:\nhttps://x/#verify=abc")
    call = api_mail[-1]
    assert call["url"] == url and "service-key" in call["headers"][key_header]
    assert call["json"][text_field].endswith("#verify=abc")
    assert "ines@example.com" in str(call["json"]["to"]) and "hello@ostudy.example" in str(call["json"])


def test_a_refused_key_or_sender_says_what_to_check(api_mail, monkeypatch):
    monkeypatch.setattr(config, "MAIL_API", "resend")
    monkeypatch.setattr(mailer.requests, "post", lambda *a, **k: _Reply(403))
    with pytest.raises(mailer.MailError, match="MAIL_API_KEY.*MAIL_FROM"):
        mailer.send("ines@example.com", "Confirm", "body")
    monkeypatch.setattr(mailer.requests, "post", lambda *a, **k: _Reply(500))
    with pytest.raises(mailer.MailError, match="Try again"):
        mailer.send("ines@example.com", "Confirm", "body")


def test_a_service_without_its_key_is_not_set_up(monkeypatch):
    monkeypatch.setattr(config, "MAIL_API", "brevo")
    monkeypatch.setattr(config, "MAIL_API_KEY", None)
    assert not mailer.configured()
