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
# Action types (the *value* of /S in an action dictionary) that run code, open other files or
# programs, or send data out (QA SEC-04). GoTo (same document) and user-clicked web links stay.
_DENIED_ACTIONS = frozenset(
    {
        "/JavaScript",
        "/Launch",
        "/GoToR",
        "/GoToE",
        "/SubmitForm",
        "/ImportData",
        "/RichMediaExecute",
        "/Rendition",
        "/Movie",
        "/Sound",
    }
)
# Keys whose actions run without a click (document open, page open, field events).
_AUTOMATIC_ACTION_KEYS = frozenset({"/OpenAction", "/AA"})
# Schemes a user-clicked /URI link may use; anything else (file:, smb:, javascript:) is refused.
_SAFE_URI_PREFIXES = ("http://", "https://", "mailto:")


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


def _is_denied_action(action: dict[object, object], automatic: bool) -> bool:
    kind = str(action.get("/S", ""))
    if kind in _DENIED_ACTIONS:
        return True
    if kind == "/URI":
        if automatic:  # a web request made just by opening the file
            return True
        target = action.get("/URI")
        target = target.get_object() if hasattr(target, "get_object") else target
        uri = str(target or "").strip().lower()
        return not uri.startswith(_SAFE_URI_PREFIXES)
    return False


def _contains_active_content(reader: PdfReader) -> bool:
    seen: set[tuple[int, bool]] = set()

    def walk(obj: object, depth: int, automatic: bool) -> bool:
        resolved = obj.get_object() if hasattr(obj, "get_object") else obj
        # Keyed on the resolved object (cached by the reader, so its id is stable); an
        # IndirectObject wrapper is a temporary whose id can be reused.
        if depth > 25 or (id(resolved), automatic) in seen:
            return False
        seen.add((id(resolved), automatic))
        if isinstance(resolved, dict):
            if any(key in resolved for key in _ACTIVE_PDF_KEYS):
                return True
            if _is_denied_action(resolved, automatic):
                return True
            return any(
                walk(v, depth + 1, automatic or k in _AUTOMATIC_ACTION_KEYS)
                for k, v in resolved.items()
            )
        if isinstance(resolved, list):
            return any(walk(v, depth + 1, automatic) for v in resolved)
        return False

    return walk(reader.trailer, 0, False)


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
        raise UnsafeFileError(
            "PDFs with scripts, attachments, launch or form-submit actions, links to other "
            "files, or automatic web links are not accepted"
        )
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
