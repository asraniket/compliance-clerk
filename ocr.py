"""
ocr.py — PDF text extraction with OCR fallback.

Commit: feat: implement PDF extraction with OCR fallback

Strategy:
  1. Try pdfplumber (native text layer)
  2. If < 100 chars → OCR via PyMuPDF + pytesseract
  For Lease Deeds only the first MAX_LEASE_PAGES pages are processed.
"""


from __future__ import annotations

import logging
from pathlib import Path

import pdfplumber
import pytesseract
import fitz  # PyMuPDF
from PIL import Image
import io

logger = logging.getLogger(__name__)

# Maximum characters returned to LLM
MAX_CHARS = 4000
# Resolution for raster conversion
OCR_DPI = 200
# Minimum native-text threshold
MIN_TEXT_LEN = 100
# Lease deed page limit
MAX_LEASE_PAGES = 3


def extract_text(pdf_path: str, max_pages: int = 5) -> str:
    """
    Extract text from a PDF file.

    Args:
        pdf_path:  Absolute path to the PDF.
        max_pages: Page limit (caller decides; Lease Deeds pass 3).

    Returns:
        Extracted text, truncated to MAX_CHARS.
    """
    path = Path(pdf_path)
    if not path.exists():
        raise FileNotFoundError(f"PDF not found: {pdf_path}")

    text = _try_pdfplumber(pdf_path, max_pages)

    if len(text.strip()) < MIN_TEXT_LEN:
        logger.info("[OCR] Native text too short (%d chars) — falling back to OCR: %s",
                    len(text.strip()), path.name)
        text = _ocr_fallback(pdf_path, max_pages)
    else:
        logger.debug("[pdfplumber] Extracted %d chars from %s", len(text), path.name)

    truncated = text[:MAX_CHARS]
    if len(text) > MAX_CHARS:
        logger.debug("[ocr] Text truncated from %d → %d chars", len(text), MAX_CHARS)

    return truncated


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------

def _try_pdfplumber(pdf_path: str, max_pages: int) -> str:
    """Extract text with pdfplumber (fast, accurate for digital PDFs)."""
    parts: list[str] = []
    try:
        with pdfplumber.open(pdf_path) as pdf:
            pages = pdf.pages[:max_pages]
            for page in pages:
                page_text = page.extract_text() or ""
                parts.append(page_text)
    except Exception as exc:
        logger.warning("[pdfplumber] Failed on %s: %s", pdf_path, exc)
    return "\n".join(parts)


def _ocr_fallback(pdf_path: str, max_pages: int) -> str:
    """Rasterise pages with PyMuPDF then run pytesseract OCR."""
    parts: list[str] = []
    try:
        doc = fitz.open(pdf_path)
        page_count = min(len(doc), max_pages)
        for page_num in range(page_count):
            page = doc[page_num]
            # Render at OCR_DPI
            zoom = OCR_DPI / 72  # 72 is PDF default DPI
            mat = fitz.Matrix(zoom, zoom)
            pix = page.get_pixmap(matrix=mat, colorspace=fitz.csGRAY)
            img_bytes = pix.tobytes("png")

            image = Image.open(io.BytesIO(img_bytes)).convert("L")
            # pytesseract with English + Gujarati language packs
            try:
                text = pytesseract.image_to_string(
                    image,
                    lang="eng+guj",
                    config="--psm 6",
                )
            except pytesseract.TesseractError:
                # Fallback to English only if Gujarati pack not installed
                logger.warning("[OCR] Gujarati lang pack unavailable — using eng only")
                text = pytesseract.image_to_string(image, lang="eng", config="--psm 6")

            parts.append(text)
        doc.close()
    except Exception as exc:
        logger.error("[OCR] Fatal error on %s: %s", pdf_path, exc)

    return "\n".join(parts)
