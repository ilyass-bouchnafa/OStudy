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
from src.ingestion.gdrive_loader import (AUTH_COMMAND, CREDENTIALS_FILE, LEGACY_TOKEN_FILE, SCOPES, TOKEN_FILE,
                                         save_token)

logger = logging.getLogger(__name__)

# Time left to the student to answer Google's consent page from the app
CONNECT_TIMEOUT_S = 300


class AuthorizationRefused(RuntimeError):
    """The consent page came back without every permission the app needs."""


def authorize(timeout_seconds: Optional[int] = None) -> Credentials:
    """
    Google's consent page in the browser of this machine, then the token saved.
    Consent is granular: a permission unchecked there would make the sync fail
    later, so it is refused here.
    """
    flow = InstalledAppFlow.from_client_secrets_file(CREDENTIALS_FILE, SCOPES)
    creds = flow.run_local_server(port=0, timeout_seconds=timeout_seconds,
                                  success_message="Google Drive is connected to OStudy. You can close this tab.")
    granted = set(getattr(creds, "granted_scopes", None) or creds.scopes or [])
    missing = [scope for scope in SCOPES if scope not in granted]
    if missing:
        raise AuthorizationRefused("Permission not granted: " + ", ".join(missing) +
                                   ". Try again and keep every box checked.")
    save_token(creds)
    gdrive_loader.forget_credentials()
    return creds


# ─── From the app: "Reconnect Google Drive" ──────────────

_connect_lock = threading.Lock()
_connect_thread: Optional[threading.Thread] = None
_connect_error: Optional[str] = None


def start_connect() -> bool:
    """
    Starts the consent flow in the background (the page opens in the browser of
    this machine); False if one is already waiting for the student.
    """
    global _connect_thread, _connect_error
    with _connect_lock:
        if _connect_thread is not None and _connect_thread.is_alive():
            return False
        _connect_error = None
        _connect_thread = threading.Thread(target=_connect, name="drive-connect", daemon=True)
        _connect_thread.start()
        return True


def _connect() -> None:
    global _connect_error
    try:
        authorize(timeout_seconds=CONNECT_TIMEOUT_S)
        logger.info("Google Drive authorized from the app")
    except AuthorizationRefused as e:
        _connect_error = str(e)
    except Exception as e:    # page closed, timeout, no browser (container)
        logger.warning(f"Google Drive authorization did not finish ({type(e).__name__}: {e})")
        _connect_error = f"The authorization did not finish. If no Google page opened, run: {AUTH_COMMAND}"


def drive_status() -> dict:
    """
    State of the Drive link for /health, without any network call: the token
    on disk, the last refusal from Google, a consent page waiting for the student.
    """
    if _connect_thread is not None and _connect_thread.is_alive():
        return {"state": "connecting", "message": "Waiting for you on Google's page."}
    if not config.GOOGLE_DRIVE_FOLDER_ID:
        return {"state": "not_configured", "message": "No Drive folder is set (GOOGLE_DRIVE_FOLDER_ID)."}
    if not os.path.exists(TOKEN_FILE):
        if not os.path.exists(CREDENTIALS_FILE):
            return {"state": "not_configured", "message": f"No OAuth client: {CREDENTIALS_FILE} is missing."}
        return {"state": "not_authorized", "message": _connect_error or "Google Drive was never authorized."}
    problem = gdrive_loader.auth_problem()
    if problem:
        return {"state": "not_authorized", "message": _connect_error or problem}
    try:
        creds = Credentials.from_authorized_user_file(TOKEN_FILE)
    except (ValueError, OSError):
        return {"state": "not_authorized", "message": "The Google Drive token cannot be read."}
    if not creds.has_scopes(SCOPES):
        return {"state": "not_authorized", "message": "The Drive token has other permissions than the app needs."}
    if not creds.refresh_token and not creds.valid:
        return {"state": "not_authorized", "message": "The Google Drive token has expired."}
    return {"state": "connected", "message": None}


def main() -> int:
    if not os.path.exists(CREDENTIALS_FILE):
        print(f"OAuth client secret not found: {CREDENTIALS_FILE}\n"
              "Create an OAuth client (desktop application) in the Google Cloud Console "
              "and save its JSON there.", file=sys.stderr)
        return 1
    try:
        authorize()
    except AuthorizationRefused as e:
        print(e, file=sys.stderr)
        return 1
    print(f"Google Drive authorized. Token saved to {TOKEN_FILE}")
    if os.path.exists(LEGACY_TOKEN_FILE):
        print(f"The old token is no longer used, you can delete it: {LEGACY_TOKEN_FILE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
