"""
src/retrieval/scope.py

Perimetre de recherche d'une conversation (docs/AUDIT_ET_PLAN.md §13.2) :
une liste d'elements {type, id, name} choisis dans DOCUMENTS ;
  - "file"   : un fichier (id = drive_id) ;
  - "folder" : un dossier (id = son chemin, ex. "S1/IA") ; il est VIVANT :
               ses fichiers sont lus dans le registre au moment de la question.
Liste vide = tous les documents. Sinon la recherche porte UNIQUEMENT sur les
fichiers du perimetre (filtre de charge utile Qdrant sur drive_id).

Un element qui ne peut pas servir (fichier retire, supprime, sans texte ou
encore en indexation) est signale ; si plus aucun fichier ne peut servir,
la recherche porte sur tous les documents et la reponse le dit.
Le type "source" (un dossier Drive, un dossier du PC) viendra avec 5.6.
"""

from dataclasses import dataclass, field
from typing import Optional

from src.ingestion import file_registry, import_queue

MAX_ITEMS = 200
TYPES = ("file", "folder")
READY, PENDING, UNAVAILABLE = "ready", "pending", "unavailable"


class InvalidScope(ValueError):
    """Un element du perimetre ne designe aucun fichier ni dossier connu."""


@dataclass
class ResolvedScope:
    items: list[dict] = field(default_factory=list)     # elements avec status et file_count
    drive_ids: Optional[frozenset] = None               # None = tous les documents
    notice: Optional[str] = None

    @property
    def active(self) -> bool:
        return self.drive_ids is not None

    def summary(self) -> Optional[dict]:
        """Ce que la reponse et l'historique retiennent du perimetre (None = tous les documents)."""
        if not self.items:
            return None
        return {"items": [{k: i[k] for k in ("type", "id", "name")} for i in self.items],
                "file_count": len(self.drive_ids or ()), "searched_all": not self.active, "notice": self.notice}


def _under(path: str, folder: str) -> bool:
    return path.startswith(folder.rstrip("/") + "/")


def folders_of(files: list[dict]) -> set:
    """Tous les dossiers (et sous-dossiers) qui contiennent au moins un fichier."""
    folders = set()
    for f in files:
        parts = f["path"].split("/")[:-1]
        for n in range(1, len(parts) + 1):
            folders.add("/".join(parts[:n]))
    return folders


def validate(items: list[dict]) -> list[dict]:
    """
    Elements a enregistrer : doublons retires, chaque element doit exister
    (fichier du registre ou en cours d'import, dossier contenant des fichiers).
    Le nom est pris dans le registre : il reste affichable si le fichier
    disparait ensuite.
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
    """Fichiers interrogeables du perimetre, au moment de la question."""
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
