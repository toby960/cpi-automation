"""PDF writing for the demo seed and tests. All content is fictional.

``build_pdf`` makes a bare single-page PDF of plain text lines: tests use it to exercise the
extractor on exact text. ``Canvas`` draws laid-out pages (filled shapes, rules, aligned text in
the standard Helvetica fonts, document metadata) for professional-looking supplier documents;
see ``app.seed.documents``. Both write a real text layer, so the extractor reads them the same
way it reads a supplier's PDF. No dependency beyond pypdf's bundled font metrics.

The ``javascript`` option exists only so tests can prove that active PDFs are rejected."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime

try:  # Adobe core-14 metrics ship with pypdf (a runtime dependency): exact text widths.
    from pypdf._codecs.core_font_metrics import CORE_FONT_METRICS

    _WIDTHS: dict[str, dict[str, float]] = {
        name: dict(CORE_FONT_METRICS[name].character_widths)
        for name in ("Helvetica", "Helvetica-Bold")
    }
except (ImportError, KeyError, AttributeError):  # pragma: no cover - layout degrades only
    _WIDTHS = {}

PAGE_WIDTH, PAGE_HEIGHT = 612.0, 792.0  # US Letter, points

Color = tuple[float, float, float]
BLACK: Color = (0.0, 0.0, 0.0)

_FONTS = {"regular": ("F1", "Helvetica"), "bold": ("F2", "Helvetica-Bold")}


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def _num(value: float) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".") or "0"


def _rgb(color: Color) -> str:
    return " ".join(_num(c) for c in color)


def text_width(text: str, size: float, weight: str = "regular") -> float:
    widths = _WIDTHS.get(_FONTS[weight][1], {})
    default = widths.get("default", 556)
    return sum(widths.get(ch, default) for ch in text) * size / 1000


def fit_text(text: str, size: float, max_width: float, weight: str = "regular") -> list[str]:
    """Greedy word wrap to ``max_width`` points."""
    lines: list[str] = []
    current = ""
    for word in text.split():
        candidate = f"{current} {word}".strip()
        if current and text_width(candidate, size, weight) > max_width:
            lines.append(current)
            current = word
        else:
            current = candidate
    if current:
        lines.append(current)
    return lines or [""]


@dataclass
class Canvas:
    """A minimal page-description builder. Coordinates are PDF points from the bottom left."""

    pages: list[list[str]] = field(default_factory=lambda: [[]])

    @property
    def _ops(self) -> list[str]:
        return self.pages[-1]

    def new_page(self) -> None:
        self.pages.append([])

    def rect(
        self,
        x: float,
        y: float,
        w: float,
        h: float,
        fill: Color | None = None,
        stroke: Color | None = None,
        line_width: float = 0.75,
        radius: float = 0,
    ) -> None:
        ops = ["q"]
        if fill:
            ops.append(f"{_rgb(fill)} rg")
        if stroke:
            ops.append(f"{_rgb(stroke)} RG {_num(line_width)} w")
        ops.append(self._rect_path(x, y, w, h, radius))
        ops.append("B" if fill and stroke else "f" if fill else "S")
        ops.append("Q")
        self._ops.append(" ".join(ops))

    @staticmethod
    def _rect_path(x: float, y: float, w: float, h: float, r: float) -> str:
        if r <= 0:
            return f"{_num(x)} {_num(y)} {_num(w)} {_num(h)} re"
        k = r * 0.5523  # Bezier approximation of a quarter circle
        x2, y2 = x + w, y + h

        def pt(*coords: float) -> str:
            return " ".join(_num(v) for v in coords)

        return " ".join(
            [
                f"{pt(x + r, y)} m",
                f"{pt(x2 - r, y)} l",
                f"{pt(x2 - r + k, y, x2, y + r - k, x2, y + r)} c",
                f"{pt(x2, y2 - r)} l",
                f"{pt(x2, y2 - r + k, x2 - r + k, y2, x2 - r, y2)} c",
                f"{pt(x + r, y2)} l",
                f"{pt(x + r - k, y2, x, y2 - r + k, x, y2 - r)} c",
                f"{pt(x, y + r)} l",
                f"{pt(x, y + r - k, x + r - k, y, x + r, y)} c",
                "h",
            ]
        )

    def line(
        self, x1: float, y1: float, x2: float, y2: float, color: Color, width: float = 0.75
    ) -> None:
        self._ops.append(
            f"q {_rgb(color)} RG {_num(width)} w {_num(x1)} {_num(y1)} m "
            f"{_num(x2)} {_num(y2)} l S Q"
        )

    def text(
        self,
        x: float,
        y: float,
        value: str,
        size: float = 9,
        weight: str = "regular",
        color: Color = BLACK,
        align: str = "left",
        tracking: float = 0,
    ) -> None:
        width = text_width(value, size, weight) + tracking * max(len(value) - 1, 0)
        if align == "right":
            x -= width
        elif align == "center":
            x -= width / 2
        # Character spacing (Tc) is graphics state and outlives ET: set it on every call.
        spacing = f"{_num(tracking)} Tc "
        self._ops.append(
            f"BT {spacing}/{_FONTS[weight][0]} {_num(size)} Tf {_rgb(color)} rg "
            f"1 0 0 1 {_num(x)} {_num(y)} Tm ({_escape(value)}) Tj ET"
        )

    def render(self, *, title: str, author: str, subject: str, created: datetime) -> bytes:
        info = (
            f"<< /Title ({_escape(title)}) /Author ({_escape(author)}) "
            f"/Subject ({_escape(subject)}) /Creator (Construction Ops demo seed) "
            f"/Producer (Construction Ops) "
            f"/CreationDate (D:{created.strftime('%Y%m%d%H%M%S')}Z) >>"
        )
        fonts = " ".join(
            f"/{ref} << /Type /Font /Subtype /Type1 /BaseFont /{name} /Encoding /WinAnsiEncoding >>"
            for ref, name in _FONTS.values()
        )
        n_pages = len(self.pages)
        # 1 catalog, 2 pages, 3 info, then (page, content) pairs.
        kids = " ".join(f"{4 + 2 * i} 0 R" for i in range(n_pages))
        objects: list[bytes] = [
            b"<< /Type /Catalog /Pages 2 0 R >>",
            f"<< /Type /Pages /Kids [{kids}] /Count {n_pages} >>".encode(),
            info.encode("cp1252"),
        ]
        for i, ops in enumerate(self.pages):
            stream = "\n".join(ops).encode("cp1252")
            objects.append(
                (
                    f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {_num(PAGE_WIDTH)} "
                    f"{_num(PAGE_HEIGHT)}] /Contents {5 + 2 * i} 0 R "
                    f"/Resources << /Font << {fonts} >> >> >>"
                ).encode()
            )
            objects.append(
                f"<< /Length {len(stream)} >>\nstream\n".encode() + stream + b"\nendstream"
            )
        return _assemble(objects, info_ref=3)


def _assemble(
    objects: Sequence[bytes], info_ref: int | None = None, *, binary_marker: bool = True
) -> bytes:
    # The comment of high-bit bytes tells tools the file holds binary data (PDF 1.4 §3.4.1).
    out = bytearray(b"%PDF-1.4\n" + (b"%\xe2\xe3\xcf\xd3\n" if binary_marker else b""))
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + body + b"\nendobj\n"
    xref = len(out)
    out += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode()
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    info = f" /Info {info_ref} 0 R" if info_ref else ""
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R{info} >>\nstartxref\n{xref}\n%%EOF\n"
    ).encode()
    return bytes(out)


def build_pdf(lines: list[str], *, javascript: str | None = None) -> bytes:
    """A bare single-page PDF of plain text lines (tests and extractor fixtures)."""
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
    return _assemble([o.encode("latin-1") for o in objects], binary_marker=False)
