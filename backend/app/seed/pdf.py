"""Builds small, valid single-page PDFs with a real text layer (demo seed and tests).
All content is fictional. The ``javascript`` option exists only so tests can prove that
active PDFs are rejected on upload."""

from __future__ import annotations


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def build_pdf(lines: list[str], *, javascript: str | None = None) -> bytes:
    stream = (
        "BT /F1 10 Tf 50 750 Td 13 TL " + " ".join(f"({_escape(ln)}) Tj T*" for ln in lines) + " ET"
    )
    catalog = "<< /Type /Catalog /Pages 2 0 R"
    if javascript is not None:
        catalog += f" /OpenAction << /S /JavaScript /JS ({_escape(javascript)}) >>"
    catalog += " >>"
    objects = [
        catalog,
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(stream.encode('latin-1'))} >>\nstream\n{stream}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n{body}\nendobj\n".encode("latin-1")
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()
    )
    return bytes(out)
