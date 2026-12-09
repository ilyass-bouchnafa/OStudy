"""
src/ingestion/sources.py

The folders OStudy reads its documents from:
  - the main Google Drive folder, set in .env (GOOGLE_DRIVE_FOLDER_ID): its
    files keep their Drive path, it cannot be removed from the app;
  - Google Drive folders added from the app (a link or an id pasted);
  - folders of this computer (read where they are, never copied).

A file is known everywhere by one id (the `drive_id` of the registry, of the
Qdrant payload, of the conversation scopes): its Drive id, or "local-" and a
hash of its source and path for a file of this computer. The files of an
added source have their path under the source's name ("Big Data/TP1.pdf"):
the library shows one folder per source, and a conversation can be limited
to it like any folder.

The sources are kept with the file registry (one base per Qdrant collection).
"""

import hashlib
import logging
import os
import re
import sys
import threading
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional

from src import workspace
from src import config
from src.ingestion import file_registry
from src.ingestion.file_registry import MAIN_SOURCE
from src.ingestion.gdrive_loader import MAIN_ACCOUNT, account_kwargs

logger = logging.getLogger(__name__)

DRIVE, LOCAL = "drive", "local"

# Formats read in a folder of this computer (the same as an import)
LOCAL_FORMATS = {".pdf": "pdf", ".docx": "docx", ".pptx": "pptx", ".txt": "txt", ".md": "md"}
# Folders never worth reading: hidden ones ("."), tools, system
SKIPPED_DIRS = {"node_modules", "__pycache__", "venv", ".venv", "$recycle.bin", "system volume information",
                "appdata", "windows", "program files", "program files (x86)"}
# A folder bigger than this is probably not a course folder (a whole disk, a home folder)
MAX_LOCAL_FILES = 2000

_DRIVE_FOLDER_ID = re.compile(r"(?:folders/|[?&]id=)([A-Za-z0-9_-]{10,})")


class ComputerOwnerOnly(PermissionError):
    """The folders of this computer are read by its owner's account only (the first one, src/workspace.py)."""


def _computer_owner_only() -> None:
    if not workspace.is_local():
        raise ComputerOwnerOnly("Only the account of this computer's owner can add its folders.")


class SourceError(ValueError):
    """A source that cannot be added or read: the message is shown as it is."""


@dataclass
class Source:
    id: str
    kind: str          # "drive" | "local"
    name: str
    location: str      # Drive folder id, or absolute path of the folder
    main: bool = False
    account: str = MAIN_ACCOUNT   # the Google account a Drive folder is read with

    def to_dict(self) -> dict:
        return asdict(self)


def main_source() -> Optional[Source]:
    """The Drive folder of .env: the computer's account only (src/workspace.py)."""
    if not config.GOOGLE_DRIVE_FOLDER_ID or not workspace.is_local():
        return None
    return Source(MAIN_SOURCE, DRIVE, "Google Drive", config.GOOGLE_DRIVE_FOLDER_ID, main=True)


def all_sources() -> list[Source]:
    """The main Drive folder first, then the added ones in the order they were added."""
    with file_registry._connect() as conn:
        rows = conn.execute("SELECT id, kind, name, location, account FROM sources ORDER BY created_at").fetchall()
    main = main_source()
    return ([main] if main else []) + [Source(i, kind, name, location, account=account)
                                       for i, kind, name, location, account in rows]


def get_source(source_id: str) -> Optional[Source]:
    return next((s for s in all_sources() if s.id == source_id), None)


def _unique_name(name: str) -> str:
    # A name is the first folder of its files' paths: no "/" in it
    base = re.sub(r"\s+", " ", name.replace("/", "-").replace("\\", "-")).strip() or "Folder"
    # Nor the name of a folder of the main Drive folder: both would be one folder in the library
    with file_registry._connect() as conn:
        paths = [row[0] for row in conn.execute("SELECT path FROM files WHERE source_id = ?", (MAIN_SOURCE,))]
    taken = {s.name.lower() for s in all_sources()} | {p.split("/")[0].lower() for p in paths if "/" in p}
    candidate, n = base, 2
    while candidate.lower() in taken:
        candidate, n = f"{base} ({n})", n + 1
    return candidate


def _save(kind: str, name: str, location: str, account: str = MAIN_ACCOUNT) -> Source:
    source = Source(f"{kind}-{uuid.uuid4().hex[:10]}", kind, _unique_name(name), location, account=account)
    with file_registry._connect() as conn:
        conn.execute("INSERT INTO sources (id, kind, name, location, created_at, account) VALUES (?, ?, ?, ?, ?, ?)",
                     (source.id, source.kind, source.name, source.location, time.time(), source.account))
    logger.info(f"Source added: {source.name} ({source.kind})")
    return source


# ─── Google Drive folders ────────────────────────────────

def drive_folder_id(link_or_id: str) -> str:
    """A folder link ("https://drive.google.com/drive/folders/<id>?usp=...") or the id alone."""
    text = (link_or_id or "").strip()
    match = _DRIVE_FOLDER_ID.search(text)
    if match:
        return match.group(1)
    if re.fullmatch(r"[A-Za-z0-9_-]{10,}", text):
        return text
    raise SourceError("This is not a Google Drive folder link: open the folder in Drive and copy its address.")


def add_drive_folder(link_or_id: str, name: Optional[str] = None, account: Optional[str] = None) -> Source:
    """A Drive folder (its link or its id), read with one of the connected Google accounts."""
    from googleapiclient.errors import HttpError

    from src.ingestion import google_accounts
    from src.ingestion.gdrive_loader import FOLDER_MIME, get_drive_service
    account = account or MAIN_ACCOUNT
    if not google_accounts.exists(account):
        raise SourceError("This Google account is not connected to OStudy.")
    folder_id = drive_folder_id(link_or_id)
    if any(s.kind == DRIVE and s.location == folder_id for s in all_sources()):
        raise SourceError("This Drive folder is already one of your sources.")
    try:
        folder = get_drive_service(account).files().get(fileId=folder_id, fields="id, name, mimeType, trashed",
                                                 supportsAllDrives=True).execute()
    except HttpError as e:
        if getattr(e, "status_code", None) in (403, 404) or e.resp.status in (403, 404):
            who = google_accounts.email(account) or "this account"
            raise SourceError(f"Google Drive does not show this folder to {who}: check the link, choose the "
                              "account that owns it, or ask its owner to share it with you.") from e
        raise
    if folder.get("mimeType") != FOLDER_MIME:
        raise SourceError("This link opens a file, not a folder.")
    if folder.get("trashed"):
        raise SourceError("This folder is in the Drive trash.")
    return _save(DRIVE, name or folder["name"], folder_id, account)


# ─── Folders of this computer ────────────────────────────

def _skipped(name: str) -> bool:
    return name.startswith(".") or name.lower() in SKIPPED_DIRS


def _document_format(name: str) -> Optional[str]:
    """The format of a document OStudy reads; None for anything else, hidden files and Office's lock files."""
    if name.startswith(("~$", ".")):
        return None
    return LOCAL_FORMATS.get(Path(name).suffix.lower())


def add_local_folder(path: str, name: Optional[str] = None) -> Source:
    _computer_owner_only()
    folder = Path(os.path.expandvars(os.path.expanduser((path or "").strip().strip('"')))).resolve()
    if not str(path or "").strip() or not folder.is_dir():
        raise SourceError("This folder does not exist on this computer.")
    if folder.parent == folder:
        raise SourceError("A whole disk is too big: choose the folder of your courses.")
    for source in all_sources():
        if source.kind != LOCAL:
            continue
        other = Path(source.location)
        if folder == other or other in folder.parents or folder in other.parents:
            raise SourceError(f"This folder is already read, inside or around \"{source.name}\".")
    if not os.access(folder, os.R_OK):
        raise SourceError("OStudy cannot read this folder (permissions).")
    return _save(LOCAL, name or folder.name, str(folder))


def local_id(source_id: str, relative_path: str) -> str:
    return "local-" + hashlib.sha1(f"{source_id}\n{relative_path}".encode("utf-8")).hexdigest()[:24]


def _list_local(source: Source) -> list[dict]:
    base = Path(source.location)
    if not base.is_dir():
        raise SourceError(f"The folder {base} is no longer on this computer.")
    files = []
    for root, dirs, names in os.walk(base):
        dirs[:] = sorted(d for d in dirs if not _skipped(d))
        for name in sorted(names):
            fmt = _document_format(name)
            if fmt is None:
                continue
            full = Path(root) / name
            try:
                stat = full.stat()
            except OSError:
                continue
            relative = full.relative_to(base).as_posix()
            files.append({"id": local_id(source.id, relative), "name": name, "path": f"{source.name}/{relative}",
                          "format": fmt, "modifiedTime": f"{int(stat.st_mtime)}-{stat.st_size}",
                          "mimeType": None, "source_id": source.id})
            if len(files) > MAX_LOCAL_FILES:
                raise SourceError(f"More than {MAX_LOCAL_FILES} documents in {base}: choose the folder of your "
                                  "courses rather than a whole drive or home folder.")
    return files


def local_file(source: Source, path: str) -> Path:
    """Where a file of a folder source is on disk; never outside that folder."""
    base = Path(source.location).resolve()
    relative = path[len(source.name) + 1:] if path.startswith(f"{source.name}/") else path
    full = (base / relative).resolve()
    if base not in full.parents:
        raise SourceError("This file is outside its folder.")
    return full


# ─── Imports of another account ──────────────────────────
# The computer's account sends its imports to its Drive folder (.env). Another
# account has none: its files are kept in its own folder, data/users/<id>/imports,
# read like a folder of this computer (src/workspace.py).

IMPORTS_NAME = "Imported files"


def imports_source() -> Source:
    folder = workspace.folder() / "imports"
    folder.mkdir(parents=True, exist_ok=True)
    existing = next((s for s in all_sources() if s.kind == LOCAL and Path(s.location) == folder), None)
    return existing or _save(LOCAL, IMPORTS_NAME, str(folder))


def store_import(file_bytes: bytes, file_name: str) -> dict:
    """Writes an imported file in the account's folder; its meta as a sync would list it."""
    source = imports_source()
    base = Path(source.location)
    clean = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", Path(file_name).name).strip(" .") or "document"
    stem, suffix = Path(clean).stem, Path(clean).suffix
    target, n = base / clean, 2
    while target.exists():
        target, n = base / f"{stem} ({n}){suffix}", n + 1
    target.write_bytes(file_bytes)
    stat = target.stat()
    relative = target.relative_to(base).as_posix()
    return {"id": local_id(source.id, relative), "name": target.name, "path": f"{source.name}/{relative}",
            "format": _document_format(target.name) or suffix.lower().strip("."),
            "modifiedTime": f"{int(stat.st_mtime)}-{stat.st_size}", "mimeType": None, "source_id": source.id}


# ─── Reading ─────────────────────────────────────────────

def list_files(source: Source) -> list[dict]:
    """The documents of a source, in the format of gdrive_loader.list_files_recursive, with their source_id."""
    if source.kind == LOCAL:
        return _list_local(source)
    from src.ingestion.gdrive_loader import list_files_recursive
    files = list_files_recursive(source.location, **account_kwargs(source.account))
    for f in files:
        f["source_id"] = source.id
        if not source.main:
            f["path"] = f"{source.name}/{f['path']}"
    return files


def read_bytes(meta: dict) -> bytes:
    """
    Content of a file (meta as listed, or from the registry): from the disk for
    a folder of this computer, else from Drive through the local cache.
    """
    source = get_source(meta.get("source_id") or MAIN_SOURCE)
    if source is not None and source.kind == LOCAL:
        return local_file(source, meta["path"]).read_bytes()
    from src.ingestion.sync_manager import download_cached
    if source is not None:
        meta = {**meta, **account_kwargs(source.account)}
    return download_cached(meta)


def browse(path: Optional[str] = None) -> dict:
    """
    The folders inside a folder of this computer, to choose one: from the home
    folder by default. Only folder names are given, never file contents.
    """
    _computer_owner_only()
    folder = Path(os.path.expanduser(path or "~")).resolve()
    if not folder.is_dir():
        raise SourceError("This folder does not exist on this computer.")
    try:
        children = sorted((c for c in folder.iterdir() if c.is_dir() and not _skipped(c.name)),
                          key=lambda c: c.name.lower())
    except PermissionError as e:
        raise SourceError("OStudy cannot open this folder (permissions).") from e
    documents = sum(1 for c in folder.iterdir() if c.is_file() and _document_format(c.name))
    return {"path": str(folder), "parent": str(folder.parent) if folder.parent != folder else None,
            "folders": [{"name": c.name, "path": str(c)} for c in children][:500], "documents": documents}


def detach(source_id: str) -> Source:
    """
    First step of a removal: the source leaves the list (no sync reads it
    again). Its files and passages are removed by purge().
    """
    source = get_source(source_id)
    if source is None:
        raise SourceError("Unknown source.")
    if source.main:
        raise SourceError("The main Drive folder is set in the server's .env (GOOGLE_DRIVE_FOLDER_ID).")
    with file_registry._connect() as conn:
        conn.execute("DELETE FROM sources WHERE id = ?", (source_id,))
    logger.info(f"Source removed: {source.name}")
    return source


def purge(source_id: str) -> int:
    """
    Second step: the files of a removed source leave the registry and their
    passages the index (the folder itself is not touched). The caller holds
    the sync lock. Returns the number of files removed.
    """
    from src.retrieval.qdrant_store import delete_chunks_by_drive_id
    ids = file_registry.forget_source(source_id)
    for file_id in ids:
        delete_chunks_by_drive_id(file_id)
    logger.info(f"Source {source_id}: {len(ids)} files removed from the index")
    return len(ids)


# ─── Choosing a folder of this computer ──────────────────

class NoFolderDialog(RuntimeError):
    """No window can be opened where the server runs (Docker, remote server): the app's folder browser is used."""


_dialog_lock = threading.Lock()


def pick_folder() -> Optional[str]:
    """
    Opens the system's "choose a folder" window on the computer the server
    runs on, in front of the other windows. The chosen folder, or None if
    the window was closed. One window at a time.
    """
    _computer_owner_only()
    if os.name != "nt" and not os.environ.get("DISPLAY") and sys.platform != "darwin":
        raise NoFolderDialog("no screen")
    try:
        import tkinter
        from tkinter import filedialog
    except ImportError as e:
        raise NoFolderDialog("tkinter is not installed") from e
    if not _dialog_lock.acquire(blocking=False):
        raise SourceError("A folder window is already open: look behind the other windows.")
    try:
        try:
            root = tkinter.Tk()
        except tkinter.TclError as e:
            raise NoFolderDialog(str(e)) from e
        try:
            root.withdraw()
            root.attributes("-topmost", True)
            chosen = filedialog.askdirectory(parent=root, title="Choose a folder of documents for OStudy",
                                             initialdir=str(Path.home()), mustexist=True)
        finally:
            root.destroy()
        return str(Path(chosen).resolve()) if chosen else None
    finally:
        _dialog_lock.release()
