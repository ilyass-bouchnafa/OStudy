"""
src/ingestion/chunker.py

Splits the extracted pages into chunks, following the logical structure of the
document BEFORE the size (a chunk must not start in the middle of a
definition), then cleans the noise left by the PDF extraction.

Version 2, from what was measured on the real corpus (1,777 chunks): 29% of the
chunks were under 200 characters, the 10th percentile was at 32 characters, and
the items of numbered lists were taken for section titles.

  1. Repeated headers and footers (a line present on at least half of the pages
     of a document, digits ignored: "University of X 94", "2019-2020"): removed
     before any splitting.
  2. STRICT numbered titles ("1.2 Definitions", "III. Methodes", "Chapitre 3 :
     ..."): at most 10 words, no final punctuation, and never a run of
     consecutive numbered lines (that is a list or a table of contents, not a
     series of titles).
  3. Markdown titles ("# Title") only for .md files: in course PDFs, "#" is
     often a badly extracted bullet.
  4. A section that fits in CHUNK_SIZE stays whole; otherwise it is split by
     size (RecursiveCharacterTextSplitter) as a safety net.
  5. Noise fragments (< 12 alphanumeric characters: page number, lone bullet)
     removed; short fragments (< 200 characters) merged with their neighbour on
     the SAME page (the citations stay exact to the page).
  6. Each chunk carries a contextual header "folder/file — section" (metadata
     "context_header"), added to the indexing text when CONTEXTUAL_HEADER is
     enabled (see src/retrieval/document_text.py).

Accepted limit: a chunk never crosses a page boundary (exact "Page X"
citation), so a very short slide stays a short chunk.
"""

import logging
import re
from collections import Counter
from itertools import pairwise
from pathlib import PurePosixPath
from typing import Dict, List, Optional

from langchain_text_splitters import RecursiveCharacterTextSplitter

from src.config import CHUNK_OVERLAP, CHUNK_SIZE
from src.ingestion.chunk_identity import build_chunk_uid

logger = logging.getLogger(__name__)

CHUNKER_VERSION = 2

# Below: merged with a neighbour on the same page
MIN_CHUNK_CHARS = 200
# Below: noise (page number, "2019-2020", lone bullet). 20 removed real short
# sentences of slides.
MIN_USEFUL_ALNUM = 12
# A line present on at least this share of the pages is a header/footer
REPEATED_LINE_RATIO = 0.5
REPEATED_LINE_MIN_PAGES = 4
# Only short lines can be headers/footers: two content lines that only differ by
# a number must not disappear.
REPEATED_LINE_MAX_CHARS = 80
MAX_HEADING_WORDS = 10
MARKDOWN_FORMATS = {"md"}

_MD_HEADING_RE = re.compile(r"^#{1,6}\s+(.+)$")
_NUMBERED_HEADING_RE = re.compile(
    r"^(?:\d{1,2}(?:\.\d{1,2}){0,3}|[IVX]{1,4}\.|Chapitre\s+\d+)\s*[:\-.]?\s+[A-ZÀ-Ý]"
)
# Start of a numbered line, title OR list item ("1.", "2)", "1.2")
_NUMBERED_START_RE = re.compile(r"^(?:\d{1,2}(?:\.\d{1,2}){0,3}[.)]?|[IVX]{1,4}\.)\s")
_ALNUM_RE = re.compile(r"[^\W_]", re.UNICODE)


# ---------------------------------------------------------------------------
# Cleaning
# ---------------------------------------------------------------------------

def _normalize_line(line: str) -> str:
    return re.sub(r"[\d\W_]+", "", line.lower())


def _header_key(line: str) -> Optional[str]:
    """Comparison key of a candidate header/footer line, None if it cannot be one."""
    key = _normalize_line(line)
    return key if len(line.strip()) <= REPEATED_LINE_MAX_CHARS and len(key) >= 5 else None


def strip_repeated_lines(pages: List[dict]) -> List[dict]:
    """Removes the repeated headers/footers of a document (see the module's docstring)."""
    if len(pages) < REPEATED_LINE_MIN_PAGES:
        return pages
    counts = Counter()
    for page in pages:
        counts.update({key for line in page["text"].splitlines() if (key := _header_key(line))})
    repeated = {key for key, n in counts.items() if n >= REPEATED_LINE_RATIO * len(pages)}
    if not repeated:
        return pages
    return [{**page, "text": "\n".join(line for line in page["text"].splitlines()
                                       if _header_key(line) not in repeated)}
            for page in pages]


def _alnum_len(text: str) -> int:
    return len(_ALNUM_RE.findall(text))


# ---------------------------------------------------------------------------
# Sections
# ---------------------------------------------------------------------------

def _is_numbered_heading(line: str) -> bool:
    stripped = line.strip()
    return (bool(_NUMBERED_HEADING_RE.match(stripped))
            and len(stripped.split()) <= MAX_HEADING_WORDS
            and not stripped.endswith((".", ";", ",")))


def _find_headings(text: str, allow_markdown: bool) -> List[tuple]:
    """[(offset, title), ...] of the title lines."""
    lines, offsets, pos = text.split("\n"), [], 0
    for line in lines:
        offsets.append(pos)
        pos += len(line) + 1

    nonempty = [i for i, line in enumerate(lines) if line.strip()]
    # A numbered line whose nearest non-empty line is numbered too belongs to a list
    # or a table of contents: it is not a title.
    in_run = set()
    for a, b in pairwise(nonempty):
        if _NUMBERED_START_RE.match(lines[a].strip()) and _NUMBERED_START_RE.match(lines[b].strip()):
            in_run.update((a, b))

    headings = []
    for i in nonempty:
        stripped = lines[i].strip()
        md = _MD_HEADING_RE.match(stripped) if allow_markdown else None
        if md:
            headings.append((offsets[i], md.group(1).strip()))
        elif i not in in_run and _is_numbered_heading(stripped):
            headings.append((offsets[i], stripped))
    return headings


def _split_into_sections(text: str, allow_markdown: bool = True) -> List[Dict[str, Optional[str]]]:
    """
    [{"title": str | None, "content": str}, ...]; a single untitled section if no
    title is detected (fallback to splitting by size).
    """
    headings = _find_headings(text, allow_markdown)
    if not headings:
        return [{"title": None, "content": text}]

    sections = []
    if headings[0][0] > 0 and text[:headings[0][0]].strip():
        sections.append({"title": None, "content": text[:headings[0][0]].strip()})
    for i, (start, title) in enumerate(headings):
        end = headings[i + 1][0] if i + 1 < len(headings) else len(text)
        content = text[start:end].strip()
        if content:
            sections.append({"title": title, "content": content})
    return sections


def _merge_small(pieces: List[tuple]) -> List[tuple]:
    """Merges the short fragments with their neighbour as long as the result fits in CHUNK_SIZE."""
    merged: List[tuple] = []
    for title, text in pieces:
        if merged:
            prev_title, prev_text = merged[-1]
            small = len(prev_text) < MIN_CHUNK_CHARS or len(text) < MIN_CHUNK_CHARS
            if small and len(prev_text) + len(text) + 2 <= CHUNK_SIZE:
                merged[-1] = (prev_title or title, f"{prev_text}\n\n{text}")
                continue
        merged.append((title, text))
    return merged


def context_header(page: dict, section_title: Optional[str]) -> str:
    """'folder/file — section' (without extension): what the chunk is about, outside its text."""
    path = page.get("drive_path") or page["source"]
    document = str(PurePosixPath(path).with_suffix("")) if "." in PurePosixPath(path).name else path
    return f"{document} — {section_title}" if section_title else document


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def chunk_pages(pages: List[dict]) -> List[dict]:
    """
    Splits the pages of ONE document (produced by file_router.py, completed with
    drive_id, drive_path, file_format, drive_modified_time) into chunks
    {"text", "metadata"}.
    """
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=CHUNK_SIZE,
        chunk_overlap=CHUNK_OVERLAP,
        separators=["\n\n", "\n", ". ", "! ", "? ", " ", ""],
    )
    chunks = []

    for page in strip_repeated_lines(pages):
        drive_id = page.get("drive_id") or page["source"]  # fallback if absent
        allow_markdown = page.get("file_format") in MARKDOWN_FORMATS

        pieces = []
        for section in _split_into_sections(page["text"], allow_markdown):
            content = section["content"]
            for sub_text in ([content] if len(content) <= CHUNK_SIZE else splitter.split_text(content)):
                cleaned = sub_text.strip()
                if _alnum_len(cleaned) >= MIN_USEFUL_ALNUM:
                    pieces.append((section["title"], cleaned))

        for chunk_index, (title, text) in enumerate(_merge_small(pieces)):
            chunks.append({
                "text": text,
                "metadata": {
                    "source": page["source"],
                    "drive_id": drive_id,
                    "page": page["page"],
                    "chunk_index": chunk_index,
                    "chunk_uid": build_chunk_uid(drive_id, page["page"], chunk_index),
                    "section_title": title,
                    "context_header": context_header(page, title),
                    "total_pages": page["total_pages"],
                    "drive_path": page.get("drive_path", page["source"]),
                    "file_format": page.get("file_format", "unknown"),
                    "drive_modified_time": page.get("drive_modified_time", ""),
                    # Read by OCR from a page without text: no text layer to highlight
                    **({"ocr": True} if page.get("ocr") else {}),
                    # An added source (src/ingestion/sources.py); none: the main Drive folder
                    **({"source_id": page["source_id"]} if page.get("source_id") else {}),
                },
            })

    logger.info(f"chunker v{CHUNKER_VERSION}: {len(chunks)} chunks "
                f"({sum(1 for c in chunks if c['metadata']['section_title'])} avec titre de section)")
    return chunks
