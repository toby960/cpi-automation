"""Text-layer extraction from stored documents (no AI involved)."""

from __future__ import annotations

import io
import logging
from dataclasses import dataclass

from pypdf import PdfReader
from pypdf.errors import PdfReadError

logger = logging.getLogger(__name__)

PDF = "application/pdf"
IMAGE_TYPES = frozenset({"image/jpeg", "image/png"})


@dataclass(frozen=True)
class DocumentText:
    text: str | None
    truncated: bool
    page_count: int | None


def extract_text(data: bytes, content_type: str, max_chars: int) -> DocumentText:
    """Return the PDF text layer. Images and scanned PDFs return text=None:
    OCR is a separate provider (mock today), so those go to the vision path or review."""
    if content_type != PDF:
        return DocumentText(text=None, truncated=False, page_count=None)
    try:
        reader = PdfReader(io.BytesIO(data))
        pages = [page.extract_text() or "" for page in reader.pages]
    except (PdfReadError, ValueError, KeyError) as exc:
        logger.warning("pdf_text_extraction_failed", extra={"error_type": type(exc).__name__})
        return DocumentText(text=None, truncated=False, page_count=None)
    text = "\n".join(pages).strip()
    truncated = len(text) > max_chars
    return DocumentText(text=text[:max_chars] or None, truncated=truncated, page_count=len(pages))
