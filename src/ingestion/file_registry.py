"""
src/ingestion/file_registry.py

Registry of the indexed Drive files (SQLite, data/file_registry.db).

Why a registry rather than reading Qdrant again?
------------------------------------------------
The sync state ({drive_id: modifiedTime}) and the list of files used to be
rebuilt by scanning ALL the Qdrant chunks (text included), three times per sync
and at each call of /health (every 15 s from the frontend). The registry gives
them in one SQL query, and also remembers what Qdrant cannot know:
  - the files that produce no chunk (scanned PDF without text): status "empty"
    -> no longer downloaded at each sync as long as they do not change;
  - the files in error, with the message (status "error") -> tried again at the
    next sync;
  - the files EXCLUDED by the user (removed from the interface): a separate
    table, ignored by the sync until they are restored (otherwise the automatic
    sync would index them again from Drive within 30 minutes);
  - the past exams: recognized by their name or folder (exam, annale, controle,
    DS, QCM...), or marked by the user (table exam_marks, kept when the file is
    reindexed).

Qdrant stays the source of truth of the chunks; the registry is an index of
files, synchronized again from Qdrant when it is empty (see
sync_manager._reconcile_registry).
"""

import re
import sqlite3
import time
import unicodedata
from contextlib import contextmanager
from pathlib import Path
from typing import Dict, List, Optional

from src import workspace
from src.config import QDRANT_COLLECTION

# One registry per Qdrant collection: the search experiments index into separate
# collections (QDRANT_COLLECTION=driverag_exp_...) without touching the sync
# state of the production collection.
_REGISTRY_NAME = "file_registry.db" if QDRANT_COLLECTION == "driverag" else f"file_registry_{QDRANT_COLLECTION}.db"
DB_PATH = Path(__file__).parent.parent.parent / "data" / _REGISTRY_NAME

INDEXED, EMPTY, ERROR, EXCLUDED = "indexed", "empty", "error", "excluded"


# Source of the files indexed from the Drive folder set in .env (src/ingestion/sources.py)
MAIN_SOURCE = "drive"


@contextmanager
def _connect():
    path = workspace.place(DB_PATH)     # the registry of the current workspace (src/workspace.py)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS files (
                drive_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                path TEXT NOT NULL,
                format TEXT NOT NULL,
                modified_time TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN ('indexed', 'empty', 'error')),
                n_chunks INTEGER NOT NULL DEFAULT 0,
                last_error TEXT,
                updated_at REAL NOT NULL
            )
        """)
        # SHA-256 fingerprint of the content (duplicates at import): column added later,
        # migrated here on existing databases
        columns = {row[1] for row in conn.execute("PRAGMA table_info(files)")}
        if "content_hash" not in columns:
            conn.execute("ALTER TABLE files ADD COLUMN content_hash TEXT")
        # Version of the reading rules (file_router.EXTRACTION_VERSION): a file read by
        # an older version is read again at the next sync.
        # The files indexed before this column existed were read in version 1.
        if "extraction_version" not in columns:
            conn.execute("ALTER TABLE files ADD COLUMN extraction_version INTEGER NOT NULL DEFAULT 1")
        # Source of each file (src/ingestion/sources.py); the files indexed before
        # there were several sources all come from the main Drive folder
        if "source_id" not in columns:
            conn.execute(f"ALTER TABLE files ADD COLUMN source_id TEXT NOT NULL DEFAULT '{MAIN_SOURCE}'")
        # A separate table: the CHECK constraint of the files table does not know this status
        conn.execute("""
            CREATE TABLE IF NOT EXISTS excluded_files (
                drive_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                path TEXT NOT NULL,
                format TEXT NOT NULL,
                excluded_at REAL NOT NULL
            )
        """)
        if "source_id" not in {row[1] for row in conn.execute("PRAGMA table_info(excluded_files)")}:
            conn.execute(f"ALTER TABLE excluded_files ADD COLUMN source_id TEXT NOT NULL DEFAULT '{MAIN_SOURCE}'")
        # Folders indexed besides the main Drive folder: other Drive folders, folders of this computer.
        # Kept with the registry (one base per collection): a test collection has its own sources.
        conn.execute("""CREATE TABLE IF NOT EXISTS sources (
            id TEXT PRIMARY KEY, kind TEXT NOT NULL, name TEXT NOT NULL UNIQUE, location TEXT NOT NULL,
            created_at REAL NOT NULL)""")
        # The Google account a Drive folder is read with (src/ingestion/google_accounts.py)
        if "account" not in {row[1] for row in conn.execute("PRAGMA table_info(sources)")}:
            conn.execute("ALTER TABLE sources ADD COLUMN account TEXT NOT NULL DEFAULT 'main'")
        # Mark of the user: 1 = exam, 0 = not an exam (the name is misleading)
        conn.execute("CREATE TABLE IF NOT EXISTS exam_marks (drive_id TEXT PRIMARY KEY, exam INTEGER NOT NULL)")
        # The course of an exam, chosen by the user: kind "folder" (target = path), "file"
        # (target = drive_id) or "none"; without a row, the folder the exam is in
        conn.execute("CREATE TABLE IF NOT EXISTS exam_courses (drive_id TEXT PRIMARY KEY, kind TEXT NOT NULL, target TEXT)")
        yield conn
        conn.commit()
    finally:
        conn.close()


def record(file_meta: dict, n_chunks: int, content_hash: Optional[str] = None, extraction_version: int = 1) -> None:
    """
    Saves a successful ingestion (file_meta in the format of gdrive_loader: id,
    name, path, format, modifiedTime). 0 chunk = "empty" file.
    content_hash: fingerprint of the indexed content (kept if absent).
    extraction_version: version of the reading rules used (1 if unknown).
    """
    status = INDEXED if n_chunks else EMPTY
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO files (drive_id, name, path, format, modified_time, status, n_chunks, last_error, updated_at,
                               content_hash, extraction_version, source_id)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(drive_id) DO UPDATE SET
                name=excluded.name, path=excluded.path, format=excluded.format, source_id=excluded.source_id,
                modified_time=excluded.modified_time, status=excluded.status,
                n_chunks=excluded.n_chunks, last_error=excluded.last_error,
                updated_at=excluded.updated_at,
                content_hash=COALESCE(excluded.content_hash, files.content_hash),
                extraction_version=excluded.extraction_version
            """,
            (file_meta["id"], file_meta["name"], file_meta["path"], file_meta["format"],
             file_meta.get("modifiedTime", ""), status, n_chunks, None, time.time(), content_hash, extraction_version,
             file_meta.get("source_id") or MAIN_SOURCE),
        )


def record_error(file_meta: dict, error: str) -> None:
    """
    Saves an ingestion failure. The file will be tried again at the next sync; if
    a previous version was indexed, its chunks stay in Qdrant and its number of
    chunks is kept.
    """
    with _connect() as conn:
        conn.execute(
            """
            INSERT INTO files (drive_id, name, path, format, modified_time, status, n_chunks, last_error, updated_at,
                               source_id)
            VALUES (?, ?, ?, ?, ?, 'error', 0, ?, ?, ?)
            ON CONFLICT(drive_id) DO UPDATE SET
                status='error', last_error=excluded.last_error, updated_at=excluded.updated_at
            """,
            (file_meta["id"], file_meta["name"], file_meta["path"], file_meta["format"],
             file_meta.get("modifiedTime", ""), error, time.time(), file_meta.get("source_id") or MAIN_SOURCE),
        )


def remove(drive_id: str) -> None:
    with _connect() as conn:
        conn.execute("DELETE FROM files WHERE drive_id = ?", (drive_id,))


def clear() -> None:
    with _connect() as conn:
        conn.execute("DELETE FROM files")


def sync_state() -> Dict[str, str]:
    """
    {drive_id: modified_time} of the files NOT to process again if they have not
    changed: indexed or empty. The files in error are left out, hence tried again
    at the next sync.
    """
    with _connect() as conn:
        rows = conn.execute("SELECT drive_id, modified_time FROM files WHERE status != 'error'").fetchall()
    return dict(rows)


def read_with_older_rules(version: int, formats) -> set:
    """Indexed or empty files, of these formats, read with reading rules older than version."""
    marks = ",".join("?" * len(formats))
    with _connect() as conn:
        rows = conn.execute(f"SELECT drive_id FROM files WHERE status != 'error' AND format IN ({marks}) "
                            "AND extraction_version < ?", (*formats, version)).fetchall()
    return {row[0] for row in rows}


def set_extraction_version(drive_id: str, version: int) -> None:
    """Read again with the current rules without any change: it is not read again."""
    with _connect() as conn:
        conn.execute("UPDATE files SET extraction_version = ? WHERE drive_id = ?", (version, drive_id))


def exclude(drive_id: str) -> bool:
    """The file leaves the registry and is no longer synchronized. False if it was unknown."""
    with _connect() as conn:
        row = conn.execute("SELECT name, path, format, source_id FROM files WHERE drive_id = ?", (drive_id,)).fetchone()
        if row is None:
            return False
        conn.execute("INSERT OR REPLACE INTO excluded_files (drive_id, name, path, format, excluded_at, source_id) "
                     "VALUES (?, ?, ?, ?, ?, ?)", (drive_id, *row[:3], time.time(), row[3]))
        conn.execute("DELETE FROM files WHERE drive_id = ?", (drive_id,))
    return True


def restore(drive_id: str) -> bool:
    """The file can be synchronized again (reindexed at the next sync). False if it was not excluded."""
    with _connect() as conn:
        return conn.execute("DELETE FROM excluded_files WHERE drive_id = ?", (drive_id,)).rowcount > 0


def excluded_ids() -> set:
    with _connect() as conn:
        return {row[0] for row in conn.execute("SELECT drive_id FROM excluded_files")}


def known_ids(source_id: Optional[str] = None) -> set:
    """All the known files (of one source if given), whatever their status (detection of deletions)."""
    with _connect() as conn:
        if source_id is None:
            return {row[0] for row in conn.execute("SELECT drive_id FROM files")}
        return {row[0] for row in conn.execute("SELECT drive_id FROM files WHERE source_id = ?", (source_id,))}


def forget_source(source_id: str) -> List[str]:
    """A source is removed: its files leave the registry (and its exclusions). Returns their ids."""
    with _connect() as conn:
        ids = [row[0] for row in conn.execute("SELECT drive_id FROM files WHERE source_id = ?", (source_id,))]
        conn.execute("DELETE FROM files WHERE source_id = ?", (source_id,))
        conn.execute("DELETE FROM excluded_files WHERE source_id = ?", (source_id,))
    return ids


def source_counts() -> Dict[str, int]:
    """{source_id: indexed files}"""
    with _connect() as conn:
        return dict(conn.execute("SELECT source_id, COUNT(*) FROM files WHERE status = 'indexed' GROUP BY source_id"))


def list_files() -> List[dict]:
    """
    Known files, sorted by path, for /files; the excluded ones at the end (status "excluded").
    exam: past exam (the user's mark, else its name); exam_marked: the mark (None = from the name).
    """
    with _connect() as conn:
        rows = conn.execute(
            "SELECT drive_id, name, path, format, status, n_chunks, last_error, source_id FROM files ORDER BY path"
        ).fetchall()
        excluded = conn.execute("SELECT drive_id, name, path, format, source_id FROM excluded_files ORDER BY path"
                                ).fetchall()
        marks = _exam_marks(conn)
        links = _exam_courses(conn)
    keys = ("drive_id", "name", "path", "format", "status", "n_chunks", "last_error", "source_id")
    files = ([dict(zip(keys, row, strict=True)) for row in rows]
             + [{"drive_id": d, "name": n, "path": p, "format": f, "status": EXCLUDED, "n_chunks": 0, "last_error": None,
                 "source_id": src} for d, n, p, f, src in excluded])
    names = {f["drive_id"]: f["name"] for f in files}
    for f in files:
        f["exam_marked"] = marks.get(f["drive_id"])
        f["exam"] = f["exam_marked"] if f["exam_marked"] is not None else looks_like_exam(f["path"])
        f["exam_for"], f["exam_for_auto"] = (_course_of(f, links.get(f["drive_id"]), names) if f["exam"]
                                             else (None, False))
        f["exam_folder"] = default_course(f["path"]) if f["exam"] else None
    return files


# ─── Past exams ──────────────────────────────────────────

# Words of a file or folder name that mean "exam" (without accents, lowercase)
EXAM_WORDS = {"exam", "exams", "examen", "examens", "annale", "annales", "controle", "controles", "ds", "qcm",
              "rattrapage", "partiel", "partiels", "final-exam", "midterm"}


def looks_like_exam(path: str) -> bool:
    """"Annales/DS1 2024.pdf", "QCM_VF_Systeme.pdf" -> True ; "Cours Final.pdf" -> False."""
    plain = unicodedata.normalize("NFKD", path or "").encode("ascii", "ignore").decode().lower()
    words = set(re.split(r"[^a-z]+", re.sub(r"\.[a-z0-9]+$", "", plain)))
    return bool(words & EXAM_WORDS) or bool(re.search(r"(?:^|[^a-z])ds\d", plain))


def _exam_marks(conn) -> Dict[str, bool]:
    return {d: bool(e) for d, e in conn.execute("SELECT drive_id, exam FROM exam_marks")}


def set_exam(drive_id: str, exam: Optional[bool]) -> None:
    """Marks a file as an exam (True), not an exam (False), or from its name (None)."""
    with _connect() as conn:
        if exam is None:
            conn.execute("DELETE FROM exam_marks WHERE drive_id = ?", (drive_id,))
        else:
            conn.execute("INSERT INTO exam_marks VALUES (?, ?) ON CONFLICT(drive_id) DO UPDATE SET exam = excluded.exam",
                         (drive_id, int(exam)))


def _exam_courses(conn) -> Dict[str, tuple]:
    return {d: (k, t) for d, k, t in conn.execute("SELECT drive_id, kind, target FROM exam_courses")}


def default_course(path: str) -> Optional[str]:
    """The folder an exam is filed in: "SE/QCM.pdf" -> "SE" ; "SE/Annales/DS1.pdf" -> "SE" (a folder
    of exams groups them, the course is above it) ; at the root, or in a folder of exams at the root -> None."""
    folders = (path or "").split("/")[:-1]
    while folders and looks_like_exam(folders[-1]):
        folders.pop()
    return "/".join(folders) or None


def _course_of(f: dict, link: Optional[tuple], names: Dict[str, str]) -> tuple:
    """({"type", "id", "name"} or None, chosen automatically)."""
    if link is None:
        folder = default_course(f["path"])
        return ({"type": "folder", "id": folder, "name": folder.rsplit("/", 1)[-1]} if folder else None), True
    kind, target = link
    if kind == "folder":
        return {"type": "folder", "id": target, "name": target.rsplit("/", 1)[-1]}, False
    if kind == "file" and target in names:
        return {"type": "file", "id": target, "name": names[target]}, False
    return None, False


def set_exam_course(drive_id: str, kind: Optional[str], target: Optional[str] = None) -> None:
    """The course of an exam: kind "folder" / "file" (target), "none" (no course), None (its folder)."""
    with _connect() as conn:
        if kind is None:
            conn.execute("DELETE FROM exam_courses WHERE drive_id = ?", (drive_id,))
        else:
            conn.execute("INSERT INTO exam_courses VALUES (?, ?, ?) ON CONFLICT(drive_id) DO UPDATE SET "
                         "kind = excluded.kind, target = excluded.target", (drive_id, kind, target))


def exams_for(course_ids: set, files: Optional[List[dict]] = None) -> set:
    """The indexed exams whose course holds one of these files (its folder, or the file itself)."""
    files = files if files is not None else list_files()
    paths = {f["drive_id"]: f["path"] for f in files if f["drive_id"] in course_ids}
    found = set()
    for f in files:
        course = f.get("exam_for")
        if not (f["exam"] and f["status"] == INDEXED and course):
            continue
        if (course["type"] == "file" and course["id"] in course_ids) or (
                course["type"] == "folder"
                and any(p.startswith(course["id"].rstrip("/") + "/") for p in paths.values())):
            found.add(f["drive_id"])
    return found


def exam_ids(among: Optional[set] = None) -> set:
    """The indexed past exams (among the given files, if any)."""
    return {f["drive_id"] for f in list_files()
            if f["exam"] and f["status"] == INDEXED and (among is None or f["drive_id"] in among)}


def get_file(drive_id: str) -> Optional[dict]:
    """A file of the registry (excluded ones left out), to serve it to the viewer; None if it is unknown."""
    with _connect() as conn:
        row = conn.execute("SELECT drive_id, name, path, format, modified_time, status, source_id FROM files "
                           "WHERE drive_id = ?", (drive_id,)).fetchone()
    keys = ("drive_id", "name", "path", "format", "modified_time", "status", "source_id")
    return dict(zip(keys, row, strict=True)) if row else None


def find_by_hash(content_hash: str) -> Optional[dict]:
    """A file already indexed (or empty) with exactly this content, to report a duplicate."""
    with _connect() as conn:
        row = conn.execute("SELECT drive_id, name, path FROM files WHERE content_hash = ? AND status != 'error' "
                           "ORDER BY path LIMIT 1", (content_hash,)).fetchone()
    return dict(zip(("drive_id", "name", "path"), row, strict=True)) if row else None


def missing_hashes() -> List[dict]:
    """Files indexed before the content fingerprint existed (to complete from the local cache)."""
    with _connect() as conn:
        rows = conn.execute("SELECT drive_id, modified_time FROM files WHERE content_hash IS NULL "
                            "AND status != 'error'").fetchall()
    return [{"drive_id": d, "modified_time": m} for d, m in rows]


def set_hash(drive_id: str, content_hash: str) -> None:
    with _connect() as conn:
        conn.execute("UPDATE files SET content_hash = ? WHERE drive_id = ?", (content_hash, drive_id))


def count_indexed() -> int:
    """Files that have chunks in the index (including a previous version of a file in error)."""
    with _connect() as conn:
        return conn.execute("SELECT COUNT(*) FROM files WHERE n_chunks > 0").fetchone()[0]


def is_empty() -> bool:
    with _connect() as conn:
        return conn.execute("SELECT COUNT(*) FROM files").fetchone()[0] == 0
