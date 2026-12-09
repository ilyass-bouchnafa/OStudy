"""
src/workspace.py

The workspace of the account being served: its documents (Qdrant collection,
file registry), conversations, reading notes, Drive tokens and settings.

Each account has one workspace. The first account created on a server takes
the workspace "local": the data that existed before accounts (data/*.db, the
collection of QDRANT_COLLECTION, credentials/token.json) stays where it is.
Any other account gets its own folder, data/users/<id>/, and its own Qdrant
collection, so two accounts never share a database file or a collection
(isolation by construction, not by a filter a query could forget).

The workspace is carried by a context variable:
  - the server sets it for each request from the session (backend/accounts_routes.py)
    and turns on strict mode: reading or writing data without a workspace raises;
  - scripts (reindex, evaluation) run without accounts: the workspace is "local";
  - a background thread is started through `bound()`, which carries the workspace.
"""
from __future__ import annotations

import contextvars
import re
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Optional

from src.config import QDRANT_COLLECTION, ROOT_DIR

LOCAL = "local"
USERS_DIR = ROOT_DIR / "data" / "users"          # data/users/<workspace>/...
_ID = re.compile(r"^[a-z0-9]{8,40}$")            # a workspace id becomes a folder and a collection name

_current: contextvars.ContextVar[Optional[str]] = contextvars.ContextVar("workspace", default=None)
_strict = False


class NoWorkspace(RuntimeError):
    """Data asked for outside any account (a route that forgot to require a session)."""


def set_strict(on: bool = True) -> None:
    """The server: no data is read or written without the workspace of a signed-in account."""
    global _strict
    _strict = on


def valid(workspace_id: str) -> bool:
    return workspace_id == LOCAL or bool(_ID.match(workspace_id or ""))


def current() -> str:
    ws = _current.get()
    if ws is None:
        if _strict:
            raise NoWorkspace("No account is bound to this request")
        return LOCAL
    return ws


def bind(workspace_id: str) -> contextvars.Token:
    if not valid(workspace_id):
        raise ValueError(f"Invalid workspace id: {workspace_id!r}")
    return _current.set(workspace_id)


def unbind(token: contextvars.Token) -> None:
    _current.reset(token)


@contextmanager
def using(workspace_id: str):
    token = bind(workspace_id)
    try:
        yield workspace_id
    finally:
        unbind(token)


def bound(fn: Callable, workspace_id: Optional[str] = None) -> Callable:
    """`fn` run in the workspace current now (or the one given): for threads and queued work."""
    ws = workspace_id or current()

    def run(*args, **kwargs):
        with using(ws):
            return fn(*args, **kwargs)
    run.__name__ = getattr(fn, "__name__", "bound")
    return run


def is_local(workspace_id: Optional[str] = None) -> bool:
    return (workspace_id or current()) == LOCAL


def folder(workspace_id: Optional[str] = None) -> Path:
    """data/users/<id>/ (created on first use); the local workspace keeps data/."""
    ws = workspace_id or current()
    if ws == LOCAL:
        return ROOT_DIR / "data"
    path = USERS_DIR / ws
    path.mkdir(parents=True, exist_ok=True)
    return path


def place(local_path, workspace_id: Optional[str] = None):
    """
    Where a file or folder of the local workspace lives for the current one:
    the path itself for "local", data/users/<id>/<same name> otherwise.
    Keeps the type it was given (str or Path).
    """
    ws = workspace_id or current()
    if ws == LOCAL:
        return local_path
    moved = folder(ws) / Path(local_path).name
    return str(moved) if isinstance(local_path, str) else moved


def collection(workspace_id: Optional[str] = None) -> str:
    """The Qdrant collection of the workspace."""
    ws = workspace_id or current()
    return QDRANT_COLLECTION if ws == LOCAL else f"{QDRANT_COLLECTION}__{ws}"


def known() -> list[str]:
    """Every workspace with data on this server: the local one, then the accounts' folders."""
    others = sorted(d.name for d in USERS_DIR.iterdir() if d.is_dir() and _ID.match(d.name)) \
        if USERS_DIR.is_dir() else []
    return [LOCAL] + others
