"""Checks every AI output passes before anyone sees it (plan §3.4).

- An identifier must be one of the candidates the model was given.
- A number in generated text must appear in the evidence computed by code.
- Required facts (invoice/PO references, amounts) must survive a rewrite verbatim.
- Text is cleaned of control characters and length-limited.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from decimal import Decimal, InvalidOperation
from typing import Any

_NUMBER = re.compile(r"(?<![\w.])-?\d[\d,]*(?:\.\d+)?")
_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def clean_text(value: Any, max_len: int, *, single_line: bool = False) -> str:
    text = _CONTROL.sub(" ", str(value or ""))
    if single_line:
        text = " ".join(text.replace("\r", " ").replace("\n", " ").split())
    else:
        text = "\n".join(" ".join(line.split()) for line in text.replace("\r", "").split("\n"))
    return text.strip()[:max_len]


def choice_in(choice: Any, allowed: Iterable[str]) -> str | None:
    """The model's pick if it is one of the ids it was offered, else None (discarded)."""
    if choice is None:
        return None
    value = str(choice).strip()
    return value if value in set(allowed) else None


def _canonical(token: str) -> str | None:
    try:
        number = Decimal(token.replace(",", ""))
    except InvalidOperation:
        return None
    return format(number.normalize(), "f")  # "12,000.00", "12000" -> "12000"


def numbers_in(text: str) -> set[str]:
    out: set[str] = set()
    for token in _NUMBER.findall(text or ""):
        canonical = _canonical(token)
        if canonical is not None:
            out.add(canonical.lstrip("-"))
    return out


def evidence_numbers(*sources: Any) -> set[str]:
    """Every number anywhere in the given (nested) evidence."""
    found: set[str] = set()

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            for v in node.values():
                walk(v)
        elif isinstance(node, (list, tuple, set)):
            for v in node:
                walk(v)
        elif node is not None and not isinstance(node, bool):
            found.update(numbers_in(str(node)))

    for s in sources:
        walk(s)
    return found


def unsupported_numbers(text: str, allowed: set[str]) -> list[str]:
    return sorted(n for n in numbers_in(text) if n not in allowed)


def missing_facts(text: str, facts: Iterable[str]) -> list[str]:
    return [f for f in facts if f and f not in text]
