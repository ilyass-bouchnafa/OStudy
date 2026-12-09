"""Viewer content for DOCX, PPTX, TXT and MD: structure kept, HTML filtered, passage text preserved."""

import base64
import io
import zipfile

import pytest
from fastapi.testclient import TestClient
from pptx import Presentation
from pptx.util import Inches

import backend.main as main
from src.ingestion import sync_manager
from src.document_view import (
    MAX_IMAGE_BYTES,
    build_view,
    decode_text,
    docx_view,
    pptx_view,
    sanitize_html,
    text_view,
)
from src.ingestion import file_registry
from src.ingestion.file_router import extract_text_from_bytes

PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")
W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" ' \
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'


def make_docx(body: str, rels: str = "") -> bytes:
    """Un vrai fichier DOCX minimal (le contenu de <w:body>)."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as z:
        z.writestr("[Content_Types].xml",
                   '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/word/document.xml" ContentType="application/'
                   'vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        z.writestr("_rels/.rels",
                   '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
                   'relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/'
                   '2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr("word/_rels/document.xml.rels",
                   '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/'
                   f'relationships">{rels}</Relationships>')
        z.writestr("word/document.xml", f'<?xml version="1.0"?><w:document {W}><w:body>{body}</w:body></w:document>')
    return buffer.getvalue()


def para(text, style=None):
    props = f'<w:pPr><w:pStyle w:val="{style}"/></w:pPr>' if style else ""
    return f"<w:p>{props}<w:r><w:t xml:space=\"preserve\">{text}</w:t></w:r></w:p>"


def link(rid, text):
    return f'<w:p><w:hyperlink r:id="{rid}"><w:r><w:t>{text}</w:t></w:r></w:hyperlink></w:p>'


def hyperlink_rel(rid, target):
    return (f'<Relationship Id="{rid}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/'
            f'hyperlink" Target="{target}" TargetMode="External"/>')


# ─── Filtrage du HTML ────────────────────────────────────

@pytest.mark.parametrize("dirty, clean", [
    ('<p onclick="x()">Texte</p>', "<p>Texte</p>"),
    ("<script>alert(1)</script><p>ok</p>", "<p>ok</p>"),
    ('<a href="javascript:alert(1)">x</a>', "<a>x</a>"),
    ('<a href="https://ex.org/a?b=1&amp;c=2">x</a>',
     '<a href="https://ex.org/a?b=1&amp;c=2" target="_blank" rel="noopener noreferrer">x</a>'),
    ('<a id="bm1" href="#bm2">x</a>', '<a id="bm1" href="#bm2">x</a>'),        # signet interne
    ('<img src="https://tracker.example/p.png">', ""),                 # aucune ressource externe
    ('<img src="data:image/svg+xml;base64,PHN2Zz4=">', ""),           # SVG refuse
    ('<iframe src="https://ex.org"></iframe><p>t</p>', "<p>t</p>"),
    ('<td colspan="2" style="color:red">c</td>', '<td colspan="2">c</td>'),
    ("<p>1 &lt; 2 &amp; &lt;b&gt;</p>", "<p>1 &lt; 2 &amp; &lt;b&gt;</p>"),
])
def test_html_is_reduced_to_an_allow_list(dirty, clean):
    assert sanitize_html(dirty) == clean


# ─── DOCX ────────────────────────────────────────────────

def test_docx_keeps_headings_lists_tables_and_the_indexed_text():
    body = (para("Ordonnancement", "Heading1") + para("Le tourniquet attribue un quantum a chaque processus.")
            + "<w:tbl><w:tr><w:tc>" + para("FIFO") + "</w:tc><w:tc>" + para("Premier arrive") + "</w:tc></w:tr></w:tbl>"
            + link("rId5", "Cours en ligne") + link("rId6", "piege"))
    data = make_docx(body, hyperlink_rel("rId5", "https://example.org/cours")
                     + hyperlink_rel("rId6", "javascript:alert(1)"))
    view = docx_view(data)
    html = view["html"]
    assert view["kind"] == "html"
    assert "<h1>Ordonnancement</h1>" in html and "<p>Le tourniquet attribue un quantum a chaque processus.</p>" in html
    assert "<table>" in html and "<td><p>FIFO</p></td>" in html
    assert 'href="https://example.org/cours"' in html and "javascript" not in html
    # le texte indexe (Docx2txtLoader) est bien celui qui est affiche : le passage s'y retrouve
    indexed = extract_text_from_bytes(data, "cours.docx", "docx")[0]["text"]
    assert "Le tourniquet attribue un quantum a chaque processus." in indexed


def test_images_are_embedded_unless_too_large_or_not_displayable():
    from src import document_view

    budget = document_view._ImageBudget()
    assert budget.data_uri(PNG, "image/png").startswith("data:image/png;base64,")
    assert budget.data_uri(b"0" * (MAX_IMAGE_BYTES + 1), "image/png") is None
    assert budget.data_uri(PNG, "image/x-emf") is None                 # format non affichable
    assert budget.omitted == 2


# ─── PPTX ────────────────────────────────────────────────

def make_pptx() -> bytes:
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[1])                 # titre + contenu
    slide.shapes.title.text = "Les threads"
    body = slide.placeholders[1].text_frame
    body.text = "Un thread partage la memoire du processus"
    sub = body.add_paragraph()
    sub.text = "Pile et registres propres"
    sub.level = 1
    slide.notes_slide.notes_text_frame.text = "Insister sur le partage du tas."
    second = prs.slides.add_slide(prs.slide_layouts[5])                # titre seul
    second.shapes.title.text = "Comparaison"
    table = second.shapes.add_table(2, 2, Inches(1), Inches(2), Inches(6), Inches(1)).table
    table.cell(0, 0).text, table.cell(0, 1).text = "Processus", "Thread"
    table.cell(1, 0).text, table.cell(1, 1).text = "Lourd", "Leger"
    second.shapes.add_picture(io.BytesIO(PNG), Inches(1), Inches(4))
    buffer = io.BytesIO()
    prs.save(buffer)
    return buffer.getvalue()


def test_pptx_slides_keep_titles_levels_tables_images_and_notes():
    data = make_pptx()
    view = pptx_view(data)
    first, second = view["slides"]
    assert first["number"] == 1 and first["title"] == "Les threads"
    assert first["blocks"] == [{"type": "text", "paragraphs": [
        {"text": "Un thread partage la memoire du processus", "level": 0},
        {"text": "Pile et registres propres", "level": 1}]}]
    assert first["notes"] == "Insister sur le partage du tas."
    assert second["title"] == "Comparaison"
    assert second["blocks"][0] == {"type": "table", "rows": [["Processus", "Thread"], ["Lourd", "Leger"]]}
    assert second["blocks"][1]["type"] == "image" and second["blocks"][1]["src"].startswith("data:image/png;base64,")
    # chaque diapo indexee (une page = une diapo) se retrouve dans sa vue
    for page, slide in zip(extract_text_from_bytes(data, "cours.pptx", "pptx"), view["slides"], strict=True):
        shown = " ".join([slide["title"] or "", slide["notes"] or ""]
                         + [p["text"] for b in slide["blocks"] for p in b.get("paragraphs", [])]
                         + [c for b in slide["blocks"] for row in b.get("rows", []) for c in row])
        assert all(word in shown for word in page["text"].replace("|", " ").split())


# ─── TXT / MD ────────────────────────────────────────────

@pytest.mark.parametrize("data, text", [
    ("Mémoire virtuelle".encode("utf-8"), "Mémoire virtuelle"),
    ("﻿Mémoire".encode("utf-8"), "Mémoire"),                      # BOM
    ("Mémoire".encode("cp1252"), "Mémoire"),                           # fichier Windows
])
def test_text_files_are_decoded(data, text):
    assert decode_text(data) == text


def test_markdown_is_flagged_for_rendering():
    assert text_view(b"# Titre", "md") == {"kind": "text", "text": "# Titre", "markdown": True, "truncated": False}
    assert text_view(b"x", "txt")["markdown"] is False


def test_unknown_format_has_no_view():
    with pytest.raises(ValueError):
        build_view(b"", "xlsx")


# ─── Route ───────────────────────────────────────────────

def _register(drive_id, name, fmt):
    file_registry.record({"id": drive_id, "name": name, "path": f"S1/{name}", "format": fmt,
                          "modifiedTime": "2026-12-01T10:00:00.000Z"}, n_chunks=2)


@pytest.fixture
def api(monkeypatch):
    monkeypatch.setattr(main, "_VIEW_CACHE", {})
    return TestClient(main.app)


def test_view_route_returns_each_format(api, monkeypatch):
    files = {"p1": make_pptx(), "t1": b"Le noyau gere les interruptions."}
    _register("p1", "Threads.pptx", "pptx")
    _register("t1", "notes.txt", "txt")
    _register("d1", "Cours.pdf", "pdf")
    calls = []
    monkeypatch.setattr(sync_manager, "download_cached", lambda meta: calls.append(meta["id"]) or files[meta["id"]])

    slides = api.get("/files/p1/view").json()
    assert slides["kind"] == "slides" and slides["name"] == "Threads.pptx" and len(slides["slides"]) == 2
    text = api.get("/files/t1/view").json()
    assert text["kind"] == "text" and text["text"] == "Le noyau gere les interruptions."
    assert api.get("/files/d1/view").json() == {
        "kind": "pdf", "name": "Cours.pdf", "format": "pdf", "html": None, "slides": None, "text": None,
        "markdown": False, "truncated": False, "omitted_images": 0}
    api.get("/files/p1/view")
    assert calls == ["p1", "t1"]                                       # vue gardee en cache, PDF jamais lu ici


def test_view_route_refuses_unknown_files(api, monkeypatch):
    monkeypatch.setattr(sync_manager, "download_cached", lambda meta: pytest.fail("must not download"))
    assert api.get("/files/nope/view").status_code == 404


def test_a_broken_file_gives_a_generic_error(api, monkeypatch):
    _register("x1", "casse.docx", "docx")
    monkeypatch.setattr(sync_manager, "download_cached", lambda meta: b"not a zip")
    response = api.get("/files/x1/view")
    assert response.status_code == 500 and response.json()["detail"].startswith("Opening the file failed")
