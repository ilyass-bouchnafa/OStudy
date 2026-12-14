"""
src/retrieval/named.py

The course or the document a question names ("le cours de ROP", 'the main
ideas of "COURS MEF FIG V17"'), found in the library by the code: the search
is then limited to it. Without it, a question about the exams of one course
was answered from the exam of another, and a document the student owns was
described from imagination (2026-12-14).

A name is looked for only when the question speaks of a course, a document or
an exam, or quotes a name: "c'est quoi un kernel ?" searches everything.
"""

import re
import unicodedata
from difflib import SequenceMatcher
from typing import Optional

from src.retrieval.scope import ResolvedScope, folders_of

_SPEAKS_OF_ONE = re.compile(
    r"\b(?:cours?|courses?|modules?|mati[èe]res?|chapitres?|chapters?|documents?|fichiers?|files?|pdf|polys?|examens?|exams?|"
    r"contr[ôo]les?|partiels?|annales|curso|asignatura|archivo|examen)\b|درس|دروس|مقرر|امتحان", re.IGNORECASE)
_QUOTED = re.compile(r"[\"«“]\s*([^\"»”]{4,120}?)\s*[\"»”]")
# Words of folder and file names that name no course
_COMMON = set("""mod module cours cour course td tp tds tps exam examen examens exams controle controles partiel partiels annale
annales correction corrections corrige exercice exercices qcm resume resumes support chap chapitre chapitres partie intro version
finale final promo tronc commun semestre document documents pdf docx pptx pour des les une sur dans avec de du la le et of the and
ue elective phase fiche fiches cahier question questions reponse reponses sujet sujets bilan synthese banque complete""".split())
_FUZZY = 0.8


def _tokens(text: str) -> list[str]:
    plain = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    return re.findall(r"[^\W_]+", plain)


def _acronyms(name: str) -> set[str]:
    """Capital words of a name ("MOD 7.1 - ROP 1" -> rop): how students call a course."""
    return {t.lower() for t in _tokens(name) if t.isalpha() and t.isupper() and 2 <= len(t) <= 6} - _COMMON


def _words(name: str) -> list[str]:
    """Its meaningful words ("Recherche Opérationnelle")."""
    return [t.lower() for t in _tokens(name) if len(t) >= 5 and t.isalpha() and not t.isupper() and t.lower() not in _COMMON]


def _close(word: str, asked: list[str]) -> bool:
    """The word is in the question, small typing mistakes allowed ("recher opérationnel")."""
    return any(word == a or (len(a) >= 5 and SequenceMatcher(None, word, a).ratio() >= _FUZZY) for a in asked)


def _names(name: str, asked: list[str]) -> bool:
    words = _words(name)
    return bool(_acronyms(name) & set(asked)) or (bool(words) and all(_close(w, asked) for w in words))


def _quoted_files(quote: str, files: list[dict]) -> list[dict]:
    """The files a quoted title designates, even cut ("COURS MEF FIG V" for "…PARTIE 1 V17")."""
    wanted = [t.lower() for t in _tokens(quote)]
    if not wanted:
        return []

    def score(f):
        stem = [t.lower() for t in _tokens(f["name"].rsplit(".", 1)[0])]
        return sum(any(t == s or (len(w := t) < 3 and s.startswith(w)) for s in stem) for t in wanted) / len(wanted)

    scored = [(score(f), f) for f in files]
    best = max((s for s, _ in scored), default=0)
    return [f for s, f in scored if s == best] if best >= 0.75 else []


# "cours de se", "examen d'ia": two small letters are a course's name only there
_SHORT_NAME = re.compile(r"\b(?:cours?|modules?|mati[èe]re|examens?|contr[ôo]les?|partiels?|course|exams?|curso|examen)\s+(?:de\s+|d['’]\s*|en\s+|of\s+|in\s+)"
                         r"([a-z]{2})\b", re.IGNORECASE)


def _asked(question: str) -> list[str]:
    """Its words; "se" and "ia" in small letters are words of the sentence ("pour se cours" found the course "SE")."""
    short = {m.lower() for m in _SHORT_NAME.findall(question)}
    return [t.lower() for t in _tokens(question) if t.lower() not in _COMMON and (len(t) > 2 or t.isupper() or t.lower() in short)]


def find(question: str, files: Optional[list[dict]] = None) -> Optional[ResolvedScope]:
    """The scope the question names (folders, then files outside them), or None."""
    quotes = _QUOTED.findall(question)
    if not quotes and not _SPEAKS_OF_ONE.search(question):
        return None
    if files is None:
        from src.ingestion import file_registry
        files = [f for f in file_registry.list_files() if f["status"] == file_registry.INDEXED]
    for quote in quotes:
        found = _quoted_files(quote, files)
        if found and len(found) <= 5:
            return _scope([], found)
    asked = _asked(question)
    matched = sorted(f for f in folders_of(files) if _names(f.rsplit("/", 1)[-1], asked))
    folders = [f for f in matched if not any(f.startswith(other + "/") for other in matched)]
    inside = [f for f in files if any(f["path"].startswith(folder + "/") for folder in folders)]
    covered = {f["drive_id"] for f in inside}
    alone = [f for f in files if f["drive_id"] not in covered and _names(f["name"].rsplit(".", 1)[0], asked)]
    return _scope(folders, alone, inside) if folders or alone else None


def _scope(folders: list[str], files: list[dict], inside: tuple = ()) -> ResolvedScope:
    items = [{"type": "folder", "id": f, "name": f.rsplit("/", 1)[-1]} for f in folders]
    items += [{"type": "file", "id": f["drive_id"], "name": f["name"]} for f in files]
    return ResolvedScope(items=items, drive_ids=frozenset(f["drive_id"] for f in (*files, *inside)))


def label(scope: ResolvedScope) -> str:
    """What the scope is called in an answer: its first folder or file."""
    name = scope.items[0]["name"] if scope.items else ""
    return re.sub(r"\.\w{2,4}$", "", re.sub(r"^MOD\s*[\d.]+\s*-\s*", "", name)).strip(" -_")


def courses(files: Optional[list[dict]] = None, most: int = 8) -> list[str]:
    """The courses of the library, the fullest first: its first folders, or what is under one that only groups them."""
    if files is None:
        from src.ingestion import file_registry
        files = [f for f in file_registry.list_files() if f["status"] == file_registry.INDEXED]
    counts: dict[str, int] = {}
    for f in files:
        parts = f["path"].split("/")[:-1]
        if not parts:
            continue
        # "S7 - Tronc commun/MOD 7.1 - ROP": the semester names no course
        at = 1 if len(parts) > 1 and not _acronyms(re.sub(r"\bS\d+\b", "", parts[0])) and not _words(parts[0]) else 0
        counts[parts[at]] = counts.get(parts[at], 0) + 1
    names, known = [], set()
    for name in sorted(counts, key=lambda c: (-counts[c], c)):
        if _acronyms(name) & known:             # the same course in two sources ("EFI", "MOD 7.1 - EFI")
            continue
        known |= _acronyms(name)
        names.append(re.sub(r"^MOD\s*[\d.]+\s*-\s*", "", name).strip())
    return names[:most]
