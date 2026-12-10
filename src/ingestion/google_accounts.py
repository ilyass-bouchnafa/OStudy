"""
src/ingestion/google_accounts.py

The Google accounts OStudy reads Drive folders with. A student often has
several (school, personal): each Drive source is read with its own account.

  - the main account: credentials/token.json (the Drive folder of .env);
  - the other accounts, connected from the app: credentials/token_<id>.json.

Their addresses are kept in credentials/accounts.json (never committed, like
the tokens). Reading an account's state makes no network call.
"""

import json
import logging
import os
import threading
import time
import uuid
from pathlib import Path
from typing import Optional

from google.oauth2.credentials import Credentials

from src import workspace
from src.ingestion import gdrive_loader
from src.ingestion.gdrive_loader import MAIN_ACCOUNT, SCOPES

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_main_email_tried: set = set()     # workspaces whose main address was asked to Drive


def _path() -> Path:
    """The Google accounts of the current workspace (src/workspace.py)."""
    return Path(workspace.place(gdrive_loader.TOKENS_DIR)) / "accounts.json"


def _read() -> dict:
    try:
        return json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write(data: dict) -> None:
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    gdrive_loader.replace_file(str(tmp), str(path))


def remember(account: str, email: Optional[str]) -> None:
    with _lock:
        data = _read()
        entry = data.setdefault(account, {"added_at": time.time()})
        if email:
            entry["email"] = email
        _write(data)


def state(account: str) -> dict:
    """connected | not_authorized, from the token on disk and the last refusal from Google (no network call)."""
    path = gdrive_loader.token_file(account)
    if not os.path.exists(path):
        return {"state": "not_authorized", "message": "This account was never connected."}
    problem = gdrive_loader.auth_problem(account)
    if problem:
        return {"state": "not_authorized", "message": problem}
    try:
        creds = Credentials.from_authorized_user_file(path)
    except (ValueError, OSError):
        return {"state": "not_authorized", "message": "The token of this account cannot be read."}
    if not creds.has_scopes(SCOPES):
        return {"state": "not_authorized", "message": "This account gave other permissions than the app needs."}
    if not creds.refresh_token and not creds.valid:
        return {"state": "not_authorized", "message": "The token of this account has expired."}
    return {"state": "connected", "message": None}


def _ensure_main_email() -> None:
    """The main account was connected before accounts had addresses: asked to Drive once."""
    if workspace.current() in _main_email_tried or _read().get(MAIN_ACCOUNT, {}).get("email"):
        return
    _main_email_tried.add(workspace.current())
    if state(MAIN_ACCOUNT)["state"] != "connected":
        return
    try:
        remember(MAIN_ACCOUNT, gdrive_loader.account_email(MAIN_ACCOUNT))
    except Exception as e:
        logger.warning(f"Address of the main Google account unknown: {type(e).__name__}")


def all_accounts() -> list[dict]:
    """The main account first, then the others in the order they were connected."""
    _ensure_main_email()
    data = _read()
    accounts = [{"id": MAIN_ACCOUNT, "email": data.get(MAIN_ACCOUNT, {}).get("email"), "main": True,
                 **state(MAIN_ACCOUNT)}]
    others = sorted(((k, v) for k, v in data.items() if k != MAIN_ACCOUNT), key=lambda kv: kv[1].get("added_at", 0))
    for account, info in others:
        if os.path.exists(gdrive_loader.token_file(account)):
            accounts.append({"id": account, "email": info.get("email"), "main": False, **state(account)})
    return accounts


def exists(account: Optional[str]) -> bool:
    return account in (None, MAIN_ACCOUNT) or any(a["id"] == account for a in all_accounts())


def email(account: Optional[str]) -> Optional[str]:
    return _read().get(account or MAIN_ACCOUNT, {}).get("email")


def place(address: str) -> str:
    """
    Where the token of an account just connected goes: the main account or an
    account already known with this address (reconnected), else a new account.
    """
    _ensure_main_email()
    wanted = (address or "").strip().lower()
    for account, info in _read().items():
        if wanted and (info.get("email") or "").lower() == wanted:
            return account
    return f"acc-{uuid.uuid4().hex[:10]}"


def remove(account: str) -> None:
    """An account other than the main one: its token is deleted (its sources were removed before)."""
    if account == MAIN_ACCOUNT:
        raise ValueError("The main account is the one of the Drive folder set in .env.")
    try:
        os.remove(gdrive_loader.token_file(account))
    except FileNotFoundError:
        pass
    with _lock:
        data = _read()
        data.pop(account, None)
        _write(data)
    gdrive_loader.forget_credentials(account)
    logger.info(f"Google account removed: {account}")
