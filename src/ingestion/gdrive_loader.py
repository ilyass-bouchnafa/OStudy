"""
gdrive_loader.py
-----------------
Utilities to authenticate with Google Drive and to list/download
supported files from a designated Drive folder. This module centralizes
the Drive OAuth flow and provides helpers used by the ingestion
and synchronization pipeline.

Notes for contributors:
- Add your Google API client secret to `credentials/credentials.json`.
- The OAuth flow will create `credentials/token.pickle` on first run.
- Do NOT commit credential files to the repository.
"""

import io
import logging
import os
import pickle
import threading
from pathlib import Path

# Used to send HTTP requests when refreshing expired OAuth tokens
from google.auth.transport.requests import Request

# Handles the OAuth2 authorization flow for installed applications
from google_auth_oauthlib.flow import InstalledAppFlow

# Used to construct a resource object for interacting with Google APIs
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaIoBaseDownload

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

# OAuth scopes define the permissions requested from the user. Use
# 'https://www.googleapis.com/auth/drive' for full read/write access.
# For read-only use 'https://www.googleapis.com/auth/drive.readonly'.
SCOPES = ['https://www.googleapis.com/auth/drive']

# ====================== FIXED PATHS (current structure) ======================

# Compute the project root path (C:\driverag)
ROOT_DIR = Path(__file__).resolve().parent.parent.parent

# Paths to local credential files used by the OAuth flow.
# Keep these files out of version control and share them securely.
CREDENTIALS_FILE = str(ROOT_DIR / "credentials" / "credentials.json")
TOKEN_FILE = str(ROOT_DIR / "credentials" / "token.pickle")

logger.info(f"Credentials path: {CREDENTIALS_FILE}")
logger.info(f"Token path: {TOKEN_FILE}")
# ================================================================================

def get_drive_service():
    """
    Return a Google Drive API service object built on cached credentials.

    The credentials are loaded/refreshed once and reused; the service object
    itself is cheap to build (static discovery document) and is NOT shared
    between threads, as googleapiclient services are not thread-safe.
    """
    global _creds
    with _creds_lock:
        if _creds is None or not _creds.valid:
            _creds = _load_credentials(_creds)
        creds = _creds
    return build("drive", "v3", credentials=creds, cache_discovery=False)


def _load_credentials(creds=None):
    """
    Authenticate the application with Google Drive using OAuth2 and
    return valid credentials.

    Authentication process:
    -----------------------
    1. If a saved token exists locally, it is loaded.
    2. If the token is expired but has a refresh token, it is refreshed automatically.
    3. If no valid token exists, the OAuth flow is triggered:
        - A browser window opens
        - The user logs into their Google account
        - The user grants permission to the application
    4. The new token is saved locally for future executions.

    Returns
    -------
    google.oauth2.credentials.Credentials
    """

    # ---------------------------------------------------------
    # STEP 1: Check if a previously saved authentication token exists
    # ---------------------------------------------------------
    if creds is None and os.path.exists(TOKEN_FILE):

        # Open the token file in binary read mode
        with open(TOKEN_FILE, 'rb') as token:

            # Deserialize the stored credentials object using pickle
            # This restores the OAuth credentials from the previous session
            creds = pickle.load(token)

    # ---------------------------------------------------------
    # STEP 2: Validate the credentials
    # ---------------------------------------------------------
    # If credentials do not exist or are no longer valid,
    # we must refresh them or start a new authentication flow
    if not creds or not creds.valid:

        # Case 1: Credentials exist but have expired
        # If a refresh token is available, we can request a new access token
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except Exception as e:
                logger.warning(
                    "Google Drive refresh token failed; deleting stale token and reauthenticating: %s",
                    e
                )
                creds = None
                if os.path.exists(TOKEN_FILE):
                    os.remove(TOKEN_FILE)

        # Case 2: No credentials exist (first run)
        # or the credentials cannot be refreshed
        if not creds or not creds.valid:
            if not os.path.exists(CREDENTIALS_FILE):
                raise FileNotFoundError(
                    f"Google credentials file not found: {CREDENTIALS_FILE}. "
                    "Place your client secrets there."
                )

            flow = InstalledAppFlow.from_client_secrets_file(
                CREDENTIALS_FILE,
                SCOPES
            )
            creds = flow.run_local_server(port=0)

        # ---------------------------------------------------------
        # STEP 3: Save the new credentials for future executions
        # ---------------------------------------------------------
        with open(TOKEN_FILE, 'wb') as token:
            pickle.dump(creds, token)

    return creds


def list_files_recursive(folder_id: str) -> list[dict]:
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
    service = get_drive_service()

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


def download_file(file_id: str, file_name: str, mime_type: str) -> bytes:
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

    # Initialize the authenticated Google Drive API service
    # This service allows access to file download endpoints
    service = get_drive_service()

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
