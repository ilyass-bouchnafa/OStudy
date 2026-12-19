"""
src/notions.py

The notions a course document teaches, and the notion of each passage.

notion_of: a passage's own heading, without a model (its section title, else
its first line when it reads like a slide title, else the file's name). It
names the topic of a tutor answer.

document_notions: the notions of a whole document, for the student's progress.
The headings alone gave 1,784 "notions" for 198 documents on 2026-12-13, many
of them page headers ("Page 1 sur 4 TP ÉLÉMENTS FINIS Phase 2") or file names.
At indexing, a model reads the outline of the document (one line per page) and
names 1 to 20 notions, each with the page where it starts; every passage then
belongs to the notion its page falls in. Without a model (no key, quota used
up, tests), the cleaned headings are used, at most 20 per document.

How they were found ("method"): "model"; "empty" when there was nothing a model
could name (no heading, e.g. a handwritten correction, or the model found no
notion): final too, the file's name stands in; "headings" when
the model could not be asked (to do again).
"""

import logging
import re
from typing import Optional

logger = logging.getLogger(__name__)

MAX_NOTIONS = 20
OUTLINE_LINES = 150         # pages read by the model, at most
OUTLINE_LINE_CHARS = 90
# Set to False by the tests and when no model should be called while indexing
WITH_MODEL = True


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


# ─── The notions of a document ───────────────────────────

_PAGE_HEADER = re.compile(r"^\s*(?:page|p\.?)\s*\d+\s*(?:sur|of|/|de)\s*\d+\s*", re.IGNORECASE)
_SCHOOL_YEAR = re.compile(r"\b(?:19|20)\d{2}\s*[-–/]\s*(?:19|20)?\d{2}\b")
# An animated slide: its title, then the labels of the drawing ("…en profondeur12345671Pile4")
_GLUED_LABELS = re.compile(r"(?<=[a-zà-ÿ])\s*\d{3,}\w*$")
_TRAILING_NUMBER = re.compile(r"\s+\d{1,3}\s*$")
# The mark a note-taking or scanning app prints on every page
_APP_MARK = re.compile(r"\b(?:made with goodnotes|goodnotes|camscanner|scanned (?:with|by)\b.*|notability)\b", re.IGNORECASE)
# A name the model gives that is only an exercise's number ("Exercice 4.Practice")
_EXERCISE_ONLY = re.compile(r"^(?:exercices?|exercises?|questions?|probl[eè]mes?|problems?)\s*\d+\s*[.:\-–]?\s*"
                            r"(?:pratique|practice|th[ée]orique|theory|corrig[ée]e?|solution)?\s*$", re.IGNORECASE)
# Slide titles that name no notion
_NOT_A_NOTION = re.compile(
    r"^(?:plan|sommaire|table des mati[eè]res|outline|contents?|agenda|introduction|intro|conclusions?|"
    r"merci(?: de votre attention)?|thank you|questions\s*\??|références?|references|bibliograph(?:ie|y)|"
    r"chapitre|chapter|partie|part|section|annexe|appendix|exercices?|exercises?|td|tp|r[ée]sum[ée]|summary|"
    r"[ée]cole\b.*|imt\b.*|institut\b.*|universit[ée].*|facult[ée].*|ensa.*)\s*[:.]?\s*[\divxlc]*\s*$", re.IGNORECASE)


# Letters, digits and the punctuation of a title; formulas and broken fonts bring many others ("𝜆஺𝜆஻𝜆")
_TITLE_CHARS = re.compile(r"[A-Za-zÀ-ɏ\u0600-\u06ff0-9 '’\-–—:,./()&+*#°«»\"!?]")
TITLE_WORDS = 10


def _reads_as_title(text: str) -> bool:
    """Not a formula, a figure's labels nor the start of a sentence cut by the page."""
    if len(text.split()) > TITLE_WORDS or len(_TITLE_CHARS.findall(text)) < 0.9 * len(text):
        return False
    if "=" in text or text.count("(") != text.count(")") or re.match(r"(?:où|ou|et|si|donc|car|avec|on|nous|il|elle|this|where|and|if|we)\s", text, re.IGNORECASE):
        return False
    letters = sum(c.isalpha() for c in text)
    return letters >= 0.6 * len(text.replace(" ", ""))


def vocabulary(chunks: list[dict]) -> set[str]:
    """The words a document uses, to find the space a PDF lost ("Quelquesapplications")."""
    return {w for c in chunks for w in re.findall(r"[a-zà-ÿ]{3,}", (c.get("text") or "").lower()) if len(w) <= 16}


def spaced(title: str, words: set[str]) -> str:
    """Two words of the document glued in a title, separated again; a word it uses whole is left alone."""
    def split(match: re.Match) -> str:
        token = match.group(0)
        for i in range(len(token) - 4, 3, -1):
            if token[:i].lower() in words and token[i:].lower() in words:
                return f"{token[:i]} {token[i:]}"
        return token
    return re.sub(r"[A-Za-zÀ-ÿ]{13,}", split, title)


def _stem(metadata: dict) -> str:
    return (metadata.get("source") or metadata.get("file") or "").rsplit(".", 1)[0].strip()


def heading(text: str, metadata: dict) -> Optional[str]:
    """A passage's heading, without page headers, school years nor the file's name; None when nothing is left."""
    found = notion_of(text, metadata)
    if not found or found.strip() == _stem(metadata) or _APP_MARK.search(found):
        return None
    found = _GLUED_LABELS.sub("", _SCHOOL_YEAR.sub(" ", _PAGE_HEADER.sub("", found)))
    found = _TRAILING_NUMBER.sub("", " ".join(found.split())).strip(" -–—:|·•,.")
    if (len(found) < 4 or not re.search(r"[^\W\d_]{3}", found) or found == _stem(metadata)
            or _NOT_A_NOTION.match(found) or not _reads_as_title(found)):
        return None
    return found


def outline(chunks: list[dict]) -> list[tuple[int, str]]:
    """(page, heading) of a document in reading order, each heading once, at its first page."""
    seen, lines = set(), []
    words = vocabulary(chunks)
    for chunk in sorted(chunks, key=lambda c: (c["metadata"].get("page") or 0, c["metadata"].get("chunk_index") or 0)):
        found = heading(chunk.get("text") or "", chunk["metadata"])
        found = spaced(found, words) if found else None
        key = found.lower() if found else None
        if found and key not in seen:
            seen.add(key)
            lines.append((chunk["metadata"].get("page") or 1, found))
    return lines


_SYSTEM = (
    "You read the outline of one course document: one line per page, its number and its title or first line. "
    "List the main notions the document teaches, in reading order: about one per section, at most "
    f"{MAX_NOTIONS}, fewer for a short document (a one-page exercise sheet may have one or two). The notions must "
    "cover the whole document, from its first page to its last: when it has more sections than that, group "
    "neighbouring sections into broader notions (e.g. \"Filtrer les lignes : WHERE, AND, OR, IN, BETWEEN\"). Each name is a "
    "short noun phrase (2 to 6 words) in the language of the document, naming a concept the student learns "
    '(e.g. "Chiffre de César", "Ordonnancement Round Robin"). Never a page header, a date, a school year, an '
    "author, a file name, or an exercise number on its own. Reply with a JSON object only: "
    '{"notions": [{"name": "...", "page": <page where it starts>}]}.'
)


def _from_model(name: str, lines: list[tuple[int, str]], pages: set) -> Optional[list[dict]]:
    """None: no usable reply (try again later); []: the model answered that nothing here is a notion."""
    from src.llm import client as llm
    shown = "\n".join(f"p{page}: {text[:OUTLINE_LINE_CHARS]}" for page, text in lines[:OUTLINE_LINES])
    try:
        completion = llm.chat_sync("planner", [{"role": "system", "content": _SYSTEM},
                                              {"role": "user", "content": f"Document: {name}\n\n{shown}"}],
                                   json_mode=True, temperature=0, reasoning_effort="low", max_retries=4)
    except Exception as e:
        # Groq, in JSON mode, refuses a reply in words ("not enough information about the document"): an answer, not an outage
        if "json_validate_failed" in str(e):
            return []
        raise
    raw = llm.parse_json_object(completion.content).get("notions")
    if not isinstance(raw, list):
        return None
    first_page, notions, seen = min(pages), [], set()
    for item in raw:
        if not isinstance(item, dict) or not isinstance(item.get("name"), str):
            continue
        label = " ".join(item["name"].split()).strip(" -–:.")
        page = item.get("page") if isinstance(item.get("page"), int) else first_page
        if (2 <= len(label) <= 80 and label.lower() not in seen and not _NOT_A_NOTION.match(label) and _reads_as_title(label)
                and not _EXERCISE_ONLY.match(label) and _SCHOOL_YEAR.sub("", label).strip(" -–:.")):
            seen.add(label.lower())
            notions.append({"name": label, "page": min(max(page, first_page), max(pages))})
    notions.sort(key=lambda n: n["page"])
    return notions[:MAX_NOTIONS]


def _from_headings(lines: list[tuple[int, str]], chunks: list[dict]) -> list[dict]:
    """Without a model: the headings, the ones covering the most passages when there are too many."""
    if len(lines) <= MAX_NOTIONS:
        return [{"name": text, "page": page} for page, text in lines]
    starts = [page for page, _ in lines]
    weight = {page: 0 for page in starts}
    for chunk in chunks:
        weight[_start_of(chunk["metadata"].get("page") or 1, starts)] += 1
    kept = sorted(sorted(lines, key=lambda line: -weight[line[0]])[:MAX_NOTIONS])
    return [{"name": text, "page": page} for page, text in kept]


def _start_of(page: int, starts: list[int]) -> int:
    """The last start at or before this page (the first one for the pages before it)."""
    before = [start for start in starts if start <= page]
    return before[-1] if before else starts[0]


def document_notions(name: str, chunks: list[dict], use_model: bool = True) -> tuple[list[dict], str]:
    """The notions of one document ({"name", "page"} in reading order) and how they were found (see the top)."""
    pages = {c["metadata"].get("page") or 1 for c in chunks} or {1}
    lines = outline(chunks)
    named_after_it = [{"name": name.rsplit(".", 1)[0], "page": min(pages)}]
    if not lines:
        return named_after_it, "empty"
    if use_model and WITH_MODEL:
        try:
            notions = _from_model(name, lines, pages)
            if notions:
                return notions, "model"
            if notions == []:          # its headings are not notions either ("Exercice6-OFouxOVrai⑤Vrai")
                return named_after_it, "empty"
        except Exception as e:  # no key, quota used up: the headings
            logger.info("notions of %s from the headings (%s)", name, type(e).__name__)
    return _from_headings(lines, chunks), "headings"


def assign(chunks: list[dict], notions: list[dict]) -> dict[str, str]:
    """{chunk_uid: notion}: each passage belongs to the notion its page falls in."""
    ordered = sorted(notions, key=lambda n: n["page"])
    starts = [n["page"] for n in ordered]
    by_start = {}
    for notion in ordered:
        by_start.setdefault(notion["page"], notion["name"])
    return {c["metadata"]["chunk_uid"]: by_start[_start_of(c["metadata"].get("page") or 1, starts)]
            for c in chunks if c["metadata"].get("chunk_uid")}
