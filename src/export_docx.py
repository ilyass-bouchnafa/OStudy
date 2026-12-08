"""
src/export_docx.py

A result (an answer, a revision sheet, a comparison table...) as a Word
document: its Markdown turned into Word headings, lists and tables, the
citations ("[Cours.pdf, Page 5]") kept after each sentence in grey, and the
list of the pages cited at the end.

Only the Markdown the app writes is handled: headings, bullet and numbered
lists (nested), tables, paragraphs, **bold**, *italic*, `code` and links.
"""

import io
import re
from datetime import date
from typing import Optional

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.shared import Pt, RGBColor

_HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
_ITEM = re.compile(r"^(\s*)([-*+]|\d+[.)])\s+(.*)$")
_TABLE_SEPARATOR = re.compile(r"^\|?\s*:?-{2,}:?\s*(\|\s*:?-{2,}:?\s*)*\|?\s*$")
# Inline marks, in the order they are looked for
_INLINE = re.compile(
    r"(?P<cite>\[[^\[\]]+?, (?:Page|Slide) [^\]]+\])"
    r"|(?P<link>\[(?P<link_text>[^\]]+)\]\((?P<link_url>[^)\s]+)\))"
    r"|(?P<code>`[^`]+`)"
    r"|(?P<bold>\*\*[^*]+\*\*|__[^_]+__)"
    r"|(?P<italic>\*[^*\s][^*]*\*|_[^_\s][^_]*_)")
GREY = RGBColor(0x6B, 0x72, 0x80)
_STYLE_LEVELS = 3                 # "List Bullet", "List Bullet 2", "List Bullet 3"


def _add_inline(paragraph, text: str) -> None:
    """Text with its inline marks as Word runs."""
    position = 0
    for match in _INLINE.finditer(text):
        if match.start() > position:
            paragraph.add_run(text[position:match.start()])
        kind = match.lastgroup if match.lastgroup not in ("link_text", "link_url") else "link"
        token = match.group(0)
        if match.group("cite"):
            run = paragraph.add_run(token)
            run.font.color.rgb, run.font.size = GREY, Pt(8.5)
        elif match.group("link"):
            paragraph.add_run(f"{match.group('link_text')} ({match.group('link_url')})")
        elif kind == "code":
            run = paragraph.add_run(token[1:-1])
            run.font.name = "Consolas"
        elif kind == "bold":
            paragraph.add_run(token[2:-2]).bold = True
        else:
            paragraph.add_run(token[1:-1]).italic = True
        position = match.end()
    if position < len(text):
        paragraph.add_run(text[position:])


def _cells(line: str) -> list[str]:
    line = line.strip().strip("|")
    cells, current, escaped = [], "", False
    for char in line:
        if escaped:
            current += char
            escaped = False
        elif char == "\\":
            escaped = True
        elif char == "|":
            cells.append(current.strip())
            current = ""
        else:
            current += char
    cells.append(current.strip())
    return cells


def _add_table(document, lines: list[str]) -> None:
    rows = [_cells(line) for line in lines if not _TABLE_SEPARATOR.match(line)]
    width = max(len(r) for r in rows)
    table = document.add_table(rows=len(rows), cols=width)
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    for r, row in enumerate(rows):
        for c in range(width):
            cell = table.cell(r, c)
            paragraph = cell.paragraphs[0]
            _add_inline(paragraph, row[c] if c < len(row) else "")
            if r == 0:
                for run in paragraph.runs:
                    run.bold = True
    document.add_paragraph()


def _list_style(document, ordered: bool, level: int) -> str:
    base = "List Number" if ordered else "List Bullet"
    style = base if level == 0 else f"{base} {min(level, _STYLE_LEVELS - 1) + 1}"
    return style if style in [s.name for s in document.styles] else base


def markdown_to_docx(title: str, markdown: str, sources: Optional[list] = None) -> bytes:
    document = Document()
    document.styles["Normal"].font.size = Pt(11)
    document.add_heading(title, level=0)
    note = document.add_paragraph(f"DriveRAG · {date.today():%d/%m/%Y}")
    note.runs[0].font.color.rgb, note.runs[0].font.size = GREY, Pt(9)

    lines = markdown.replace("\r\n", "\n").split("\n")
    paragraph_lines: list[str] = []

    def flush():
        if paragraph_lines:
            paragraph = document.add_paragraph()
            for i, line in enumerate(paragraph_lines):
                _add_inline(paragraph, line.rstrip())
                if i < len(paragraph_lines) - 1:
                    if line.endswith("  "):
                        paragraph.add_run().add_break()
                    else:
                        paragraph.add_run(" ")
            paragraph_lines.clear()

    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip():
            flush()
        elif line.lstrip().startswith("|"):
            flush()
            block = []
            while i < len(lines) and lines[i].lstrip().startswith("|"):
                block.append(lines[i])
                i += 1
            _add_table(document, block)
            continue
        elif heading := _HEADING.match(line):
            flush()
            document.add_heading(heading.group(2).strip().strip("*"), level=min(len(heading.group(1)), 4))
        elif item := _ITEM.match(line):
            flush()
            level = len(item.group(1).replace("\t", "  ")) // 2
            paragraph = document.add_paragraph(style=_list_style(document, item.group(2)[0].isdigit(), level))
            _add_inline(paragraph, item.group(3))
        else:
            paragraph_lines.append(line)
        i += 1
    flush()

    if sources:
        document.add_heading("Sources", level=2)
        seen = set()
        for source in sources:
            unit = "Slide" if source.get("format") in ("pptx", "gslides") else "Page"
            label = f"{source.get('file', 'Document')}, {unit} {source.get('page')}"
            if label not in seen:
                seen.add(label)
                document.add_paragraph(label, style="List Bullet")

    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()
