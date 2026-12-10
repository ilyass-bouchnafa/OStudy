"""
gdrive_loader.py
-----------------
Utilities to authenticate with Google Drive and to list/download
supported files from a designated Drive folder. This module centralizes
Drive credentials and provides helpers used by the ingestion and
synchronization pipeline.

Notes for contributors:
- Put the OAuth client secret in `credentials/credentials.json`.
- Authorize once with `python -m src.ingestion.auth` (opens a browser): it
  writes `credentials/token.json`. The server itself never opens a browser,
  so it also runs headless (Docker).
- Do NOT commit credential files to the repository.
"""

import io
import logging
import os
import re
import threading
import time
from pathlib import Path
from typing import Optional

# Used to send HTTP requests when refreshing expired OAuth tokens
from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials

# Used to construct a resource object for interacting with Google APIs
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaIoBaseDownload

from src import workspace

logger = logging.getLogger(__name__)

FOLDER_MIME = "application/vnd.google-apps.folder"
SHORTCUT_MIME = "application/vnd.google-apps.shortcut"

# Google Docs / Slides natifs n'existent pas en binaire : on les exporte en
# PDF (et non en DOCX) pour garder de vrais numeros de page dans les
# citations. Limite de l'API Drive : 10 Mo par export.
EXPORT_AS_PDF = {
    "application/vnd.google-apps.document",
    "application/vnd.google-apps.presentation",
}

_FILE_FIELDS = "id, name, mimeType, modifiedTime"

# Credentials charges une fois par process (relecture du token et refresh
# seulement quand il expire), partages entre threads (auto-sync, /upload).
_creds = None
_creds_lock = threading.Lock()

# Moindre privilege : lecture du Drive (dossier indexe) et ecriture limitee
# aux fichiers crees par l'application (/upload). L'ancien scope `drive`
# donnait lecture ET modification de tous les fichiers du compte.
SCOPES = [
    "https://www.googleapis.com/auth/drive.readonly",
    "https://www.googleapis.com/auth/drive.file",
]

# Compute the project root path (C:\driverag)
ROOT_DIR = Path(__file__).resolve().parent.parent.parent

# Local credential files, kept out of version control (credentials/ is ignored).
CREDENTIALS_FILE = str(ROOT_DIR / "credentials" / "credentials.json")
TOKEN_FILE = str(ROOT_DIR / "credentials" / "token.json")
# Ancien format, plus jamais lu : pickle.load sur un fichier modifiable
# execute du code arbitraire. Remplace par le JSON officiel de google-auth.
LEGACY_TOKEN_FILE = str(ROOT_DIR / "credentials" / "token.pickle")

AUTH_COMMAND = "python -m src.ingestion.auth"

# Several Google accounts (a school one, a personal one): the main account is
# the one of TOKEN_FILE (the Drive folder of .env); every other account
# connected from the app has its own token in TOKENS_DIR (src/ingestion/google_accounts.py).
MAIN_ACCOUNT = "main"
TOKENS_DIR = ROOT_DIR / "credentials"


def token_file(account: Optional[str] = None) -> str:
    """The token of a Google account of the current workspace (another account's: data/users/<id>/)."""
    if account in (None, MAIN_ACCOUNT):
        return workspace.place(TOKEN_FILE)
    return str(Path(workspace.place(TOKENS_DIR)) / f"token_{account}.json")


def _cache_key(account: Optional[str]):
    """None: the main account of the local workspace (_creds); else (workspace, account) in _other_creds."""
    if account in (None, MAIN_ACCOUNT) and workspace.is_local():
        return None
    return workspace.current(), account or MAIN_ACCOUNT


def account_kwargs(account: Optional[str]) -> dict:
    """{"account": ...} for another account than the main one, else nothing."""
    return {} if account in (None, MAIN_ACCOUNT) else {"account": account}


class DriveAuthRequired(RuntimeError):
    """Pas de token Google utilisable : l'utilisateur doit lancer AUTH_COMMAND une fois."""


def get_drive_service(account: Optional[str] = None):
    """
    Return a Google Drive API service object built on cached credentials
    (of the main account, or of another account connected from the app).

    The credentials are loaded/refreshed once and reused; the service object
    itself is cheap to build (static discovery document) and is NOT shared
    between threads, as googleapiclient services are not thread-safe.
    """
    global _creds, _auth_problem
    key = _cache_key(account)
    if key is not None:
        path = token_file(account)
        with _creds_lock:
            creds = _other_creds.get(key)
            if creds is None or not creds.valid:
                try:
                    creds = _load_credentials(creds, path=path)
                except DriveAuthRequired as e:
                    _other_problems[key] = (str(e), _mtime(path))
                    raise
                _other_creds[key] = creds
                _other_problems.pop(key, None)
        return build("drive", "v3", credentials=creds, cache_discovery=False)
    with _creds_lock:
        if _creds is None or not _creds.valid:
            try:
                _creds = _load_credentials(_creds)
            except DriveAuthRequired as e:
                _auth_problem = (str(e), token_mtime())
                raise
            _auth_problem = None
        creds = _creds
    return build("drive", "v3", credentials=creds, cache_discovery=False)


# Last refusal of the token (revoked, expired), with the token file's date at
# that moment: a new token written since then makes it obsolete.
_auth_problem = None
# The same for the other accounts: {(workspace, account): credentials}, {(workspace, account): (reason, token date)}
_other_creds: dict = {}
_other_problems: dict = {}


def _mtime(path: str):
    try:
        return os.path.getmtime(path)
    except OSError:
        return None


def token_mtime():
    return _mtime(token_file())


def auth_problem(account: Optional[str] = None):
    """Why Drive refused the current token file, if it did (None: no known problem)."""
    key = _cache_key(account)
    if key is not None:
        problem = _other_problems.get(key)
        return problem[0] if problem and problem[1] == _mtime(token_file(account)) else None
    problem = _auth_problem
    return problem[0] if problem and problem[1] == token_mtime() else None


def forget_credentials(account: Optional[str] = None) -> None:
    """A new token was saved (or an account removed): the next Drive call reads it."""
    global _creds, _auth_problem
    key = _cache_key(account)
    with _creds_lock:
        if key is None:
            _creds, _auth_problem = None, None
        else:
            _other_creds.pop(key, None)
            _other_problems.pop(key, None)


def replace_file(tmp: str, path: str, tries: int = 8, wait: float = 0.05) -> None:
    """os.replace, retried a few times: on Windows another program (antivirus, search
    indexer, a second server reading the token) may hold the target open for a moment,
    and the replacement then fails with "Access is denied" (WinError 5)."""
    for attempt in range(tries):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == tries - 1:
                raise
            time.sleep(wait * (attempt + 1))


def save_token(creds: Credentials, path: str = None) -> None:
    """Ecrit le token en JSON, lisible par le seul proprietaire (POSIX), de facon atomique."""
    path = path or token_file()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.{threading.get_ident()}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(creds.to_json())
        replace_file(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def _auth_required(reason: str) -> DriveAuthRequired:
    return DriveAuthRequired(f"{reason} Authorize Google Drive once with: {AUTH_COMMAND}")


def _load_credentials(creds=None, path: Optional[str] = None):
    """
    Charge le token JSON, le rafraichit s'il a expire et le reenregistre.

    Ne lance JAMAIS le flux OAuth : depuis le serveur, il ouvrait un
    navigateur dans un thread d'arriere-plan (impossible en conteneur, et
    invisible pour l'utilisateur). A la place : DriveAuthRequired, dont le
    message indique la commande a lancer ; le sync l'affiche dans ses erreurs.
    """
    path = path or token_file()
    if creds is None:
        if not os.path.exists(path):
            legacy = (" (the old token.pickle format is no longer read)"
                      if path == TOKEN_FILE and os.path.exists(LEGACY_TOKEN_FILE) else "")
            raise _auth_required(f"No Google Drive token{legacy}.")
        creds = Credentials.from_authorized_user_file(path)

    # Un token obtenu avec d'autres scopes (l'ancien `drive` complet) est
    # refuse : il faut un nouveau consentement avec les scopes reduits.
    if not creds.has_scopes(SCOPES):
        raise _auth_required("The Google Drive token was granted other permissions than the ones this app uses.")

    if creds.valid:
        return creds
    if not creds.refresh_token:
        raise _auth_required("The Google Drive token has expired and cannot be refreshed.")
    try:
        creds.refresh(Request())
    except RefreshError as e:  # revoque ou expire cote Google ; une erreur reseau, elle, remonte telle quelle
        raise _auth_required("Google refused to refresh the Drive token (revoked or expired).") from e
    try:
        save_token(creds, path)
    except OSError as e:  # the refreshed token works from memory; the file is rewritten at the next refresh
        logger.warning("Could not save the refreshed Drive token: %s", e)
    return creds


def list_files_recursive(folder_id: str, account: Optional[str] = None) -> list[dict]:
    """
    Recursively list all supported files inside a Google Drive folder
    and its subfolders.

    The function explores the folder structure and builds the full
    path of each file (for example: "Courses/Semester2/TP3.pdf").
    Only files with supported MIME types are kept.

    - Every page of results is read (the API returns at most one page,
      100 items by default, per call).
    - Shortcuts are resolved to their target (file or folder); the
      target's id and modifiedTime are used, so editing the target
      triggers a re-sync.
    - A folder is explored once (shortcut cycles are ignored), and a file
      reachable twice (directly and via a shortcut) is listed once.

    Parameters
    ----------
    folder_id : str
        The Google Drive folder ID to explore.

    Returns
    -------
    list[dict]
        A list of dictionaries containing metadata for each supported file:
        - id
        - name
        - mimeType
        - path (full folder path)
        - format
        - modifiedTime
    """

    # One service for the whole walk (not one per sub-folder)
    service = get_drive_service(account)

    all_files: list[dict] = []
    _walk_folder(service, folder_id, "", all_files, visited={folder_id})

    # A file reachable directly and via a shortcut is indexed once
    unique: dict[str, dict] = {}
    for file in all_files:
        unique.setdefault(file["id"], file)
    return list(unique.values())


def _list_children(service, folder_id: str) -> list[dict]:
    """All non-trashed items of a folder, following every result page."""
    items, page_token = [], None
    while True:
        response = service.files().list(
            q=f"'{folder_id}' in parents and trashed=false",
            fields=f"nextPageToken, files({_FILE_FIELDS}, shortcutDetails)",
            orderBy="name",
            pageSize=1000,
            pageToken=page_token,
            supportsAllDrives=True,           # a folder shared from a shared drive
            includeItemsFromAllDrives=True,
        ).execute()
        items.extend(response.get("files", []))
        page_token = response.get("nextPageToken")
        if not page_token:
            return items


def _walk_folder(service, folder_id: str, path: str, all_files: list[dict], visited: set[str]) -> None:
    """Depth-first walk appending supported files to all_files."""

    # Import the dictionary containing supported MIME types
    from src.config import SUPPORTED_MIME_TYPES

    # -----------------------------------------------------------
    # Iterate through each item in the folder
    # -----------------------------------------------------------
    for item in _list_children(service, folder_id):

        # -------------------------------------------------------
        # Shortcut: replace it by its target (file or folder)
        # -------------------------------------------------------
        if item['mimeType'] == SHORTCUT_MIME:
            target_id = item.get("shortcutDetails", {}).get("targetId")
            try:
                item = service.files().get(fileId=target_id, fields=_FILE_FIELDS).execute()
            except HttpError as e:
                logger.warning(f"Broken shortcut ignored: {item['name']} ({e})")
                continue

        # Build the full path of the item
        # If path already exists -> append the file name
        # Example: "Courses/AI/slides.pdf"
        item_path = f"{path}/{item['name']}" if path else item['name']

        # -------------------------------------------------------
        # Case 1: The item is a folder
        # -------------------------------------------------------
        if item['mimeType'] == FOLDER_MIME:

            if item['id'] in visited:
                logger.warning(f"Folder already explored (shortcut cycle?), skipped: {item_path}")
                continue
            visited.add(item['id'])

            # Log the folder being explored (useful for debugging)
            logger.info(f"Exploring folder: {item_path}")

            # Recursively explore the subfolder
            _walk_folder(service, item['id'], item_path, all_files, visited)

        # -------------------------------------------------------
        # Case 2: The item is a supported file
        # -------------------------------------------------------
        elif item['mimeType'] in SUPPORTED_MIME_TYPES:

            # Add the reconstructed full path to the metadata
            item['path'] = item_path

            # Convert the MIME type into a simpler format label
            # Example: "application/pdf" -> "pdf"
            item['format'] = SUPPORTED_MIME_TYPES[item['mimeType']]

            # Add modifiedTime for synchronization
            item['modifiedTime'] = item.get('modifiedTime', '')

            # Store the file metadata in the result list
            all_files.append(item)

        # -------------------------------------------------------
        # Case 3: Unsupported file format
        # -------------------------------------------------------
        else:
            # Unsupported file types are intentionally skipped
            logger.warning(
                f"Unsupported format ignored: {item['name']} ({item['mimeType']})"
            )


def download_file(file_id: str, file_name: str, mime_type: str, account: Optional[str] = None) -> bytes:
    """
    Download a file from Google Drive directly into memory using BytesIO.

    Special case:
    -------------
    Native Google Docs / Slides cannot be downloaded directly as binary
    files. They are exported to PDF (see EXPORT_AS_PDF).

    Parameters
    ----------
    file_id : str
        The unique Google Drive file ID.

    file_name : str
        The file name (used only for logs and tracking).

    mime_type : str
        The MIME type of the file, used to determine
        whether export is required.

    Returns
    -------
    bytes
        The binary content of the downloaded file.
    """

    # Initialize the authenticated Google Drive API service (of the account the file is read with)
    service = get_drive_service(account)

    # Log the current file being downloaded (helps when running sync)
    logger.info(f"Downloading file: {file_name}")

    # ---------------------------------------------------------
    # STEP 1: Determine the correct download method
    # ---------------------------------------------------------
    # Google native documents (Docs, Slides) cannot be downloaded
    # with get_media() because they do not exist as binary files.
    # They must first be exported to a standard format.
    if mime_type in EXPORT_AS_PDF:

        # PDF keeps real page / slide numbers for the citations
        request = service.files().export_media(fileId=file_id, mimeType="application/pdf")

    else:
        # Standard files can be downloaded directly
        request = service.files().get_media(fileId=file_id)
    
    # ---------------------------------------------------------
    # STEP 2: Create an in-memory buffer
    # ---------------------------------------------------------
    # BytesIO creates a temporary memory buffer that behaves like a file
    # without writing anything to disk
    buffer = io.BytesIO()

    # Create the downloader object that transfers the file
    # chunk by chunk into the buffer
    downloader = MediaIoBaseDownload(buffer, request)

    # ---------------------------------------------------------
    # STEP 3: Download the file progressively
    # ---------------------------------------------------------
    # Google API sends large files in chunks.
    # The loop continues until the download is fully completed.
    done = False

    while not done:

        # next_chunk() downloads the next available chunk
        # It returns progress information and completion status
        _, done = downloader.next_chunk()
    
    # ---------------------------------------------------------
    # STEP 4: Reset buffer position
    # ---------------------------------------------------------
    # After writing, the cursor is at the end of the buffer.
    # seek(0) moves it back to the beginning before reading.
    buffer.seek(0)

    # Return the full binary content of the file
    return buffer.read()


# ─── Choosing a folder in the app ────────────────────────

_FOLDER_ID = re.compile(r"[A-Za-z0-9_-]{5,}")
MAX_FOLDERS_LISTED = 1000


def list_folders(parent: str = "root", account: Optional[str] = None) -> list[dict]:
    """
    The folders of an account, to choose one: "root" (My Drive), "shared"
    (shared with me) or the folders inside a folder id. [{id, name}], by name.
    """
    if parent == "root":
        where = "'root' in parents"
    elif parent == "shared":
        where = "sharedWithMe"
    elif _FOLDER_ID.fullmatch(parent or ""):
        where = f"'{parent}' in parents"
    else:
        raise ValueError("Unknown Drive folder.")
    service = get_drive_service(account)
    folders, page_token = [], None
    while len(folders) < MAX_FOLDERS_LISTED:
        response = service.files().list(
            q=f"{where} and mimeType='{FOLDER_MIME}' and trashed=false",
            fields="nextPageToken, files(id, name)", orderBy="name", pageSize=200, pageToken=page_token,
            supportsAllDrives=True, includeItemsFromAllDrives=True,
        ).execute()
        folders.extend({"id": f["id"], "name": f["name"]} for f in response.get("files", []))
        page_token = response.get("nextPageToken")
        if not page_token:
            break
    return folders[:MAX_FOLDERS_LISTED]


def account_email(account: Optional[str] = None, creds: Optional[Credentials] = None) -> Optional[str]:
    """The address of a connected account (one call to Drive)."""
    service = (build("drive", "v3", credentials=creds, cache_discovery=False) if creds is not None
               else get_drive_service(account))
    return service.about().get(fields="user(emailAddress)").execute().get("user", {}).get("emailAddress")
