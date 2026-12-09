"""
src/ingestion/ocr.py

Reads PDF pages that have no text layer (scans, photos of slides) with a
local OCR engine: RapidOCR, PP-OCRv5 models (Latin recognition: French
accents) run by onnxruntime. Nothing leaves the computer.

Chosen by measure (evaluation/ocr_bench.py, 6 pages written by hand):
96 % of the words found, ~7 s per page on a laptop CPU, ~750 MB at most,
against PP-OCRv6 (fewer wrong letters but glued words, "nomdu") and docTR
(more errors on a blurry page, 1.1 GB, 24 s to load).

Detection boxes are narrowed (unclip_ratio 1.3 instead of 1.6): with the
default, boxes of closely spaced lines overlap, a whole paragraph is read as
gibberish and dropped by the confidence filter.
"""

import logging
import threading
from typing import Callable, Optional

from src import workspace
from src.config import OCR_MIN_CONFIDENCE

logger = logging.getLogger(__name__)

RENDER_SCALE = 3          # 216 dpi: small slide text stays readable
UNCLIP_RATIO = 1.3

_engine: Optional[Callable] = None
_lock = threading.Lock()   # sync and imports run in threads: one OCR at a time
# File being read by OCR and how far ("page 23 of 37"), shown while it lasts
_progress: Optional[dict] = None


def progress(file_name: Optional[str] = None) -> Optional[dict]:
    """{"file", "page" (pages read), "pages" (pages to read)} of the OCR running now, for this file if given."""
    current = _progress
    if current is None or (file_name is not None and current["file"] != file_name):
        return None
    if current.get("workspace", workspace.LOCAL) != workspace.current():
        return None     # another account's file: not even its name is shown
    return {k: v for k, v in current.items() if k != "workspace"}


def _load():
    import numpy as np
    from rapidocr import RapidOCR
    from rapidocr.utils.typings import LangRec, ModelType, OCRVersion
    ocr = RapidOCR(params={
        "Det.ocr_version": OCRVersion.PPOCRV5, "Det.model_type": ModelType.MOBILE,
        "Det.unclip_ratio": UNCLIP_RATIO,
        "Rec.ocr_version": OCRVersion.PPOCRV5, "Rec.model_type": ModelType.MOBILE, "Rec.lang_type": LangRec.LATIN,
        "Global.text_score": OCR_MIN_CONFIDENCE,
    })

    def read(image) -> list[tuple[str, float]]:
        out = ocr(np.array(image))
        return list(zip(out.txts or (), (float(s) for s in (out.scores or ())), strict=True))
    return read


def _read_lines(image) -> list[tuple[str, float]]:
    global _engine
    if _engine is None:
        logger.info("OCR: loading RapidOCR (PP-OCRv5, latin)")
        _engine = _load()
    return _engine(image)


def read_pages(pdf_bytes: bytes, page_numbers: list[int], file_name: Optional[str] = None) -> dict[int, str]:
    """
    Text read on these pages (numbered from 1), one line per detected line.
    A page that fails or where nothing is read is left out; never raises for
    one page, so a bad page does not stop the file.
    """
    if not page_numbers:
        return {}
    import pypdfium2 as pdfium
    global _progress
    texts = {}
    with _lock:
        try:
            pdf = pdfium.PdfDocument(pdf_bytes)
        except Exception as e:      # a PDF pypdf tolerates but PDFium does not open: no OCR, the file stays readable
            logger.warning(f"OCR: document not opened ({type(e).__name__}: {e})")
            return {}
        _progress = {"file": file_name, "page": 0, "pages": len(page_numbers), "workspace": workspace.current()}
        try:
            for done, number in enumerate(page_numbers):
                _progress = {**_progress, "page": done + 1}
                try:
                    image = pdf[number - 1].render(scale=RENDER_SCALE).to_pil().convert("RGB")
                    lines = [text.strip() for text, score in _read_lines(image)
                             if text.strip() and score >= OCR_MIN_CONFIDENCE]
                except Exception as e:
                    logger.warning(f"OCR: page {number} unreadable ({type(e).__name__}: {e})")
                    continue
                if lines:
                    texts[number] = "\n".join(lines)
        finally:
            _progress = None
            pdf.close()
    logger.info(f"OCR: {len(texts)}/{len(page_numbers)} page(s) read")
    return texts
