"""
scripts/backup.py

A copy of everything OStudy keeps, to put somewhere safe: the SQLite databases
of data/ (accounts, settings and keys, conversations, file registries…),
copied with SQLite's own backup so a database in use is still whole, the
other files of data/ (encryption key, photos), and a snapshot of each Qdrant
collection (the index of the courses of each account).

    python scripts/backup.py                    # into backups/ostudy-<date>-<time>/
    python scripts/backup.py --out D:/Saves     # somewhere else
    python scripts/backup.py --no-qdrant        # the files only

Left out: the Drive cache (downloaded again when needed) and older copies.
The copy holds the key that decrypts the saved API keys, and every account:
keep it as private as the computer itself.

Restoring: stop OStudy, put the data/ folder of the copy in place of data/,
then give each snapshot back to Qdrant, for example
    curl -X POST "http://localhost:6333/collections/<name>/snapshots/upload?priority=snapshot"
         -F "snapshot=@qdrant/<name>.snapshot"
"""

from __future__ import annotations

import argparse
import shutil
import sqlite3
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

SKIPPED_DIRS = {"drive_cache", "backups"}
SQLITE_HEADER = b"SQLite format 3\x00"
TIMEOUT_S = 600


def _is_sqlite(path: Path) -> bool:
    try:
        with path.open("rb") as f:
            return f.read(16) == SQLITE_HEADER
    except OSError:
        return False


def copy_data(data: Path, out: Path) -> dict:
    """data/ into out/, databases through SQLite's backup. Returns what was copied."""
    counts = {"databases": 0, "files": 0}
    for source in sorted(data.rglob("*")):
        relative = source.relative_to(data)
        if any(part in SKIPPED_DIRS for part in relative.parts) or not source.is_file():
            continue
        if source.name.endswith(("-wal", "-shm", "-journal")):
            continue                                  # folded into the copy by the backup below
        target = out / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if _is_sqlite(source):
            with closing(sqlite3.connect(source)) as src, closing(sqlite3.connect(target)) as dst:
                src.backup(dst)
            counts["databases"] += 1
        else:
            shutil.copy2(source, target)
            counts["files"] += 1
    return counts


def snapshot_qdrant(url: str, out: Path) -> list[str]:
    """One snapshot per collection, downloaded, then removed from Qdrant's disk."""
    url = url.rstrip("/")
    collections = [c["name"] for c in requests.get(f"{url}/collections", timeout=30).json()["result"]["collections"]]
    out.mkdir(parents=True, exist_ok=True)
    saved = []
    for name in collections:
        made = requests.post(f"{url}/collections/{name}/snapshots", timeout=TIMEOUT_S)
        made.raise_for_status()
        snapshot = made.json()["result"]["name"]
        with requests.get(f"{url}/collections/{name}/snapshots/{snapshot}", stream=True, timeout=TIMEOUT_S) as r:
            r.raise_for_status()
            with (out / f"{name}.snapshot").open("wb") as f:
                for block in r.iter_content(1 << 20):
                    f.write(block)
        requests.delete(f"{url}/collections/{name}/snapshots/{snapshot}", timeout=60)
        saved.append(name)
    return saved


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[1])
    parser.add_argument("--out", type=Path, default=ROOT / "backups", help="folder of the copies (default: backups/)")
    parser.add_argument("--data", type=Path, default=ROOT / "data")
    parser.add_argument("--no-qdrant", action="store_true", help="leave out the index of the courses")
    args = parser.parse_args(argv)

    target = args.out / f"ostudy-{datetime.now():%Y%m%d-%H%M%S}"
    counts = copy_data(args.data, target / "data")
    print(f"{counts['databases']} databases and {counts['files']} other files copied")
    if not args.no_qdrant:
        from src import config
        try:
            names = snapshot_qdrant(config.QDRANT_URL, target / "qdrant")
        except requests.RequestException as e:
            print(f"Qdrant could not be saved ({type(e).__name__}): is it running? The files are saved.")
            return 1
        print(f"{len(names)} Qdrant collections saved: {', '.join(names) or 'none'}")
    print(f"Backup in {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
