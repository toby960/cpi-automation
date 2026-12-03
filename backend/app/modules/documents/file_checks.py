"""Upload safety checks (CLAUDE.md §9.3). The declared content type and file
extension are ignored; the type is decided from the file's leading bytes."""

from __future__ import annotations

import io
import re
import unicodedata

from pypdf import PdfReader
from pypdf.errors import PdfReadError

from app.core.errors import AppError

_SIGNATURES: tuple[tuple[bytes, str], ...] = (
    (b"%PDF-", "application/pdf"),
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
)
# PDF features that can execute or carry payloads; not needed for invoices.
_ACTIVE_PDF_KEYS = ("/JavaScript", "/JS", "/Launch", "/EmbeddedFile", "/RichMedia", "/XFA")


class UnsupportedFileError(AppError):
    status_code = 415
    code = "unsupported_media_type"


class UnsafeFileError(AppError):
    status_code = 422
    code = "unsafe_file"


class FileTooLargeError(AppError):
    status_code = 413
    code = "payload_too_large"


def sniff_content_type(data: bytes) -> str:
    for signature, content_type in _SIGNATURES:
        if data.startswith(signature):
            return content_type
    raise UnsupportedFileError("Only PDF, PNG and JPEG files are accepted")


def _contains_active_content(reader: PdfReader) -> bool:
    seen: set[int] = set()

    def walk(obj: object, depth: int) -> bool:
        if depth > 25 or id(obj) in seen:
            return False
        seen.add(id(obj))
        resolved = obj.get_object() if hasattr(obj, "get_object") else obj
        if isinstance(resolved, dict):
            if any(key in resolved for key in _ACTIVE_PDF_KEYS):
                return True
            return any(walk(v, depth + 1) for v in resolved.values())
        if isinstance(resolved, list):
            return any(walk(v, depth + 1) for v in resolved)
        return False

    return walk(reader.trailer, 0)


def check_pdf(data: bytes) -> int:
    """Parse the PDF; reject corrupt files and active content. Returns page count."""
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise UnsafeFileError("Encrypted PDFs are not accepted")
        pages = len(reader.pages)
        active = _contains_active_content(reader)
    except UnsafeFileError:
        raise
    except (PdfReadError, ValueError, KeyError, TypeError, RecursionError) as exc:
        raise UnsafeFileError("The PDF could not be read; it may be damaged") from exc
    if active:
        raise UnsafeFileError("PDFs with scripts, attachments or launch actions are not accepted")
    if pages == 0:
        raise UnsafeFileError("The PDF has no pages")
    return pages


def sanitize_filename(name: str | None) -> str:
    """Keep a display-only filename: no paths, control characters or odd Unicode."""
    base = (name or "").replace("\\", "/").rsplit("/", 1)[-1]
    base = unicodedata.normalize("NFKC", base)
    base = re.sub(r"[\x00-\x1f\x7f]", "", base)
    base = re.sub(r"[^\w.\- ()&,]+", "_", base).strip(" .")
    return (base or "document")[:255]
