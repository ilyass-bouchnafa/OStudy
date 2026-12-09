"""
src/ingestion/auth.py

One-time Google Drive authorization:

    python -m src.ingestion.auth

Opens a browser, asks for read access to Drive and write access limited to
the files this app creates (uploads), then saves credentials/token.json.
Run it on the host, not inside a container: the server only loads and
refreshes this token, it never starts the browser flow itself.
"""

import logging
import os
import sys
import threading
from typing import Optional

from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow

from src import config
from src.ingestion import gdrive_loader
from src import workspace
from src.ingestion.gdrive_loader import (AUTH_COMMAND, CREDENTIALS_FILE, LEGACY_TOKEN_FILE, SCOPES, TOKEN_FILE,
                                         save_token)

logger = logging.getLogger(__name__)

# Time left to the student to answer Google's consent page from the app
CONNECT_TIMEOUT_S = 300


class AuthorizationRefused(RuntimeError):
    """The consent page came back without every permission the app needs."""


def authorize(timeout_seconds: Optional[int] = None, another: bool = False) -> Credentials:
    """
    Google's consent page in the browser of this machine, then the token saved.
    Consent is granular: a permission unchecked there would make the sync fail
    later, so it is refused here.
    another: Google asks which account; its token goes to that account (the
    main one or one already connected if the address matches, else a new one).
    """
    flow = InstalledAppFlow.from_client_secrets_file(CREDENTIALS_FILE, SCOPES)
    options = {"prompt": "select_account consent"} if another else {}
    creds = flow.run_local_server(port=0, timeout_seconds=timeout_seconds,
                                  success_message="Google Drive is connected to OStudy. You can close this tab.",
                                  **options)
    granted = set(getattr(creds, "granted_scopes", None) or creds.scopes or [])
    missing = [scope for scope in SCOPES if scope not in granted]
    if missing:
        raise AuthorizationRefused("Permission not granted: " + ", ".join(missing) +
                                   ". Try again and keep every box checked.")
    if not another:
        save_token(creds)
        gdrive_loader.forget_credentials()
        return creds
    from src.ingestion import google_accounts
    address = gdrive_loader.account_email(creds=creds)
    account = google_accounts.place(address)
    save_token(creds, gdrive_loader.token_file(account))
    gdrive_loader.forget_credentials(account)
    google_accounts.remember(account, address)
    global _connected_email
    _connected_email = address
    return creds


# ─── From the app: "Reconnect Google Drive" ──────────────

_connect_lock = threading.Lock()
_connect_thread: Optional[threading.Thread] = None
_connect_error: Optional[str] = None
_connect_another = False                 # the page waiting is for another account than the main one
_connected_email: Optional[str] = None   # the last other account connected
_connect_workspace: Optional[str] = None  # whose consent page it is (one at a time on this machine)


def start_connect(another: bool = False) -> bool:
    """
    Starts the consent flow in the background (the page opens in the browser of
    this machine); False if one is already waiting for the student.
    another: connect another Google account (Google asks which one).
    """
    global _connect_thread, _connect_error, _connect_another, _connected_email, _connect_workspace
    with _connect_lock:
        if _connect_thread is not None and _connect_thread.is_alive():
            return False
        _connect_error, _connect_another, _connected_email = None, another, None
        _connect_workspace = workspace.current()
        # The token is saved in the workspace of the account that asked
        _connect_thread = threading.Thread(target=workspace.bound(_connect), args=(another,), name="drive-connect",
                                           daemon=True)
        _connect_thread.start()
        return True


def _mine() -> bool:
    """The last consent page was asked by the account served now."""
    return _connect_workspace == workspace.current()


def _connecting(another: bool) -> bool:
    return (_connect_thread is not None and _connect_thread.is_alive() and _connect_another == another
            and _mine())


def accounts_connect_status() -> dict:
    """The page for another account: waiting, its result (address connected, or why it did not finish)."""
    if _connecting(True):
        return {"connecting": True, "connected": None, "error": None}
    if not _connect_another or not _mine():
        return {"connecting": False, "connected": None, "error": None}
    return {"connecting": False, "connected": _connected_email, "error": _connect_error}


def _connect(another: bool = False) -> None:
    global _connect_error
    try:
        authorize(timeout_seconds=CONNECT_TIMEOUT_S, another=another)
        logger.info("Google Drive authorized from the app")
    except AuthorizationRefused as e:
        _connect_error = str(e)
    except Exception as e:    # page closed, timeout, no browser (container)
        logger.warning(f"Google Drive authorization did not finish ({type(e).__name__}: {e})")
        _connect_error = f"The authorization did not finish. If no Google page opened, run: {AUTH_COMMAND}"


def _main_error() -> Optional[str]:
    return None if _connect_another or not _mine() else _connect_error


def drive_status() -> dict:
    """
    State of the Drive link for /health, without any network call: the token
    on disk, the last refusal from Google, a consent page waiting for the student.
    """
    if _connecting(False):
        return {"state": "connecting", "message": "Waiting for you on Google's page."}
    # The Drive folder of .env belongs to the computer's account; another account adds its folders in Sources
    if workspace.is_local() and not config.GOOGLE_DRIVE_FOLDER_ID:
        return {"state": "not_configured", "message": "No Drive folder is set (GOOGLE_DRIVE_FOLDER_ID)."}
    token = gdrive_loader.token_file()
    if not os.path.exists(token):
        if not os.path.exists(CREDENTIALS_FILE):
            return {"state": "not_configured", "message": f"No OAuth client: {CREDENTIALS_FILE} is missing."}
        return {"state": "not_authorized", "message": _main_error() or "Google Drive was never authorized."}
    problem = gdrive_loader.auth_problem()
    if problem:
        return {"state": "not_authorized", "message": _main_error() or problem}
    try:
        creds = Credentials.from_authorized_user_file(token)
    except (ValueError, OSError):
        return {"state": "not_authorized", "message": "The Google Drive token cannot be read."}
    if not creds.has_scopes(SCOPES):
        return {"state": "not_authorized", "message": "The Drive token has other permissions than the app needs."}
    if not creds.refresh_token and not creds.valid:
        return {"state": "not_authorized", "message": "The Google Drive token has expired."}
    return {"state": "connected", "message": None}


def main(argv: Optional[list] = None) -> int:
    """
    python -m src.ingestion.auth            connects the main Google account
    python -m src.ingestion.auth --another  another account (Google asks which one)
    Run on the machine that has a browser: with Docker, on the host; the
    token is written in credentials/, which the container reads.
    """
    another = "--another" in (sys.argv[1:] if argv is None else argv)
    if not os.path.exists(CREDENTIALS_FILE):
        print(f"OAuth client secret not found: {CREDENTIALS_FILE}\n"
              "Create an OAuth client (desktop application) in the Google Cloud Console "
              "and save its JSON there.", file=sys.stderr)
        return 1
    try:
        authorize(another=another)
    except AuthorizationRefused as e:
        print(e, file=sys.stderr)
        return 1
    if another:
        print(f"Google account connected: {_connected_email or 'see Settings'}.")
        return 0
    print(f"Google Drive authorized. Token saved to {TOKEN_FILE}")
    if os.path.exists(LEGACY_TOKEN_FILE):
        print(f"The old token is no longer used, you can delete it: {LEGACY_TOKEN_FILE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
