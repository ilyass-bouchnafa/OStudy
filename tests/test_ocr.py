"""
OCR of PDF pages without text (src/ingestion/ocr.py, file_router): only
those pages are read, by the fake engine of conftest (no model loaded).
"""

import io

from src.generation.citation_guard import build_context_with_ids, resolve_citations
from src.ingestion import file_router, ocr
from src.ingestion.chunker import chunk_pages


def _pdf(pages: list) -> bytes:
    """A PDF built by hand: one page per item, with this text, or without any text layer (None)."""
    objects = [b"<< /Type /Catalog /Pages 2 0 R >>", None, b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    kids = []
    for text in pages:
        stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode() if text else b""
        objects.append(b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream")
        objects.append(b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents %d 0 R "
                       b"/Resources << /Font << /F1 3 0 R >> >> >>" % (len(objects)))
        kids.append(len(objects))
    objects[1] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (b" ".join(b"%d 0 R" % k for k in kids), len(kids))
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")      # io.BytesIO(header) would write the objects over it
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(b"%d 0 obj\n" % number + body + b"\nendobj\n")
    xref = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1))
    for offset in offsets:
        out.write(b"%010d 00000 n \n" % offset)
    out.write(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref))
    return out.getvalue()


TEXT_PAGE = "Une sequence Oracle genere des numeros uniques et croissants."
SCAN = [("SEQUENCE", 0.99), ("Une sequence est un objet Oracle qui sert à générer des numéros.", 0.97)]


def _extract(pdf: bytes):
    return file_router.extract_text_from_bytes(pdf, "Cours Final.pdf", "pdf")


def test_only_pages_without_text_are_read_by_ocr(fake_ocr):
    fake_ocr.replies = [SCAN]
    pages = _extract(_pdf([TEXT_PAGE, None]))
    assert fake_ocr.calls == 1                                   # the text page is not sent
    assert [(p["page"], p.get("ocr", False)) for p in pages] == [(1, False), (2, True)]
    assert pages[1]["text"] == "SEQUENCE\nUne sequence est un objet Oracle qui sert à générer des numéros."
    assert pages[1]["total_pages"] == 2


def test_lines_read_with_low_confidence_are_dropped(fake_ocr):
    fake_ocr.replies = [[("Procédure stockée", 0.95), ("Ceenennen nn e enn", 0.34)]]
    assert _extract(_pdf([None]))[0]["text"] == "Procédure stockée"


def test_a_page_where_ocr_reads_nothing_stays_out(fake_ocr):
    pages = _extract(_pdf([TEXT_PAGE, None]))
    assert fake_ocr.calls == 1
    assert [(p["page"], "ocr" in p) for p in pages] == [(1, False)]


def test_without_ocr_the_scan_stays_unread(fake_ocr, monkeypatch):
    monkeypatch.setattr(file_router, "OCR_ENABLED", False)
    fake_ocr.replies = [SCAN]
    assert _extract(_pdf([None])) == [] and fake_ocr.calls == 0


def test_a_document_pdfium_cannot_open_is_read_without_ocr(fake_ocr):
    assert ocr.read_pages(b"not a pdf at all", [1]) == {}


def test_a_failing_page_does_not_stop_the_others(fake_ocr, monkeypatch):
    replies = iter([RuntimeError("onnxruntime crashed"), SCAN])

    def engine(image):
        reply = next(replies)
        if isinstance(reply, Exception):
            raise reply
        return reply
    monkeypatch.setattr(ocr, "_engine", engine)
    assert list(ocr.read_pages(_pdf([None, None]), [1, 2])) == [2]


def test_the_ocr_mark_follows_the_passage_to_the_cited_source(fake_ocr):
    fake_ocr.replies = [SCAN]
    pages = _extract(_pdf([None]))
    for page in pages:
        page.update(drive_id="cf1", drive_path="ORACLE/Cours Final.pdf", file_format="pdf")
    chunks = chunk_pages(pages)
    assert chunks and all(c["metadata"]["ocr"] is True for c in chunks)
    _, id_to_chunk = build_context_with_ids(chunks)
    _, sources = resolve_citations("Une séquence génère des numéros [C1].", id_to_chunk)
    assert sources[0]["ocr"] is True and sources[0]["page"] == 1
