"""
The course a past exam is for, suggested from its words.

An exam uses the distinctive words of its course (inode, FAT, ntic...): each
folder's vocabulary, weighted by how rare a word is in the library (TF-IDF),
is compared with the exam's. Only a suggestion, shown when the user links an
exam to its course: on the library it was measured on, the OS folder scored
far above the others, but one OS chapter alone scored below files of other
subjects, so the user confirms.
"""

import math
import re
import unicodedata
from collections import Counter
from typing import Optional

from src.ingestion import file_registry
from src.retrieval import qdrant_store

# No folder is suggested below this (the exam's words are not those of any course),
# nor when the best folder does not lead the next one by this much (measured: the
# OS true/false exam -> its folder 0.149, the next folder 0.068)
MIN_SIMILARITY = 0.05
MIN_LEAD = 1.5


def words(text: str) -> list[str]:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.findall(r"[a-z][a-z0-9]{2,}", plain)


def _vector(counts: Counter, idf: dict) -> dict:
    vector = {w: (1 + math.log(c)) * idf[w] for w, c in counts.items() if w in idf}
    norm = math.sqrt(sum(x * x for x in vector.values())) or 1.0
    return {w: x / norm for w, x in vector.items()}


def _cosine(a: dict, b: dict) -> float:
    if len(a) > len(b):
        a, b = b, a
    return sum(x * b.get(w, 0.0) for w, x in a.items())


def folder_scores(exam_id: str) -> list[tuple[str, float]]:
    """(folder, similarity with the exam), best first: every folder holding course files."""
    files = [f for f in file_registry.list_files() if f["status"] == file_registry.INDEXED]
    courses = [f for f in files if not f["exam"]]
    counts = {f["drive_id"]: Counter(w for c in qdrant_store.get_file_chunks([f["drive_id"]]) for w in words(c["text"]))
              for f in courses + [f for f in files if f["drive_id"] == exam_id]}
    if exam_id not in counts or not courses:
        return []
    df = Counter(w for c in counts.values() for w in c)
    idf = {w: math.log(len(counts) / d) for w, d in df.items()}
    exam = _vector(counts[exam_id], idf)
    folders: dict[str, Counter] = {}
    for f in courses:
        parts = f["path"].split("/")[:-1]
        for n in range(1, len(parts) + 1):
            folders.setdefault("/".join(parts[:n]), Counter()).update(counts[f["drive_id"]])
    return sorted(((folder, _cosine(_vector(c, idf), exam)) for folder, c in folders.items()),
                  key=lambda x: -x[1])


def suggest_course(exam_id: str) -> Optional[dict]:
    """{"type": "folder", "id", "name", "score"} or None when no folder is close enough."""
    scores = folder_scores(exam_id)
    if not scores or scores[0][1] < MIN_SIMILARITY:
        return None
    folder, score = scores[0]
    # A folder and its sub-folders share their words: the lead is over the other subjects
    others = [s for f, s in scores[1:] if not (f.startswith(folder + "/") or folder.startswith(f + "/"))]
    if others and score < MIN_LEAD * others[0]:
        return None
    return {"type": "folder", "id": folder, "name": folder.rsplit("/", 1)[-1], "score": round(score, 3)}
