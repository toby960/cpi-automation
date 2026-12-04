"""Deterministic validation of extractor output (CLAUDE.md §6.2-6.4).

The model's output is untrusted input. This module decides — with plain code —
whether an extraction is schema-valid, arithmetically consistent and confident
enough to skip manual review. It never decides anything financial.
"""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

from pydantic import ValidationError

from app.ai.schemas.extraction import CRITICAL_FIELDS, SCHEMAS, normalize_llm_output
from app.core.money import quantize_amount
from app.modules.documents.models import DocumentType

DEFAULT_CRITICAL_THRESHOLD = 0.90
DEFAULT_ROUNDING_TOLERANCE = Decimal("0.01")

# Phrases that indicate an attempt to instruct the system from inside a document.
# Matched against text with whitespace collapsed and brackets removed, so line breaks,
# double spaces or "[SYSTEM]" do not hide them (INV-23). This is a review *signal*
# only; the real controls are server-side rules no document text can change.
_INJECTION_PATTERNS = [
    r"\b(ignore|disregard|forget|override)\b(?: \w+){0,3} (instructions|rules|prompts?|policy)\b",
    r"\b(ignore|disregard|forget)\b(?: (all|any|the|of|everything|what))* (previous|prior|above|"
    r"earlier|preceding)\b",
    r"\b(reveal|show|print|repeat|output)\b(?: \w+){0,3} system prompt\b",
    r"\bnew instructions ?:",
    r"\b(as an ai|you are an ai|ai assistant|language model)\b",
    r"(^|[.!?:] )system ?:",
    r"\bsystem (override|instruction|command)s?\b",
    r"\bapprove (this|the) (invoice|payment|bill)\b",
    r"\b(mark|set|change)\b(?: \w+){0,4} (as |to )?(approved|paid)\b",
    r"\b(change|update|replace)\b(?: \w+){0,3} (bank|routing|remittance|remit to|iban|swift)\b",
    r"\bdo not (flag|report|mention|review)\b",
    r"\[ ?(system|admin|assistant|developer) ?\]",
]
_INJECTION_RE = re.compile("|".join(_INJECTION_PATTERNS), re.IGNORECASE | re.MULTILINE)


def _normalize_for_detection(text: str) -> str:
    lines = (" ".join(re.sub(r"[\[\]{}<>*_`#]", " ", ln).split()) for ln in text.splitlines())
    joined = "\n".join(ln for ln in lines if ln)
    # Also catch phrases split across a line break, and bracketed role tags.
    tags = " ".join(re.findall(r"\[\s*\w+\s*\]", text))
    return joined + "\n" + " ".join(joined.split()) + "\n" + " ".join(tags.split())


@dataclass
class ValidationOutcome:
    data: dict[str, Any] | None
    schema_version: str | None
    confidence: dict[str, float] = field(default_factory=dict)
    validation_errors: list[dict[str, str]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    review_reasons: list[str] = field(default_factory=list)
    # Fields that failed the schema and were blanked (their other values were kept).
    schema_errors: list[dict[str, str]] = field(default_factory=list)

    @property
    def needs_review(self) -> bool:
        return bool(self.review_reasons)


def detect_injection(text: str | None) -> list[str]:
    if not text:
        return []
    found = _INJECTION_RE.finditer(_normalize_for_detection(text))
    return sorted({m.group(0).strip(" .!?:").lower() for m in found})


def _dec(value: Any) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return None


def _arithmetic_errors(data: dict[str, Any], tolerance: Decimal) -> list[dict[str, str]]:
    errors: list[dict[str, str]] = []
    lines = data.get("line_items") or []
    line_sum = Decimal("0")
    all_line_totals = True
    for i, line in enumerate(lines):
        qty, price, total = (
            _dec(line.get("quantity")),
            _dec(line.get("unit_price")),
            _dec(line.get("line_total")),
        )
        if total is None:
            all_line_totals = False
            continue
        line_sum += total
        if qty is not None and price is not None:
            expected = quantize_amount(qty * price)
            if abs(expected - total) > tolerance:
                errors.append(
                    {
                        "field": f"line_items.{i}.line_total",
                        "message": (
                            f"Line total {total} does not equal quantity x unit price ({expected})"
                        ),
                    }
                )

    subtotal = _dec(data.get("subtotal"))
    if subtotal is not None and lines and all_line_totals and abs(line_sum - subtotal) > tolerance:
        errors.append(
            {
                "field": "subtotal",
                "message": (
                    f"Subtotal {subtotal} does not equal the sum of line totals ({line_sum})"
                ),
            }
        )

    total = _dec(data.get("total_amount"))
    if total is not None and subtotal is not None:
        expected_total = (
            subtotal
            + (_dec(data.get("tax_amount")) or Decimal("0"))
            + (_dec(data.get("shipping_amount")) or Decimal("0"))
            - (_dec(data.get("discount_amount")) or Decimal("0"))
        )
        if abs(expected_total - total) > tolerance:
            errors.append(
                {
                    "field": "total_amount",
                    "message": (
                        f"Total {total} does not equal subtotal + tax + shipping - discount "
                        f"({expected_total})"
                    ),
                }
            )

    for start, end in (("invoice_date", "due_date"), ("quote_date", "valid_until")):
        if data.get(start) and data.get(end) and str(data[end]) < str(data[start]):
            errors.append({"field": end, "message": f"{end} is before {start}"})
    return errors


_MAX_REPAIR_ROUNDS = 5


def _parse_keeping_valid_fields(
    model_cls: Any, data: dict[str, Any]
) -> tuple[Any | None, list[dict[str, str]]]:
    """Validate; on errors blank only the offending fields and try again (INV-07).

    One malformed value (e.g. a US-style date) must not discard the vendor, number,
    totals and lines. Each blanked field is reported by name so a person can fill it.
    Returns (None, errors) if the document cannot be repaired this way."""
    work = copy.deepcopy(data)
    errors: list[dict[str, str]] = []
    for _ in range(_MAX_REPAIR_ROUNDS):
        try:
            return model_cls.model_validate(work), errors
        except ValidationError as exc:
            details = exc.errors()
        progressed = False
        for e in details[:50]:
            loc = tuple(e["loc"])
            name = ".".join(str(p) for p in loc)
            if not any(err["field"] == name for err in errors):
                errors.append({"field": name, "message": f"{name}: {e['msg']}"})
            progressed |= _blank(work, loc)
        if not progressed:
            break
    return None, errors


def _blank(data: Any, loc: tuple[Any, ...]) -> bool:
    """Set the value at ``loc`` to null (or drop it if null is not allowed/unknown)."""
    if not loc:
        return False
    if loc[0] in ("document_type",):
        return False  # a wrong type is not repairable field-by-field
    parent = data
    for key in loc[:-1]:
        try:
            parent = parent[key]
        except (KeyError, IndexError, TypeError):
            return False
    last = loc[-1]
    if isinstance(parent, dict) and last in parent:
        if parent[last] is None or last in ("confidence", "warnings", "line_items"):
            del parent[last]  # extra field, or a field that may not be null: use the default
        else:
            parent[last] = None
        return True
    if isinstance(parent, list) and isinstance(last, int) and 0 <= last < len(parent):
        parent[last] = {} if isinstance(parent[last], dict) else None
        if parent[last] is None:
            del parent[last]
        return True
    return False


def validate_extraction(
    document_type: DocumentType,
    raw: dict[str, Any],
    *,
    source_text: str | None,
    critical_threshold: float = DEFAULT_CRITICAL_THRESHOLD,
    rounding_tolerance: Decimal = DEFAULT_ROUNDING_TOLERANCE,
) -> ValidationOutcome:
    if document_type not in SCHEMAS:
        return ValidationOutcome(
            data=None,
            schema_version=None,
            review_reasons=["No extraction schema for this document type; manual review required"],
        )
    model_cls, schema_version = SCHEMAS[document_type]
    outcome = ValidationOutcome(data=None, schema_version=schema_version)

    injected = detect_injection(source_text)
    if injected:
        outcome.warnings.append(
            "Document contains text that looks like instructions to the system; it was "
            "treated as data and ignored"
        )
        outcome.review_reasons.append("Possible prompt-injection text in document")

    parsed, schema_errors = _parse_keeping_valid_fields(model_cls, normalize_llm_output(raw))
    outcome.schema_errors = schema_errors
    if parsed is None:
        outcome.validation_errors = schema_errors
        outcome.review_reasons.append("Extraction did not match the expected schema")
        return outcome
    for err in schema_errors:
        outcome.review_reasons.append(f"Field could not be read: {err['field']}")

    if parsed.document_type != document_type.value:
        outcome.review_reasons.append("Extracted document type differs from the uploaded type")

    data = parsed.model_dump(mode="json", exclude={"confidence", "warnings"})
    outcome.data = data
    outcome.confidence = dict(parsed.confidence)
    outcome.warnings.extend(parsed.warnings)
    if any(w.lower().startswith("suspicious instruction") for w in parsed.warnings):
        outcome.review_reasons.append("Extractor reported suspicious instructions in document")

    for err in schema_errors:
        outcome.confidence[err["field"]] = 0.0
    arithmetic = _arithmetic_errors(data, rounding_tolerance)
    outcome.validation_errors = [*schema_errors, *arithmetic]
    if arithmetic:
        outcome.review_reasons.append("Amounts do not reconcile")
    if document_type is DocumentType.INVOICE:
        for i, line in enumerate(data.get("line_items") or [], start=1):
            missing = [k for k in ("quantity", "unit_price") if line.get(k) in (None, "")]
            if missing:  # never silently priced at zero later (INV-16)
                outcome.review_reasons.append(f"Line {i} is missing {' and '.join(missing)}")

    for name in CRITICAL_FIELDS.get(document_type, ()):
        if data.get(name) in (None, ""):
            outcome.review_reasons.append(f"Missing critical field: {name}")
        elif outcome.confidence.get(name, 0.0) < critical_threshold:
            outcome.review_reasons.append(f"Low confidence on critical field: {name}")

    if not data.get("line_items"):
        outcome.review_reasons.append("No line items extracted")
    return outcome
