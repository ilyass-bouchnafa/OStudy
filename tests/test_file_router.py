import io
import zipfile

import pytest

from src.ingestion.file_router import extract_text_from_bytes


def _minimal_docx(text: str) -> bytes:
    ns = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    xml = f'<w:document xmlns:w="{ns}"><w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>'
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("word/document.xml", xml)
    return buf.getvalue()


def test_markdown_is_extracted_as_one_page():
    pages = extract_text_from_bytes(b"# Titre\n\nContenu du cours.", "notes.md", "md")
    assert len(pages) == 1
    assert pages[0]["page"] == 1
    assert "Contenu du cours." in pages[0]["text"]


@pytest.mark.xfail(reason="TODO 1.2 : file_router teste 'text' au lieu de 'txt'", strict=True)
def test_txt_is_extracted():
    assert extract_text_from_bytes(b"Contenu brut.", "notes.txt", "txt")


@pytest.mark.xfail(reason="TODO 1.2 : file_router teste 'docs' au lieu de 'docx'", strict=True)
def test_docx_is_extracted():
    assert extract_text_from_bytes(_minimal_docx("Bonjour"), "cours.docx", "docx")


@pytest.mark.xfail(reason="TODO 1.2 : un format inconnu renvoie [] en silence", strict=True)
def test_unknown_format_raises():
    with pytest.raises(ValueError):
        extract_text_from_bytes(b"...", "fichier.xyz", "xyz")
