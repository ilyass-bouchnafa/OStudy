"""scripts/backup.py: the databases copied whole, the cache left out, one snapshot per Qdrant collection."""
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import backup  # noqa: E402


def _db(path: Path, rows: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("CREATE TABLE t (n INTEGER)")
        conn.executemany("INSERT INTO t VALUES (?)", [(i,) for i in range(rows)])


def test_every_database_and_file_is_copied_but_the_drive_cache(tmp_path):
    data = tmp_path / "data"
    _db(data / "accounts.db", 3)
    _db(data / "users" / "a1b2c3d4e5" / "conversations.db", 5)
    (data / "secret.key").write_bytes(b"key")
    (data / "avatars").mkdir()
    (data / "avatars" / "me.png").write_bytes(b"png")
    (data / "drive_cache").mkdir()
    (data / "drive_cache" / "course.pdf").write_bytes(b"pdf")

    counts = backup.copy_data(data, tmp_path / "out")

    assert counts == {"databases": 2, "files": 2}
    with closing(sqlite3.connect(tmp_path / "out" / "users" / "a1b2c3d4e5" / "conversations.db")) as conn:
        assert conn.execute("SELECT COUNT(*) FROM t").fetchone()[0] == 5
    assert (tmp_path / "out" / "secret.key").read_bytes() == b"key"
    assert (tmp_path / "out" / "avatars" / "me.png").exists()
    assert not (tmp_path / "out" / "drive_cache").exists()
    assert not list((tmp_path / "out").glob("*-wal"))


class _Reply:
    def __init__(self, payload=None, body=b""):
        self.payload, self.body = payload, body

    def json(self):
        return self.payload

    def raise_for_status(self):
        pass

    def iter_content(self, size):
        yield self.body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def test_each_collection_is_snapshotted_downloaded_then_removed_from_qdrant(tmp_path, monkeypatch):
    calls = []

    def get(url, **kwargs):
        calls.append(("GET", url))
        if url.endswith("/collections"):
            return _Reply({"result": {"collections": [{"name": "courses"}, {"name": "courses__a1b2c3d4e5"}]}})
        return _Reply(body=b"snapshot of " + url.split("/")[-3].encode())

    def post(url, **kwargs):
        calls.append(("POST", url))
        return _Reply({"result": {"name": "snap-1"}})

    monkeypatch.setattr(backup.requests, "get", get)
    monkeypatch.setattr(backup.requests, "post", post)
    monkeypatch.setattr(backup.requests, "delete", lambda url, **k: calls.append(("DELETE", url)))

    saved = backup.snapshot_qdrant("http://qdrant:6333/", tmp_path / "qdrant")

    assert saved == ["courses", "courses__a1b2c3d4e5"]
    assert (tmp_path / "qdrant" / "courses__a1b2c3d4e5.snapshot").read_bytes() == b"snapshot of courses__a1b2c3d4e5"
    assert ("DELETE", "http://qdrant:6333/collections/courses/snapshots/snap-1") in calls
