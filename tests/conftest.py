import json
import re
import os
import tempfile
from types import SimpleNamespace

# Before any import of src.*: llm_chain creates (and migrates) the conversations
# database at import time; the tests must never touch the real one.
os.environ["CONVERSATIONS_DB"] = os.path.join(tempfile.mkdtemp(prefix="ostudy_tests_"), "conversations.db")
os.environ["ACCOUNTS_DB"] = os.path.join(tempfile.mkdtemp(prefix="ostudy_tests_"), "accounts.db")

import pytest  # noqa: E402

from src.ingestion import file_registry  # noqa: E402


# The account API tests run as (the computer's owner: workspace "local")
COMPUTER_OWNER = {"id": "test-owner", "email": "student@example.com", "name": None, "workspace": "local",
                  "password": True, "google": False, "computer_owner": True, "created_at": 0}


@pytest.fixture(autouse=True)
def isolated_accounts(tmp_path, monkeypatch):
    """Accounts, sessions and other accounts' folders in tmp_path; sync states forgotten."""
    from src import accounts, workspace
    from src.ingestion import sync_manager
    monkeypatch.setattr(accounts, "DB_PATH", tmp_path / "accounts.db")
    monkeypatch.setattr(workspace, "USERS_DIR", tmp_path / "users")
    accounts.reset_caches()
    sync_manager._states.clear()
    yield
    workspace.set_strict(False)


@pytest.fixture(autouse=True)
def signed_in_as_computer_owner(request):
    """
    API tests call the routes as the computer's owner, without a session.
    Tests of sign-in and isolation mark themselves `real_sessions` and go through the cookie.
    """
    import sys
    main = sys.modules.get("backend.main")
    if main is None or request.node.get_closest_marker("real_sessions"):
        yield
        return
    from fastapi import Request
    from backend import accounts_routes
    from src import workspace

    async def as_owner(req: Request):
        req.state.user = COMPUTER_OWNER
        workspace.bind(workspace.LOCAL)

    main.app.dependency_overrides[accounts_routes.bind_account] = as_owner
    yield
    main.app.dependency_overrides.pop(accounts_routes.bind_account, None)


@pytest.fixture(autouse=True)
def isolated_conversations(tmp_path, monkeypatch):
    """No test writes to the real database data/conversations.db."""
    from src.generation import conversation_store
    monkeypatch.setattr(conversation_store, "DB_PATH", tmp_path / "conversations.db")
    conversation_store.init_db()


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path, monkeypatch):
    """No test reads or writes the real settings (API keys) nor the real encryption key."""
    from src import settings_store
    monkeypatch.setattr(settings_store, "DB_PATH", tmp_path / "settings.db")
    monkeypatch.setattr(settings_store, "KEY_PATH", tmp_path / "secret.key")


@pytest.fixture(autouse=True)
def isolated_google_accounts(tmp_path, monkeypatch):
    """The tokens and addresses of the other Google accounts: never the real credentials/ folder."""
    from src.ingestion import gdrive_loader, google_accounts
    monkeypatch.setattr(gdrive_loader, "TOKENS_DIR", tmp_path / "tokens")
    monkeypatch.setattr(google_accounts, "_main_email_tried", {"local"})


@pytest.fixture(autouse=True)
def isolated_file_registry(tmp_path, monkeypatch):
    """No test writes to the real registry data/file_registry.db."""
    monkeypatch.setattr(file_registry, "DB_PATH", tmp_path / "file_registry.db")


@pytest.fixture(autouse=True)
def isolated_learner(tmp_path, monkeypatch):
    """No test reads or writes the real data/learner.db (what OStudy knows about the student)."""
    from src import learner_store
    monkeypatch.setattr(learner_store, "DB_PATH", tmp_path / "learner.db")


@pytest.fixture(autouse=True)
def isolated_digests(tmp_path, monkeypatch):
    """No test writes to the real course notes data/digests.db."""
    from src.generation import digest_store
    monkeypatch.setattr(digest_store, "DB_PATH", tmp_path / "digests.db")


@pytest.fixture(autouse=True)
def isolated_imports(tmp_path, monkeypatch):
    """Empty import queue and temporary Drive cache: no test writes to data/drive_cache."""
    from src.ingestion import import_queue, sync_manager

    monkeypatch.setattr(sync_manager, "DRIVE_CACHE_DIR", str(tmp_path / "drive_cache"))
    import_queue.reset()
    yield
    import_queue.wait_idle(5)
    import_queue.reset()


class FakeLLM:
    """
    Fake LLM provider, plugged under the common client (src/llm/client.py):
    records each request and returns the planned answers, in order (the last one
    repeats). An answer can be a text, a dict (sent as JSON) or an exception
    (raised).
    """

    def __init__(self):
        self.requests: list[dict] = []
        self.replies: list = ["ok"]
        self.provider_replies: dict[str, object] = {}   # fixed answer of a provider (fallback)
        self.headers: dict[str, str] = {}               # headers returned (quotas)
        self.finish_reason = "stop"                     # "length": cut at its cap

    def reply(self, *replies):
        self.replies = list(replies)
        return self

    def reply_for(self, provider: str, reply):
        self.provider_replies[provider] = reply
        return self

    @property
    def prompts(self) -> list[str]:
        return [r["messages"][-1]["content"] for r in self.requests]

    def _answer(self, provider: str, kwargs: dict):
        self.requests.append({"provider": provider, **kwargs})
        reply = self.provider_replies.get(provider, self.replies[min(len(self.requests), len(self.replies)) - 1])
        if isinstance(reply, Exception):
            raise reply
        broken = None
        if isinstance(reply, tuple):          # (text written, error): the provider stops while writing
            reply, broken = reply
            if not kwargs.get("stream"):
                raise broken
        content = reply if isinstance(reply, str) else json.dumps(reply)
        usage = SimpleNamespace(prompt_tokens=10, completion_tokens=5, total_tokens=15,
                                completion_tokens_details=SimpleNamespace(reasoning_tokens=2))
        return SimpleNamespace(usage=usage, broken=broken,
                               choices=[SimpleNamespace(message=SimpleNamespace(content=content),
                                                        finish_reason=self.finish_reason)])

    @staticmethod
    async def _stream(response):
        """The answer as a provider streams it: one piece per word, then the usage alone."""
        content = response.choices[0].message.content
        for piece in re.findall(r"\S+\s*|\s+", content):
            delta = SimpleNamespace(content=piece)
            yield SimpleNamespace(usage=None, choices=[SimpleNamespace(delta=delta)])
        if getattr(response, "broken", None):
            raise response.broken
        yield SimpleNamespace(usage=None, choices=[SimpleNamespace(delta=SimpleNamespace(content=None),
                                                                   finish_reason=response.choices[0].finish_reason)])
        yield SimpleNamespace(usage=response.usage, choices=[])

    def client_for(self, provider: str, asynchronous: bool, api_key=None):
        fake = self

        def raw(kwargs):
            response = fake._answer(provider, kwargs)
            if kwargs.get("stream"):
                return SimpleNamespace(headers=dict(fake.headers), parse=lambda: fake._stream(response))
            return SimpleNamespace(headers=dict(fake.headers), parse=lambda: response)

        class Raw:
            if asynchronous:
                async def create(self, **kwargs):
                    return raw(kwargs)
            else:
                def create(self, **kwargs):
                    return raw(kwargs)

        class Completions:
            with_raw_response = Raw()

            if asynchronous:
                async def create(self, **kwargs):
                    return fake._answer(provider, kwargs)
            else:
                def create(self, **kwargs):
                    return fake._answer(provider, kwargs)

        class Client:
            chat = SimpleNamespace(completions=Completions())

            def with_options(self, **options):
                return self

        return Client()


@pytest.fixture(autouse=True)
def quizzes_not_read_again(monkeypatch):
    """A quiz is one call: a test sets VERIFY_QUIZ when it needs the second reading."""
    from src.generation import study
    monkeypatch.setattr(study, "VERIFY_QUIZ", False)


@pytest.fixture(autouse=True)
def no_observer(monkeypatch):
    """No note on the student is asked to a model after an answer: a test sets ENABLED when it needs one."""
    from src import observer
    monkeypatch.setattr(observer, "ENABLED", False)


@pytest.fixture(autouse=True)
def notions_from_headings(monkeypatch):
    """Indexing calls no model for the notions of a document: a test sets WITH_MODEL when it needs one."""
    from src import notions
    monkeypatch.setattr(notions, "WITH_MODEL", False)


@pytest.fixture(autouse=True)
def documents_language_unknown(monkeypatch):
    """The language of the documents is never read from a real index: a test sets it when it needs one."""
    from src.retrieval import query_processor
    monkeypatch.setattr(query_processor, "documents_language", lambda: None)


@pytest.fixture(autouse=True)
def no_real_llm(monkeypatch):
    """No test calls a real provider: it has to go through fake_llm."""
    from src.llm import client

    def refuse(provider, asynchronous, api_key=None):
        raise RuntimeError(f"a test tried to call the real {provider} API; use the fake_llm fixture")

    monkeypatch.setattr(client, "_make_client", refuse)
    monkeypatch.setattr(client, "_exhausted", {})
    monkeypatch.setattr(client, "_paused", {})
    monkeypatch.setattr(client, "_fallback_enabled", True)
    client.reset_clients()
    yield
    client.reset_clients()


class FakeOCR:
    """OCR engine for tests: each page read returns the next reply (a list of (text, confidence)), else nothing."""

    def __init__(self):
        self.replies = []
        self.calls = 0

    def read(self, image):
        self.calls += 1
        return self.replies.pop(0) if self.replies else []


@pytest.fixture(autouse=True)
def no_real_ocr(monkeypatch):
    """No test loads the real OCR models: pages without text are "read" by FakeOCR (nothing by default)."""
    from src.ingestion import ocr
    fake = FakeOCR()
    monkeypatch.setattr(ocr, "_engine", fake.read)
    return fake


@pytest.fixture
def fake_ocr(no_real_ocr):
    return no_real_ocr


@pytest.fixture
def fake_llm(monkeypatch):
    from src.llm import client
    fake = FakeLLM()
    monkeypatch.setattr(client, "_make_client", fake.client_for)
    client.reset_clients()
    return fake


@pytest.fixture(autouse=True)
def no_injection_classifier(monkeypatch):
    """No test calls the injection classifier (Groq) at ingestion."""
    from src.generation import injection_guard
    monkeypatch.setattr(injection_guard, "INJECTION_CLASSIFIER", False)


def make_chunk(uid: str, text: str = "texte", **meta) -> dict:
    """Chunk in the format produced by qdrant_store.hybrid_search()."""
    metadata = {
        "chunk_uid": uid,
        "source": meta.pop("source", "cours.pdf"),
        "page": meta.pop("page", 1),
        **meta,
    }
    return {"text": text, "metadata": metadata}
