"""
src/retrieval/scope.py

Search scope of a conversation:
a list of items {type, id, name} chosen in DOCUMENTS;
  - "file"  : a file (id = drive_id);
  - "folder": a folder (id = its path, e.g. "S1/IA"); it is LIVE: its files
              are read in the registry when the question is asked.
Empty list = all the documents. Otherwise the search covers ONLY the files of
the scope (Qdrant payload filter on drive_id).

An item that cannot be used (file removed, deleted, without text or still
being indexed) is reported; if no file at all can be used, the search covers
all the documents and the answer says so.
"""

from dataclasses import dataclass, field
from typing import Optional

from src.ingestion import file_registry, import_queue

MAX_ITEMS = 200
READY, PENDING, UNAVAILABLE = "ready", "pending", "unavailable"


class InvalidScope(ValueError):
    """An item of the scope designates no known file or folder."""


@dataclass
class ResolvedScope:
    items: list[dict] = field(default_factory=list)     # items with status and file_count
    drive_ids: Optional[frozenset] = None               # None = all the documents
    notice: Optional[str] = None

    @property
    def active(self) -> bool:
        return self.drive_ids is not None

    def summary(self) -> Optional[dict]:
        """What the answer and the history keep of the scope (None = all the documents)."""
        if not self.items:
            return None
        return {"items": [{k: i[k] for k in ("type", "id", "name")} for i in self.items],
                "file_count": len(self.drive_ids or ()), "searched_all": not self.active, "notice": self.notice}


def _under(path: str, folder: str) -> bool:
    return path.startswith(folder.rstrip("/") + "/")


def folders_of(files: list[dict]) -> set:
    """All the folders (and subfolders) that hold at least one file."""
    folders = set()
    for f in files:
        parts = f["path"].split("/")[:-1]
        for n in range(1, len(parts) + 1):
            folders.add("/".join(parts[:n]))
    return folders


def validate(items: list[dict]) -> list[dict]:
    """
    Items to save: duplicates removed, each item must exist (file of the
    registry or being imported, folder holding files). The name is taken from
    the registry: it can still be displayed if the file disappears later.
    """
    if len(items) > MAX_ITEMS:
        raise InvalidScope(f"{MAX_ITEMS} documents or folders at most")
    files = {f["drive_id"]: f for f in file_registry.list_files() + import_queue.pending_files()}
    folders = folders_of(list(files.values()))
    clean, seen = [], set()
    for item in items:
        kind, key = item["type"], item["id"]
        if (kind, key) in seen:
            continue
        seen.add((kind, key))
        if kind == "file":
            if key not in files:
                raise InvalidScope(f"Unknown document: {key}")
            clean.append({"type": kind, "id": key, "name": files[key]["name"]})
        elif kind == "folder":
            if key not in folders:
                raise InvalidScope(f"Unknown folder: {key}")
            clean.append({"type": kind, "id": key, "name": key.rsplit("/", 1)[-1]})
        else:
            raise InvalidScope(f"Unknown scope type: {kind}")
    return clean


def resolve(items: list[dict]) -> ResolvedScope:
    """Files of the scope that can be searched, when the question is asked."""
    if not items:
        return ResolvedScope()
    registry = file_registry.list_files()
    indexed = {f["drive_id"]: f for f in registry if f["status"] == file_registry.INDEXED}
    pending = {f["drive_id"]: f for f in import_queue.pending_files()}
    ids, resolved, waiting, gone = set(), [], [], []
    for item in items:
        if item["type"] == "file":
            matched = [item["id"]] if item["id"] in indexed else []
            is_pending = item["id"] in pending
        else:
            matched = [d for d, f in indexed.items() if _under(f["path"], item["id"])]
            is_pending = any(_under(f["path"], item["id"]) for f in pending.values())
        status = READY if matched else PENDING if is_pending else UNAVAILABLE
        ids.update(matched)
        resolved.append({**item, "status": status, "file_count": len(matched)})
        if status == PENDING:
            waiting.append(item["name"])
        elif status == UNAVAILABLE:
            gone.append(item["name"])

    notes = []
    if waiting:
        notes.append(f"{', '.join(waiting)} {'is' if len(waiting) == 1 else 'are'} still being indexed")
    if gone:
        notes.append(f"{', '.join(gone)} cannot be searched (removed from your documents or without text)")
    if not ids:
        notice = (("; ".join(notes) + ": ") if notes else "") + "all your documents were searched instead."
        return ResolvedScope(items=resolved, drive_ids=None, notice=notice[0].upper() + notice[1:])
    notice = ("; ".join(notes) + ", so not used for this answer.") if notes else None
    return ResolvedScope(items=resolved, drive_ids=frozenset(ids), notice=notice[0].upper() + notice[1:] if notice else None)
