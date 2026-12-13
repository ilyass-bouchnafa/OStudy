import logging
import tempfile
import os

# Import document loaders from LangChain # Each loader is specialized for one document format
from langchain_community.document_loaders import (
    PyPDFLoader,
    Docx2txtLoader,
    TextLoader,
)
from pptx import Presentation
from pptx.enum.shapes import MSO_SHAPE_TYPE

from src.config import OCR_ENABLED, OCR_MAX_PAGES, OCR_MIN_CHARS
from src.ingestion import ocr
from src.ingestion.glyphs import clean_glyphs

logger = logging.getLogger(__name__)

# Formats read as PDF: real PDFs, and Google Docs / Slides exported to PDF
PDF_FORMATS = ("pdf", "gdoc", "gslides")

# Version of the reading rules, kept per file in the registry: a PDF read by
# an older version is read again at the next sync (2: OCR of pages without text)
EXTRACTION_VERSION = 2 if OCR_ENABLED else 1


def _ocr_blank_pages(file_bytes: bytes, texts: dict[int, str], file_name: str) -> dict[int, str]:
    """Text read by OCR on the pages with (almost) no text layer, when it reads more."""
    if not OCR_ENABLED:
        return {}
    blank = [number for number, text in texts.items() if len(text) < OCR_MIN_CHARS]
    if not blank:
        return {}
    if len(blank) > OCR_MAX_PAGES:
        logger.warning(f"{file_name}: {len(blank)} pages without text, only the first {OCR_MAX_PAGES} are read by OCR")
        blank = blank[:OCR_MAX_PAGES]
    logger.info(f"{file_name}: {len(blank)} page(s) without text, read by OCR")
    read = ocr.read_pages(file_bytes, blank, file_name=file_name)
    return {number: text for number, text in read.items() if len(text) > len(texts[number])}


def _shape_texts(shapes) -> list[str]:
    """
    Text of a slide's shapes: text frames, table cells, and shapes nested
    in groups (recursively).
    """
    texts = []
    for shape in shapes:
        if shape.shape_type == MSO_SHAPE_TYPE.GROUP:
            texts.extend(_shape_texts(shape.shapes))
        elif shape.has_text_frame:
            texts.append(shape.text_frame.text)
        elif shape.has_table:
            for row in shape.table.rows:
                texts.append(" | ".join(cell.text for cell in row.cells))
    return [t.strip() for t in texts if t.strip()]

def extract_text_from_bytes(file_bytes: bytes, file_name: str, file_format: str) -> list[dict]:
    """ 
    Extract text content from a file according to its format. 
    Strategy: 
    --------- 
    Since most LangChain loaders expect a physical file path, 
    the file is first written into a temporary file.

    The appropriate loader is then selected depending on the format. After extraction: 
    - text content is collected 
    - page numbers are preserved when possible 
    - the temporary file is deleted

    Parameters 
    ---------- 
    file_bytes : bytes 
        Binary content of the file. 
        
    file_name : str 
        Original file name used for metadata tracking. 
    
    file_format : str 
        File format identifier: "pdf", "docx", "txt", "md", "pptx"

    Returns 
    ------- 
    list[dict] 
        A list of dictionaries containing: 
        - text 
        - page 
        - source 
        - total_pages 
    """

    # Initialize the result list 
    # Each extracted page/section will be stored here
    pages = []

    # ---------------------------------------------------------
    # STEP 1: Create a temporary file 
    # ---------------------------------------------------------
    # LangChain loaders require a real file path, 
    # so the bytes must first be written to disk temporarily.

    # Build the file extension dynamically
    # Google Docs / Slides arrive as exported PDFs (see gdrive_loader)
    suffix = ".pdf" if file_format in PDF_FORMATS else f".{file_format}"

    # Create a temporary file with the correct extension
    # delete=False ensures the file remains accessible after closing
    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:

        # Write the binary content into the temporary file
        tmp.write(file_bytes)

        # Store the generated temporary path
        tmp_path = tmp.name
    
    try:

        # ---------------------------------------------------------
        # STEP 2: Process PDF files (and Google Docs / Slides exported to PDF)
        # ---------------------------------------------------------
        if file_format in PDF_FORMATS:

            # Use PyPDFLoader to split the PDF page by page
            loader = PyPDFLoader(tmp_path)

            # Load all pages into LangChain documents
            docs = loader.load()

            # LangChain starts page numbering at 0 so +1 gives human-readable numbering
            texts = {doc.metadata.get("page", 0) + 1: doc.page_content.strip() for doc in docs}

            # Pages without a text layer (scans, photos of slides) are read by OCR
            read_by_ocr = _ocr_blank_pages(file_bytes, texts, file_name)

            for number, text in texts.items():
                text = read_by_ocr.get(number, text)

                # Ignore empty pages
                if text:
                    pages.append({
                        "text": text,
                        "page": number,
                        "source": file_name,

                        # Store total number of pages
                        "total_pages": len(docs),
                        **({"ocr": True} if number in read_by_ocr else {}),
                    })

        # ---------------------------------------------------------
        # STEP 3: Process DOCX files
        # ---------------------------------------------------------
        elif file_format == "docx":

            # Use Docx2txtLoader for Word files
            loader = Docx2txtLoader(tmp_path)

            docs = loader.load()

            # DOCX does not preserve real page numbers,
            # so sections are indexed manually
            for i, doc in enumerate(docs):

                if doc.page_content.strip():

                    pages.append({
                        "text": doc.page_content.strip(),

                        # Simulated page numbering using section index
                        "page": i + 1,

                        "source": file_name,

                        "total_pages": len(docs)
                    })
        
        # ---------------------------------------------------------
        # STEP 4: Process TXT and Markdown files
        # ---------------------------------------------------------
        elif file_format in ("txt", "md"):

            # Load plain text using UTF-8 encoding
            loader = TextLoader(tmp_path, encoding="utf-8")

            docs = loader.load()

            # TXT and Markdown files do not contain pages,
            # so everything is merged into one page
            full_text = "\n".join([d.page_content for d in docs])

            if full_text.strip():

                pages.append({

                    "text": full_text.strip(),

                    "page": 1,

                    "source": file_name,

                    "total_pages": 1
                })
        
        # ---------------------------------------------------------
        # STEP 5: Process PowerPoint files
        # ---------------------------------------------------------
        elif file_format == "pptx":

            # python-pptx rather than UnstructuredPowerPointLoader: the latter
            # returned ONE document for the whole deck (every slide cited as
            # "page 1") and crashed natively (access violation) on Windows.
            slides = Presentation(tmp_path).slides

            # Each slide is treated as one page (speaker notes included:
            # they often hold the explanation the slide only hints at)
            for i, slide in enumerate(slides, start=1):

                texts = _shape_texts(slide.shapes)
                if slide.has_notes_slide and slide.notes_slide.notes_text_frame.text.strip():
                    texts.append(slide.notes_slide.notes_text_frame.text.strip())

                if texts:

                    pages.append({
                        "text": "\n".join(texts),

                        # Slide numbering starts at 1
                        "page": i,

                        "source": file_name,

                        "total_pages": len(slides)
                    })

        # ---------------------------------------------------------
        # Unknown format: fail loudly instead of returning [] silently
        # (a silent [] meant 0 chunks and a re-download at every sync)
        # ---------------------------------------------------------
        else:
            raise ValueError(f"Unsupported format: {file_format!r} ({file_name})")

    finally:

        # ---------------------------------------------------------
        # STEP 6: Delete temporary file
        # ---------------------------------------------------------
        # Always remove the temporary file,
        # even if an error occurs during extraction
        os.unlink(tmp_path)
    
    # ---------------------------------------------------------
    # STEP 7: Display extraction summary
    # ---------------------------------------------------------
    logger.info(f"{file_name} ({file_format}): {len(pages)} page(s)/section(s) extracted")

    # Bullets and symbols of fonts like Wingdings, glued to the words (src/ingestion/glyphs.py)
    return [{**page, "text": clean_glyphs(page["text"])} for page in pages]
