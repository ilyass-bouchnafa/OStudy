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
  - E-mail links (address check, forgotten password): a random token whose
    SHA-256 only is kept, used once, valid VERIFY_HOURS / RESET_HOURS; at most
    MAX_MAILS e-mails per address in MAIL_WINDOW_S.
  - From the settings: name and photo, password change (the other sessions
    end), the list of sessions and "sign out the others", deletion of the
    account with its workspace (not for the computer owner's).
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
from pathlib import Path
from typing import Optional

from src import config, workspace

DB_PATH = config.ACCOUNTS_DB
# data/avatars/ next to the database (tests move the database: the photos follow)
MAX_PHOTO_BYTES = 2 * 1024 * 1024
PHOTO_TYPES = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}
_PHOTO_MAGIC = {"png": (b"\x89PNG\r\n\x1a\n",), "jpg": (b"\xff\xd8\xff",), "webp": (b"RIFF",)}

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

# E-mails with a link
VERIFY_HOURS = 24
RESET_HOURS = 1
MAX_MAILS = 3
MAIL_WINDOW_S = 15 * 60
_mails: dict = defaultdict(deque)

# Session lookups are asked on every request: kept a few seconds in memory
_SESSION_CACHE_S = 30
_session_cache: dict = {}
_cache_lock = threading.Lock()
_create_lock = threading.Lock()


def _photos() -> Path:
    return DB_PATH.parent / "avatars"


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
    conn.execute("""CREATE TABLE IF NOT EXISTS email_tokens (
        token_hash TEXT PRIMARY KEY, user_id TEXT NOT NULL, kind TEXT NOT NULL, email TEXT NOT NULL,
        expires_at REAL NOT NULL)""")
    _add_columns(conn, "users", {"email_verified": "INTEGER NOT NULL DEFAULT 0", "photo": "TEXT"})
    _add_columns(conn, "sessions", {"agent": "TEXT", "last_used": "REAL"})
    return conn


def _add_columns(conn, table: str, columns: dict) -> None:
    """Databases made before these columns get them (nothing else changes)."""
    have = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
    for name, kind in columns.items():
        if name not in have:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")
    if table == "users" and "email_verified" not in have:
        conn.execute("UPDATE users SET email_verified = 1 WHERE google_sub IS NOT NULL")
        conn.commit()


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

_FIELDS = "id, email, name, password, google_sub, workspace, created_at, email_verified, photo"


def _public(row) -> Optional[dict]:
    if row is None:
        return None
    user_id, email, name, password, google_sub, ws, created_at, verified, photo = row
    return {"id": user_id, "email": email, "name": name, "workspace": ws,
            "password": password is not None, "google": google_sub is not None,
            "computer_owner": ws == workspace.LOCAL, "created_at": created_at,
            "email_verified": bool(verified), "photo": photo}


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
    conn.execute("INSERT INTO users (id, email, name, password, google_sub, workspace, created_at, email_verified) "
                 "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                 (user_id, email, name, password, google_sub, ws, time.time(), int(google_sub is not None)))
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
            conn.execute("UPDATE users SET google_sub = ?, email_verified = 1 WHERE id = ?", (sub, row[0]))
            return _public(conn.execute(f"SELECT {_FIELDS} FROM users WHERE id = ?", (row[0],)).fetchone())
        return _insert(conn, address, (name or "").strip()[:80] or None, None, sub)


# ─── Sessions ────────────────────────────────────────────

def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def new_session(user_id: str, agent: Optional[str] = None) -> str:
    """A session token; `agent`: the browser's User-Agent, to name the device in the list of sessions."""
    token = secrets.token_urlsafe(32)
    now = time.time()
    with closing(_connect()) as conn, conn:
        conn.execute("INSERT INTO sessions (token_hash, user_id, created_at, expires_at, agent, last_used) "
                     "VALUES (?, ?, ?, ?, ?, ?)",
                     (_token_hash(token), user_id, now, now + config.SESSION_DAYS * 86400, (agent or "")[:300], now))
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
            conn.execute("UPDATE sessions SET expires_at = ?, last_used = ? WHERE token_hash = ?",
                         (now + config.SESSION_DAYS * 86400, now, key))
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


def _forget_sessions() -> None:
    """An account changed or sessions ended: the next request reads the database again."""
    with _cache_lock:
        _session_cache.clear()


def device(agent: Optional[str]) -> str:
    """ "Firefox on Windows" from a User-Agent (enough to recognize one's own devices)."""
    agent = agent or ""
    browser = next((name for key, name in (("Edg/", "Edge"), ("OPR/", "Opera"), ("Firefox/", "Firefox"),
                                           ("Chrome/", "Chrome"), ("Safari/", "Safari")) if key in agent), None)
    system = next((name for key, name in (("Windows", "Windows"), ("Android", "Android"), ("iPhone", "iPhone"),
                                          ("iPad", "iPad"), ("Mac OS", "macOS"), ("Linux", "Linux")) if key in agent), None)
    if browser and system:
        return f"{browser} on {system}"
    return browser or system or "Unknown device"


def sessions(user_id: str, current_token: Optional[str]) -> list[dict]:
    """The account's open sessions, the most recently used first; `current`: the one asking."""
    current = _token_hash(current_token) if current_token else None
    with closing(_connect()) as conn:
        rows = conn.execute("SELECT token_hash, created_at, last_used, agent FROM sessions "
                            "WHERE user_id = ? AND expires_at >= ? ORDER BY COALESCE(last_used, created_at) DESC",
                            (user_id, time.time())).fetchall()
    return [{"id": key[:16], "device": device(agent), "created_at": created, "last_used": used or created,
             "current": key == current} for key, created, used, agent in rows]


def end_session_by_id(user_id: str, session_id: str) -> bool:
    """One session of the list ends (its id: the start of its hash)."""
    if not re.fullmatch(r"[0-9a-f]{16}", session_id or ""):
        return False
    with closing(_connect()) as conn, conn:
        done = conn.execute("DELETE FROM sessions WHERE user_id = ? AND substr(token_hash, 1, 16) = ?",
                            (user_id, session_id)).rowcount
    _forget_sessions()
    return done > 0


def end_other_sessions(user_id: str, current_token: Optional[str]) -> int:
    """Every session of the account but the one asking ends; how many."""
    keep = _token_hash(current_token) if current_token else ""
    with closing(_connect()) as conn, conn:
        done = conn.execute("DELETE FROM sessions WHERE user_id = ? AND token_hash != ?", (user_id, keep)).rowcount
    _forget_sessions()
    return done


# ─── Profile, password, deletion ─────────────────────────

def rename(user_id: str, name: Optional[str]) -> dict:
    name = (name or "").strip()[:80] or None
    with closing(_connect()) as conn, conn:
        conn.execute("UPDATE users SET name = ? WHERE id = ?", (name, user_id))
    _forget_sessions()
    return get(user_id)


def _photo_kind(data: bytes, content_type: str) -> str:
    kind = PHOTO_TYPES.get((content_type or "").lower())
    if kind is None:
        raise AccountError("bad_photo", "The photo must be a PNG, JPEG or WebP image.")
    if len(data) > MAX_PHOTO_BYTES:
        raise AccountError("bad_photo", "The photo can weigh at most 2 MB.")
    if not data.startswith(_PHOTO_MAGIC[kind]) or (kind == "webp" and data[8:12] != b"WEBP"):
        raise AccountError("bad_photo", "This file is not the image it claims to be.")
    return kind


def set_photo(user_id: str, data: Optional[bytes], content_type: str = "") -> dict:
    """The account's photo (None removes it); kept in data/avatars/, one file per account."""
    old = (get(user_id) or {}).get("photo")
    name = None
    if data is not None:
        kind = _photo_kind(data, content_type)
        name = f"{user_id}-{secrets.token_hex(4)}.{kind}"          # a new name: browsers do not show an old copy
        _photos().mkdir(parents=True, exist_ok=True)
        (_photos() / name).write_bytes(data)
    with closing(_connect()) as conn, conn:
        conn.execute("UPDATE users SET photo = ? WHERE id = ?", (name, user_id))
    if old and old != name:
        (_photos() / old).unlink(missing_ok=True)
    _forget_sessions()
    return get(user_id)


def photo_file(user_id: str):
    """(path, media type) of the account's photo, or None."""
    name = (get(user_id) or {}).get("photo")
    if not name or not (_photos() / name).is_file():
        return None
    kind = name.rsplit(".", 1)[-1]
    return _photos() / name, {"png": "image/png", "jpg": "image/jpeg", "webp": "image/webp"}[kind]


def change_password(user_id: str, current: Optional[str], new: str, current_token: Optional[str]) -> dict:
    """
    The current password is asked (an account that signs in only with Google
    sets one without it). The other sessions end: a stolen session does not
    outlive the change.
    """
    with closing(_connect()) as conn:
        row = conn.execute("SELECT password FROM users WHERE id = ?", (user_id,)).fetchone()
    if row is None:
        raise AccountError("not_found", "This account no longer exists.")
    if row[0] is not None and not check_password(current or "", row[0]):
        raise AccountError("wrong_password", "The current password is not right.")
    _check_new_password(new)
    with closing(_connect()) as conn, conn:
        conn.execute("UPDATE users SET password = ? WHERE id = ?", (hash_password(new), user_id))
    end_other_sessions(user_id, current_token)
    return get(user_id)


def check_deletion(user_id: str, confirmation: str) -> dict:
    """
    Who may delete the account: its password, or for a Google account its
    address typed again. The computer owner's account holds the data from
    before accounts and the computer's folders: not deleted from the app.
    """
    with closing(_connect()) as conn:
        row = conn.execute(f"SELECT {_FIELDS} FROM users WHERE id = ?", (user_id,)).fetchone()
    user = _public(row)
    if user is None:
        raise AccountError("not_found", "This account no longer exists.")
    if user["computer_owner"]:
        raise AccountError("computer_owner", "The account that owns this computer's data cannot be deleted here.")
    if user["password"]:
        if not check_password(confirmation or "", row[3]):
            raise AccountError("wrong_password", "The password is not right.")
    elif (confirmation or "").strip().lower() != user["email"]:
        raise AccountError("wrong_confirmation", "Type the address of the account to confirm.")
    return user


def delete_account(user_id: str) -> None:
    """The account, its sessions and its photo (its workspace is erased by the caller first)."""
    photo = (get(user_id) or {}).get("photo")
    with closing(_connect()) as conn, conn:
        conn.execute("DELETE FROM sessions WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM email_tokens WHERE user_id = ?", (user_id,))
        conn.execute("DELETE FROM users WHERE id = ?", (user_id,))
    if photo:
        (_photos() / photo).unlink(missing_ok=True)
    _forget_sessions()


# ─── E-mail links ────────────────────────────────────────

def find_by_email(email: str) -> Optional[dict]:
    try:
        address = normalize_email(email)
    except AccountError:
        return None
    with closing(_connect()) as conn:
        return _public(conn.execute(f"SELECT {_FIELDS} FROM users WHERE email = ?", (address,)).fetchone())


def may_send_mail(address: str) -> bool:
    """At most MAX_MAILS e-mails to one address in MAIL_WINDOW_S (counts this one when allowed)."""
    now = time.time()
    with _failures_lock:
        sent = _mails[address]
        while sent and sent[0] < now - MAIL_WINDOW_S:
            sent.popleft()
        if len(sent) >= MAX_MAILS:
            return False
        sent.append(now)
        return True


def mail_token(user: dict, kind: str) -> str:
    """A link token for `kind` ("verify" or "reset"); the account's earlier ones of that kind stop working."""
    hours = VERIFY_HOURS if kind == "verify" else RESET_HOURS
    token = secrets.token_urlsafe(32)
    now = time.time()
    with closing(_connect()) as conn, conn:
        conn.execute("DELETE FROM email_tokens WHERE (user_id = ? AND kind = ?) OR expires_at < ?",
                     (user["id"], kind, now))
        conn.execute("INSERT INTO email_tokens (token_hash, user_id, kind, email, expires_at) VALUES (?, ?, ?, ?, ?)",
                     (_token_hash(token), user["id"], kind, user["email"], now + hours * 3600))
    return token


def _use_token(token: str, kind: str) -> dict:
    """The account of a link, the token spent; refused when unknown, used, ended or for an older address."""
    bad = AccountError("bad_link", "This link no longer works. Ask for a new one.")
    if not token or len(token) > 200:
        raise bad
    with closing(_connect()) as conn, conn:
        row = conn.execute("SELECT user_id, email, expires_at FROM email_tokens WHERE token_hash = ? AND kind = ?",
                           (_token_hash(token), kind)).fetchone()
        if row is None:
            raise bad
        conn.execute("DELETE FROM email_tokens WHERE token_hash = ?", (_token_hash(token),))
    user = get(row[0])
    if user is None or row[2] < time.time() or user["email"] != row[1]:
        raise bad
    return user


def verify_email(token: str) -> dict:
    user = _use_token(token, "verify")
    with closing(_connect()) as conn, conn:
        conn.execute("UPDATE users SET email_verified = 1 WHERE id = ?", (user["id"],))
    _forget_sessions()
    return get(user["id"])


def reset_password(token: str, new: str) -> dict:
    """A new password from a reset link: every session ends, the address counts as checked."""
    _check_new_password(new)
    user = _use_token(token, "reset")
    with closing(_connect()) as conn, conn:
        conn.execute("UPDATE users SET password = ?, email_verified = 1 WHERE id = ?", (hash_password(new), user["id"]))
        conn.execute("DELETE FROM sessions WHERE user_id = ?", (user["id"],))
    _forget_sessions()
    return get(user["id"])


def reset_caches() -> None:
    """Tests: forget the sessions and attempts kept in memory."""
    with _cache_lock:
        _session_cache.clear()
    with _failures_lock:
        _failures.clear()
        _mails.clear()
