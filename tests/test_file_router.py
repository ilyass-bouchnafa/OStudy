import io
import zipfile

import pytest
from pptx import Presentation
from pptx.util import Inches

from src.config import SUPPORTED_MIME_TYPES
from src.ingestion.file_router import extract_text_from_bytes


def _minimal_pdf(text: str) -> bytes:
    """PDF d'une page avec du texte extractible, construit a la main (xref calcule)."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")      # io.BytesIO(header) would write the objects over it
    offsets = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(b"%d 0 obj\n" % i + obj + b"\nendobj\n")
    xref = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1))
    out.write(b"".join(b"%010d 00000 n \n" % o for o in offsets))
    out.write(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref))
    return out.getvalue()


def _minimal_docx(text: str) -> bytes:
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    xml = f'<w:document xmlns:w="{ns}"><w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", xml)
    return buf.getvalue()


def _minimal_pptx() -> bytes:
    prs = Presentation()
    slide1 = prs.slides.add_slide(prs.slide_layouts[5])
    slide1.shapes.title.text = "Filtres lineaires"
    slide1.notes_slide.notes_text_frame.text = "Le moyenneur lisse l'image."
    slide2 = prs.slides.add_slide(prs.slide_layouts[5])
    slide2.shapes.title.text = "Comparaison"
    table = slide2.shapes.add_table(2, 2, Inches(1), Inches(2), Inches(4), Inches(1)).table
    for (r, c), value in {(0, 0): "Filtre", (0, 1): "Bruit", (1, 0): "Median", (1, 1): "Poivre et sel"}.items():
        table.cell(r, c).text = value
    buf = io.BytesIO()
    prs.save(buf)
    return buf.getvalue()


SAMPLES = {
    "pdf": lambda: _minimal_pdf("Le filtre median"),
    "docx": lambda: _minimal_docx("Le filtre median"),
    "gdoc": lambda: _minimal_pdf("Le filtre median"),  # Google Docs exportes en PDF
    "gslides": lambda: _minimal_pdf("Le filtre median"),  # Google Slides exportes en PDF
    "txt": lambda: b"Le filtre median",
    "md": lambda: b"# Filtres\n\nLe filtre median",
    "pptx": _minimal_pptx,
}


def test_every_supported_format_has_a_sample():
    assert set(SUPPORTED_MIME_TYPES.values()) == set(SAMPLES)


@pytest.mark.parametrize("file_format", sorted(SAMPLES))
def test_every_supported_format_is_extracted(file_format):
    pages = extract_text_from_bytes(SAMPLES[file_format](), f"cours.{file_format}", file_format)
    assert pages, f"aucune page extraite pour {file_format}"
    assert all(p["text"].strip() and p["source"] == f"cours.{file_format}" for p in pages)


def test_markdown_is_extracted_as_one_page():
    pages = extract_text_from_bytes(b"# Titre\n\nContenu du cours.", "notes.md", "md")
    assert len(pages) == 1
    assert pages[0]["page"] == 1
    assert "Contenu du cours." in pages[0]["text"]


def test_pptx_gives_one_page_per_slide_with_tables_and_notes():
    pages = extract_text_from_bytes(_minimal_pptx(), "deck.pptx", "pptx")
    assert [p["page"] for p in pages] == [1, 2]
    assert all(p["total_pages"] == 2 for p in pages)
    assert "Le moyenneur lisse l'image." in pages[0]["text"]
    assert "Median | Poivre et sel" in pages[1]["text"]


def test_unknown_format_raises():
    with pytest.raises(ValueError, match="xyz"):
        extract_text_from_bytes(b"...", "fichier.xyz", "xyz")
