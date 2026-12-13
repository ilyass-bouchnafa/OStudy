"""
src/ingestion/glyphs.py

Characters of the Unicode private use area left by the text layer of PDFs and
slides: bullets and symbols of fonts like Wingdings or Symbol ("\\uf097Nom et
extension", "\\uf0a7 Facultative"). They are glued to words and mean nothing to
the search models.

Measured on 2026-12-13: 747 passages of 6,577 (11%, 48 files) held some. A page
that answers a question scored -0.20 by the reranker with them, 1.65 without.

They are replaced by a space, not translated: the same code is a Greek letter in
Symbol and a bullet in Wingdings ("\\uf06e": "ν" or "■"), and nothing in the text
layer says which font it came from.
"""

import re

_PRIVATE_USE = re.compile(r"[-]+")
_SPACES = re.compile(r"[ \t ]{2,}")


def clean_glyphs(text: str) -> str:
    """The text without private-use characters; the lines and the other characters are kept."""
    if not _PRIVATE_USE.search(text):
        return text
    lines = (_SPACES.sub(" ", _PRIVATE_USE.sub(" ", line)).strip() for line in text.split("\n"))
    return "\n".join(lines)
