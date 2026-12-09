"""
Notes taken on a piece of a course, kept so that a full summary, revision
sheet or mind map of the same course does not read it again. A piece is
known by a fingerprint of its text: a changed file gives new pieces, whose
notes are taken again; old notes are never wrong, only unused.
"""

import json
import sqlite3
import time
from contextlib import contextmanager
from typing import Optional

from src import workspace
from src.config import ROOT_DIR

DB_PATH = ROOT_DIR / "data" / "digests.db"


@contextmanager
def _connect():
    path = workspace.place(DB_PATH)     # the notes of the current workspace (src/workspace.py)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    try:
        conn.execute("CREATE TABLE IF NOT EXISTS digests (key TEXT PRIMARY KEY, notes TEXT NOT NULL, created REAL NOT NULL)")
        yield conn
        conn.commit()
    finally:
        conn.close()


def get(key: str) -> Optional[list]:
    with _connect() as conn:
        row = conn.execute("SELECT notes FROM digests WHERE key = ?", (key,)).fetchone()
    return json.loads(row[0]) if row else None


def known(keys: list[str]) -> set:
    if not keys:
        return set()
    with _connect() as conn:
        marks = ",".join("?" * len(keys))
        return {k for (k,) in conn.execute(f"SELECT key FROM digests WHERE key IN ({marks})", keys)}


def put(key: str, notes: list) -> None:
    with _connect() as conn:
        conn.execute("INSERT OR REPLACE INTO digests VALUES (?, ?, ?)",
                     (key, json.dumps(notes, ensure_ascii=False), time.time()))
