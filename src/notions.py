"""
src/notions.py

The notion a passage is about, without a model: its section title, else its
first line when it reads like a slide title (most PDF passages have no
section title), else the file's name. Used to name the topics of the tutor,
the notions of the student's progress and the events of a quiz the same way.
"""

import re


def notion_of(text: str, metadata: dict) -> str:
    title = (metadata.get("section_title") or "").strip()
    if title:
        return title
    first = (text or "").strip().split("\n", 1)[0].strip()
    if 3 <= len(first) <= 70 and re.match(r"[^\W\d_]", first) and not first[0].islower():
        return first
    return (metadata.get("source") or metadata.get("file") or "").rsplit(".", 1)[0]


def notion_of_source(source: dict) -> str:
    """The same, for a cited source (src/generation/citation_guard.py): its excerpt starts the passage."""
    return notion_of(source.get("excerpt") or "", {"section_title": source.get("section_title"),
                                                   "source": source.get("file")})
