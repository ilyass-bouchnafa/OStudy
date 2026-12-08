"""
A result exported as a Word document (src/export_docx.py, POST /export/docx):
read back with python-docx, it has the headings, lists, tables and cited pages.
"""

import io

from docx import Document
from fastapi.testclient import TestClient

import backend.main as main
from src.export_docx import GREY, markdown_to_docx

SHEET = """## Oracle

### Séquences
- **Séquence** : génère des numéros uniques [Cours Final.pdf, Page 5]
  - utilisée comme `clé primaire` [Cours Final.pdf, Page 5]
1. Créer avec *CREATE SEQUENCE* [Cours Final.pdf, Page 6]

| | **trigger** | **procédure** |
|---|---|---|
| **Appel** | automatique \\| implicite [PLSQL.pdf, Page 11] | explicite [PLSQL.pdf, Page 16] |
| **Paramètres** | — | IN, OUT [PLSQL.pdf, Page 16] |

Un paragraphe sur
deux lignes, avec un [lien](https://example.org)."""

SOURCES = [{"file": "Cours Final.pdf", "path": "ORACLE/Cours Final.pdf", "page": 5, "format": "pdf"},
           {"file": "Cours Final.pdf", "path": "ORACLE/Cours Final.pdf", "page": 5, "format": "pdf"},
           {"file": "Slides.pptx", "path": "Slides.pptx", "page": 3, "format": "pptx"}]


def _read(data: bytes):
    return Document(io.BytesIO(data))


def test_headings_lists_and_paragraphs_become_word_ones():
    doc = _read(markdown_to_docx("Fiche · Oracle", SHEET, SOURCES))
    paragraphs = [(p.style.name, p.text) for p in doc.paragraphs if p.text]
    assert paragraphs[0] == ("Title", "Fiche · Oracle")
    assert ("Heading 2", "Oracle") in paragraphs and ("Heading 3", "Séquences") in paragraphs
    assert ("List Bullet", "Séquence : génère des numéros uniques [Cours Final.pdf, Page 5]") in paragraphs
    assert ("List Bullet 2", "utilisée comme clé primaire [Cours Final.pdf, Page 5]") in paragraphs
    assert ("List Number", "Créer avec CREATE SEQUENCE [Cours Final.pdf, Page 6]") in paragraphs
    assert ("Normal", "Un paragraphe sur deux lignes, avec un lien (https://example.org).") in paragraphs


def test_marks_and_citations_keep_their_look():
    doc = _read(markdown_to_docx("Fiche", SHEET))
    item = next(p for p in doc.paragraphs if p.text.startswith("Séquence :"))
    runs = {r.text: r for r in item.runs}
    assert runs["Séquence"].bold
    assert runs["[Cours Final.pdf, Page 5]"].font.color.rgb == GREY
    code = next(r for p in doc.paragraphs for r in p.runs if r.text == "clé primaire")
    assert code.font.name == "Consolas"


def test_tables_become_word_tables_with_escaped_pipes_restored():
    doc = _read(markdown_to_docx("Compare", SHEET))
    table = doc.tables[0]
    rows = [[c.text for c in row.cells] for row in table.rows]
    assert rows[0] == ["", "trigger", "procédure"]
    assert rows[1] == ["Appel", "automatique | implicite [PLSQL.pdf, Page 11]", "explicite [PLSQL.pdf, Page 16]"]
    assert rows[2][1] == "—" and all(r.bold for r in table.cell(0, 1).paragraphs[0].runs)


def test_cited_pages_are_listed_once_at_the_end():
    doc = _read(markdown_to_docx("Fiche", "Texte [Cours Final.pdf, Page 5]", SOURCES))
    texts = [p.text for p in doc.paragraphs]
    assert texts[texts.index("Sources") + 1:] == ["Cours Final.pdf, Page 5", "Slides.pptx, Slide 3"]


def test_the_export_route_sends_a_word_file():
    response = TestClient(main.app).post("/export/docx", json={"title": "Fiche · Oracle/PLSQL", "content": SHEET,
                                                                 "sources": SOURCES})
    assert response.status_code == 200
    assert response.headers["content-type"] == main.DOCX_TYPE
    assert response.headers["content-disposition"] == "attachment; filename*=UTF-8''Fiche%20Oracle%20PLSQL.docx"
    assert _read(response.content).paragraphs[0].text == "Fiche · Oracle/PLSQL"
    assert TestClient(main.app).post("/export/docx", json={"title": "", "content": "x"}).status_code == 422
