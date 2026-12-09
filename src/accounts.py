"""
src/accounts.py

Accounts and sign-in sessions (data/accounts.db).

  - A password is kept as a salted scrypt hash (hashlib, no extra library)
    and compared in constant time; it is never logged nor returned.
  - A session is a random token held by the browser in an HttpOnly cookie;
    the database keeps only its SHA-256, so a copy of the database signs no
    one in. A session not used for SESSION_DAYS days ends.
  - "Continue with Google": the account is found by its Google id, else by
    its verified address (an account made with a password is then linked to
    Google), else created.
  - Each account has a workspace (src/workspace.py). The first account made
    on a server takes "local": the documents, conversations and settings that
    existed before accounts become its own, nothing is moved.
"""
from __future__ import annotations

import hashlib
import hmac
import re
import secrets
import sqlite3
import threading
import time
import uuid
from collections import defaultdict, deque
from contextlib import closing
from typing import Optional

from src import config, workspace

DB_PATH = config.ACCOUNTS_DB

MIN_PASSWORD = 8
MAX_PASSWORD = 200
_EMAIL = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")
# scrypt: 16 MB of memory per hash (n * r * 128), a few tens of ms
_N, _R, _P = 2 ** 14, 8, 1

# Sign-in attempts: at most MAX_FAILURES wrong passwords per address in FAILURE_WINDOW_S
MAX_FAILURES = 10
FAILURE_WINDOW_S = 15 * 60
_failures: dict = defaultdict(deque)
_failures_lock = threading.Lock()

# Session lookups are asked on every request: kept a few seconds in memory
_SESSION_CACHE_S = 30
_session_cache: dict = {}
_cache_lock = threading.Lock()
_create_lock = threading.Lock()


class AccountError(ValueError):
    """A refusal the person can act on; `code` lets the interface choose its sentence."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""CREATE TABLE IF NOT EXISTS users (
        id TEXT PRIMARY KEY, email TEXT NOT NULL UNIQUE, name TEXT, password TEXT, google_sub TEXT UNIQUE,
        workspace TEXT NOT NULL UNIQUE, created_at REAL NOT NULL)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS sessions (
        token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL, created_at REAL NOT NULL, expires_at REAL NOT NULL)""")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id)")
    return conn


# ─── Passwords ───────────────────────────────────────────

def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    return f"scrypt${_N}${_R}${_P}${salt.hex()}${digest.hex()}"


def check_password(password: str, stored: Optional[str]) -> bool:
    if not stored:
        return False
    try:
        kind, n, r, p, salt, digest = stored.split("$")
        if kind != "scrypt":
            return False
        computed = hashlib.scrypt(password.encode("utf-8"), salt=bytes.fromhex(salt), n=int(n), r=int(r),
                                  p=int(p), dklen=len(digest) // 2)
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(computed.hex(), digest)


def _check_new_password(password: str) -> None:
    if len(password or "") < MIN_PASSWORD:
        raise AccountError("weak_password", f"The password needs at least {MIN_PASSWORD} characters.")
    if len(password) > MAX_PASSWORD:
        raise AccountError("weak_password", f"The password can have at most {MAX_PASSWORD} characters.")


def normalize_email(email: str) -> str:
    address = (email or "").strip().lower()
    if not _EMAIL.match(address) or len(address) > 254:
        raise AccountError("invalid_email", "This email address is not valid.")
    return address


# ─── Accounts ────────────────────────────────────────────

_FIELDS = "id, email, name, password, google_sub, workspace, created_at"


def _public(row) -> Optional[dict]:
    if row is None:
        return None
    user_id, email, name, password, google_sub, ws, created_at = row
    return {"id": user_id, "email": email, "name": name, "workspace": ws,
            "password": password is not None, "google": google_sub is not None,
            "computer_owner": ws == workspace.LOCAL, "created_at": created_at}


def count() -> int:
    with closing(_connect()) as conn:
        return conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]


def get(user_id: str) -> Optional[dict]:
    with closing(_connect()) as conn:
        return _public(conn.execute(f"SELECT {_FIELDS} FROM users WHERE id = ?", (user_id,)).fetchone())


def _insert(conn, email: str, name: Optional[str], password: Optional[str], google_sub: Optional[str]) -> dict:
    """With _create_lock held: the first account takes the local workspace."""
    taken_local = conn.execute("SELECT 1 FROM users WHERE workspace = ?", (workspace.LOCAL,)).fetchone()
    ws = uuid.uuid4().hex[:20] if taken_local else workspace.LOCAL
    user_id = uuid.uuid4().hex
    conn.execute("INSERT INTO users (id, email, name, password, google_sub, workspace, created_at) "
                 "VALUES (?, ?, ?, ?, ?, ?, ?)", (user_id, email, name, password, google_sub, ws, time.time()))
    return _public(conn.execute(f"SELECT {_FIELDS} FROM users WHERE id = ?", (user_id,)).fetchone())


def create_account(email: str, password: str, name: Optional[str] = None) -> dict:
    address = normalize_email(email)
    _check_new_password(password)
    hashed = hash_password(password)
    name = (name or "").strip()[:80] or None
    with _create_lock, closing(_connect()) as conn, conn:
        if conn.execute("SELECT 1 FROM users WHERE email = ?", (address,)).fetchone():
            raise AccountError("email_taken", "An account already uses this address. Sign in instead.")
        return _insert(conn, address, name, hashed, None)


def _too_many(address: str) -> bool:
    now = time.time()
    with _failures_lock:
        attempts = _failures[address]
        while attempts and attempts[0] < now - FAILURE_WINDOW_S:
            attempts.popleft()
        return len(attempts) >= MAX_FAILURES


def _failed(address: str) -> None:
    with _failures_lock:
        _failures[address].append(time.time())


def authenticate(email: str, password: str) -> dict:
    """The account for this address and password; one refusal for both a wrong address and a wrong password."""
    wrong = AccountError("wrong_credentials", "Wrong email or password.")
    try:
        address = normalize_email(email)
    except AccountError:
        raise wrong from None
    if _too_many(address):
        raise AccountError("too_many_attempts", "Too many attempts. Wait a few minutes, then try again.")
    with closing(_connect()) as conn:
        row = conn.execute(f"SELECT {_FIELDS} FROM users WHERE email = ?", (address,)).fetchone()
    if row is not None and row[3] is None and row[4] is not None:
        raise AccountError("google_account", "This account signs in with Google.")
    if row is None or not check_password(password or "", row[3]):
        if row is None:
            check_password(password or "", hash_password("x" * MIN_PASSWORD))   # same time, known address or not
        _failed(address)
        raise wrong
    return _public(row)


def google_account(sub: str, email: str, email_verified: bool, name: Optional[str] = None) -> dict:
    """The account of a Google sign-in (found by Google id, else by verified address, else created)."""
    if not sub:
        raise AccountError("google_failed", "Google did not say who signed in.")
    address = normalize_email(email)
    with _create_lock, closing(_connect()) as conn, conn:
        row = conn.execute(f"SELECT {_FIELDS} FROM users WHERE google_sub = ?", (sub,)).fetchone()
        if row is not None:
            return _public(row)
        row = conn.execute(f"SELECT {_FIELDS} FROM users WHERE email = ?", (address,)).fetchone()
        if row is not None:
            if not email_verified:
                raise AccountError("email_taken", "An account already uses this address. Sign in with its password.")
            conn.execute("UPDATE users SET google_sub = ? WHERE id = ?", (sub, row[0]))
            return _public(conn.execute(f"SELECT {_FIELDS} FROM users WHERE id = ?", (row[0],)).fetchone())
        return _insert(conn, address, (name or "").strip()[:80] or None, None, sub)


# ─── Sessions ────────────────────────────────────────────

def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_session(user_id: str) -> str:
    token = secrets.token_urlsafe(32)
    now = time.time()
    with closing(_connect()) as conn, conn:
        conn.execute("INSERT INTO sessions (token_hash, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
                     (_token_hash(token), user_id, now, now + config.SESSION_DAYS * 86400))
        conn.execute("DELETE FROM sessions WHERE expires_at < ?", (now,))
    return token


def session_user(token: Optional[str]) -> Optional[dict]:
    """The account of a session token, None if unknown or ended. A session in use lasts SESSION_DAYS more."""
    if not token or len(token) > 200:
        return None
    key = _token_hash(token)
    now = time.time()
    with _cache_lock:
        cached = _session_cache.get(key)
        if cached is not None and now - cached[1] < _SESSION_CACHE_S:
            return cached[0]
    with closing(_connect()) as conn, conn:
        row = conn.execute("SELECT user_id, expires_at FROM sessions WHERE token_hash = ?", (key,)).fetchone()
        if row is None or row[1] < now:
            user = None
        else:
            conn.execute("UPDATE sessions SET expires_at = ? WHERE token_hash = ?",
                         (now + config.SESSION_DAYS * 86400, key))
            user = _public(conn.execute(f"SELECT {_FIELDS} FROM users WHERE id = ?", (row[0],)).fetchone())
    with _cache_lock:
        _session_cache[key] = (user, now)
    return user


def end_session(token: Optional[str]) -> None:
    if not token:
        return
    key = _token_hash(token)
    with closing(_connect()) as conn, conn:
        conn.execute("DELETE FROM sessions WHERE token_hash = ?", (key,))
    with _cache_lock:
        _session_cache.pop(key, None)


def reset_caches() -> None:
    """Tests: forget the sessions and attempts kept in memory."""
    with _cache_lock:
        _session_cache.clear()
    with _failures_lock:
        _failures.clear()
