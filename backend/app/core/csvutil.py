"""CSV output that is safe to open in a spreadsheet.

Supplier-controlled text (vendor names, line descriptions) ends up in exports. A cell that
starts with ``= + - @`` (or tab / carriage return) can run as a formula, so it is prefixed
with ``'`` (OWASP "CSV injection")."""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Iterable
from decimal import Decimal
from typing import Any

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
# A plain signed decimal such as -550.00 or +3 is data, not a formula: leave it numeric so
# spreadsheet sums keep working (REP-03). Exponents and other syntax are not allowed here.
_PLAIN_NUMBER = re.compile(r"[+-]?\d+(\.\d+)?")


def csv_safe(value: Any) -> str:
    if isinstance(value, int | float | Decimal) and not isinstance(value, bool):
        return str(value)
    text = "" if value is None else str(value)
    if text.startswith(_FORMULA_PREFIXES) and not _PLAIN_NUMBER.fullmatch(text):
        return "'" + text
    return text


def to_csv(header: Iterable[str], rows: Iterable[Iterable[Any]]) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(list(header))
    for row in rows:
        writer.writerow([csv_safe(v) for v in row])
    return buf.getvalue()
