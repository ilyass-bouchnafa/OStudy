"""
src/document_view.py

Content shown by the built-in viewer for the formats that are not PDF (the PDFs
and the Google documents, exported to PDF, are served as they are by
/files/{id}/content):
  - DOCX -> HTML (mammoth: headings, lists, tables, bold, images);
  - PPTX -> slides (title, paragraphs with their level, tables, images, notes),
    in the order of the shapes used at indexing, so that the cited passage is
    found there;
  - TXT / MD -> text (the Markdown is formatted by the interface).

The HTML produced is filtered here with an allow list (tags, attributes,
http/https/mailto links, raster images as data: only), then shown in an iframe
without scripts: a document can neither run code nor load an external resource.
"""

import base64
import io
import logging
import re
from html import escape
from html.parser import HTMLParser
from typing import Optional

logger = logging.getLogger(__name__)

PDF_KINDS = {"pdf", "gdoc", "gslides"}

MAX_IMAGE_BYTES = 2 * 1024 * 1024        # a larger image is replaced with a mention
MAX_IMAGES_BYTES = 12 * 1024 * 1024      # image budget of a document
MAX_TEXT_CHARS = 2_000_000
_RASTER = {"image/png", "image/jpeg", "image/gif", "image/webp", "image/bmp"}


class _ImageBudget:
    def __init__(self):
        self.left = MAX_IMAGES_BYTES
        self.omitted = 0

    def data_uri(self, data: bytes, content_type: Optional[str]) -> Optional[str]:
        content_type = (content_type or "").lower()
        if content_type == "image/jpg":
            content_type = "image/jpeg"
        if content_type not in _RASTER or len(data) > min(MAX_IMAGE_BYTES, self.left):
            self.omitted += 1
            return None
        self.left -= len(data)
        return f"data:{content_type};base64,{base64.b64encode(data).decode('ascii')}"


# ─── Filtering of the HTML ───────────────────────────────

_ALLOWED_TAGS = {
    "p", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol", "li", "strong", "em", "b", "i", "u", "s", "sub", "sup",
    "br", "hr", "table", "thead", "tbody", "tr", "th", "td", "a", "img", "blockquote", "pre", "code", "span", "div",
}
_VOID_TAGS = {"br", "hr", "img"}
_ALLOWED_ATTRS = {"a": {"href", "id"}, "img": {"src", "alt"}, "td": {"colspan", "rowspan"},
                  "th": {"colspan", "rowspan"}}
_SAFE_HREF = re.compile(r"^(?:https?://|mailto:|#)", re.IGNORECASE)
_SAFE_SRC = re.compile(r"^data:image/(?:png|jpeg|gif|webp|bmp);base64,[A-Za-z0-9+/=]+$")
_SPAN = re.compile(r"^\d{1,3}$")


class _Sanitizer(HTMLParser):
    """Only keeps the allowed tags and attributes; all the text is escaped again."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.skip = 0                     # depth inside <script> / <style> (content removed)

    def _attrs(self, tag: str, attrs) -> str:
        kept = []
        for name, value in attrs:
            value = value or ""
            if name not in _ALLOWED_ATTRS.get(tag, set()):
                continue
            if name == "href" and not _SAFE_HREF.match(value.strip()):
                continue
            if name == "src" and not _SAFE_SRC.match(value):
                continue
            if name in ("colspan", "rowspan") and not _SPAN.match(value):
                continue
            kept.append(f' {name}="{escape(value, quote=True)}"')
        if tag == "a" and any(n == "href" and _SAFE_HREF.match((v or "").strip()) and not (v or "").startswith("#")
                              for n, v in attrs):
            kept.append(' target="_blank" rel="noopener noreferrer"')
        return "".join(kept)

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
        elif not self.skip and tag in _ALLOWED_TAGS:
            if tag == "img" and not any(n == "src" and _SAFE_SRC.match(v or "") for n, v in attrs):
                return                    # external or non-raster image: removed
            self.out.append(f"<{tag}{self._attrs(tag, attrs)}>")

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag in ("script", "style"):
            self.skip -= 1

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.skip = max(0, self.skip - 1)
        elif not self.skip and tag in _ALLOWED_TAGS and tag not in _VOID_TAGS:
            self.out.append(f"</{tag}>")

    def handle_data(self, data):
        if not self.skip:
            self.out.append(escape(data, quote=False))


def sanitize_html(html: str) -> str:
    parser = _Sanitizer()
    parser.feed(html)
    parser.close()
    return "".join(parser.out)


# ─── Formats ─────────────────────────────────────────────

def decode_text(data: bytes) -> str:
    """UTF-8 (with or without BOM), else Windows-1252: the two usual encodings of course notes."""
    for encoding in ("utf-8-sig", "cp1252"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


def docx_view(data: bytes) -> dict:
    import mammoth

    budget = _ImageBudget()

    def image(img) -> dict:
        with img.open() as stream:
            uri = budget.data_uri(stream.read(), img.content_type)
        return {"src": uri, "alt": img.alt_text or ""} if uri else {"alt": "(image not shown)"}

    result = mammoth.convert_to_html(io.BytesIO(data), convert_image=mammoth.images.img_element(image))
    return {"kind": "html", "html": sanitize_html(result.value), "omitted_images": budget.omitted}


def _slide_blocks(shapes, budget: _ImageBudget, skip_id: Optional[int]) -> list[dict]:
    from pptx.enum.shapes import MSO_SHAPE_TYPE

    blocks = []
    for shape in shapes:
        if shape.shape_id == skip_id:
            continue
        if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
            blocks.extend(_slide_blocks(shape.shapes, budget, skip_id))
        elif shape.has_text_frame:
            paragraphs = [{"text": p.text, "level": p.level} for p in shape.text_frame.paragraphs if p.text.strip()]
            if paragraphs:
                blocks.append({"type": "text", "paragraphs": paragraphs})
        elif getattr(shape, "has_table", False) and shape.has_table:
            rows = [[cell.text for cell in row.cells] for row in shape.table.rows]
            if any(any(c.strip() for c in row) for row in rows):
                blocks.append({"type": "table", "rows": rows})
        elif shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
            try:
                uri = budget.data_uri(shape.image.blob, shape.image.content_type)
            except Exception:             # linked (external) image or unknown format
                uri = None
                budget.omitted += 1
            if uri:
                blocks.append({"type": "image", "src": uri, "alt": shape.name or ""})
    return blocks


def pptx_view(data: bytes) -> dict:
    from pptx import Presentation

    budget = _ImageBudget()
    slides = []
    for number, slide in enumerate(Presentation(io.BytesIO(data)).slides, start=1):
        title_shape = slide.shapes.title
        title = title_shape.text_frame.text.strip() if title_shape is not None and title_shape.has_text_frame else ""
        notes = (slide.notes_slide.notes_text_frame.text.strip()
                 if slide.has_notes_slide and slide.notes_slide.notes_text_frame is not None else "")
        slides.append({
            "number": number, "title": title or None, "notes": notes or None,
            "blocks": _slide_blocks(slide.shapes, budget, title_shape.shape_id if title_shape is not None else None),
        })
    return {"kind": "slides", "slides": slides, "omitted_images": budget.omitted}


def text_view(data: bytes, file_format: str) -> dict:
    text = decode_text(data)
    truncated = len(text) > MAX_TEXT_CHARS
    return {"kind": "text", "text": text[:MAX_TEXT_CHARS], "markdown": file_format == "md", "truncated": truncated}


def build_view(data: bytes, file_format: str) -> dict:
    """View of a file according to its format; ValueError for a format without a view."""
    if file_format in PDF_KINDS:
        return {"kind": "pdf"}
    if file_format == "docx":
        return docx_view(data)
    if file_format == "pptx":
        return pptx_view(data)
    if file_format in ("txt", "md"):
        return text_view(data, file_format)
    raise ValueError(f"no viewer for format {file_format!r}")
