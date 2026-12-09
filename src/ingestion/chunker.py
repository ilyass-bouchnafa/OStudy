"""
src/ingestion/chunker.py

Decoupe les pages extraites en chunks, en respectant la structure logique du
document AVANT la taille (un chunk ne doit pas commencer au milieu d'une
definition), puis en nettoyant ce que l'extraction PDF produit de bruit.

Version 2 (TODO 3.1, audit §3.6) -- constats mesures sur le corpus reel
(1 777 chunks) : 29 % des chunks faisaient moins de 200 caracteres, le
10e percentile etait a 32 caracteres, et les items de listes numerotees
etaient pris pour des titres de section.

  1. En-tetes et pieds de page repetes (ligne presente sur au moins la
     moitie des pages d'un document, chiffres ignores : "ENSA de Kenitra 94",
     "2019-2020") : retires avant tout decoupage.
  2. Titres numerotes STRICTS ("1.2 Definitions", "III. Methodes",
     "Chapitre 3 : ...") : au plus 10 mots, pas de ponctuation finale, et
     jamais une suite de lignes numerotees consecutives (c'est une liste ou
     un sommaire, pas une succession de titres).
  3. Titres Markdown ("# Titre") seulement pour les fichiers .md : dans les
     PDF de cours, "#" est souvent une puce mal extraite.
  4. Une section qui tient dans CHUNK_SIZE reste entiere ; sinon decoupage
     par taille (RecursiveCharacterTextSplitter) en filet de securite.
  5. Fragments de bruit (< 12 caracteres alphanumeriques : numero de page,
     puce isolee) supprimes ; fragments courts (< 200 caracteres) fusionnes
     avec leur voisin de la MEME page (les citations restent exactes a la
     page pres).
  6. Chaque chunk porte un en-tete contextuel "dossier/fichier — section"
     (metadata "context_header"), ajoute au texte d'indexation si
     CONTEXTUAL_HEADER est actif (voir src/retrieval/document_text.py).

Limite assumee : un chunk ne franchit jamais une limite de page (citation
"Page X" exacte), donc une slide tres courte reste un chunk court.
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

# En dessous : fusion avec un voisin de la meme page
MIN_CHUNK_CHARS = 200
# En dessous : bruit (numero de page, "2019-2020", puce isolee). 20 supprimait
# de vraies phrases courtes de slides.
MIN_USEFUL_ALNUM = 12
# Une ligne presente sur au moins cette part des pages est un en-tete/pied
REPEATED_LINE_RATIO = 0.5
REPEATED_LINE_MIN_PAGES = 4
# Seules les lignes courtes peuvent etre des en-tetes/pieds de page : deux
# lignes de contenu qui ne different que par un nombre ne doivent pas disparaitre.
REPEATED_LINE_MAX_CHARS = 80
MAX_HEADING_WORDS = 10
MARKDOWN_FORMATS = {"md"}

_MD_HEADING_RE = re.compile(r"^#{1,6}\s+(.+)$")
_NUMBERED_HEADING_RE = re.compile(
    r"^(?:\d{1,2}(?:\.\d{1,2}){0,3}|[IVX]{1,4}\.|Chapitre\s+\d+)\s*[:\-.]?\s+[A-ZÀ-Ý]"
)
# Debut de ligne numerote, titre OU item de liste ("1.", "2)", "1.2")
_NUMBERED_START_RE = re.compile(r"^(?:\d{1,2}(?:\.\d{1,2}){0,3}[.)]?|[IVX]{1,4}\.)\s")
_ALNUM_RE = re.compile(r"[^\W_]", re.UNICODE)


# ---------------------------------------------------------------------------
# Nettoyage
# ---------------------------------------------------------------------------

def _normalize_line(line: str) -> str:
    return re.sub(r"[\d\W_]+", "", line.lower())


def _header_key(line: str) -> Optional[str]:
    """Cle de comparaison d'une ligne candidate en-tete/pied de page, None si elle ne peut pas l'etre."""
    key = _normalize_line(line)
    return key if len(line.strip()) <= REPEATED_LINE_MAX_CHARS and len(key) >= 5 else None


def strip_repeated_lines(pages: List[dict]) -> List[dict]:
    """Retire les en-tetes/pieds de page repetes d'un document (voir docstring du module)."""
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
    """[(offset, titre), ...] des lignes de titre."""
    lines, offsets, pos = text.split("\n"), [], 0
    for line in lines:
        offsets.append(pos)
        pos += len(line) + 1

    nonempty = [i for i, line in enumerate(lines) if line.strip()]
    # Une ligne numerotee dont la ligne non vide voisine est aussi numerotee
    # appartient a une liste ou a un sommaire : ce n'est pas un titre.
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
    [{"title": str | None, "content": str}, ...] ; une seule section sans
    titre si aucun titre n'est detecte (repli sur le decoupage par taille).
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
    """Fusionne les fragments courts avec leur voisin tant que le resultat tient dans CHUNK_SIZE."""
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
    """'dossier/fichier — section' (sans extension) : ce dont parle le chunk, hors de son texte."""
    path = page.get("drive_path") or page["source"]
    document = str(PurePosixPath(path).with_suffix("")) if "." in PurePosixPath(path).name else path
    return f"{document} — {section_title}" if section_title else document


# ---------------------------------------------------------------------------
# Point d'entree
# ---------------------------------------------------------------------------

def chunk_pages(pages: List[dict]) -> List[dict]:
    """
    Decoupe les pages d'UN document (produites par file_router.py, enrichies
    de drive_id, drive_path, file_format, drive_modified_time) en chunks
    {"text", "metadata"}.
    """
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=CHUNK_SIZE,
        chunk_overlap=CHUNK_OVERLAP,
        separators=["\n\n", "\n", ". ", "! ", "? ", " ", ""],
    )
    chunks = []

    for page in strip_repeated_lines(pages):
        drive_id = page.get("drive_id") or page["source"]  # fallback si absent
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
