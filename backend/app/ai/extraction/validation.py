"""Deterministic validation of extractor output (CLAUDE.md §6.2-6.4).

The model's output is untrusted input. This module decides — with plain code —
whether an extraction is schema-valid, arithmetically consistent and confident
enough to skip manual review. It never decides anything financial.
"""

from __future__ import annotations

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
_INJECTION_PATTERNS = [
    r"ignore (all |any )?(previous|prior|above) (instructions|rules)",
    r"disregard (all |any )?(previous|prior|above)",
    r"\bsystem prompt\b",
    r"\bnew instructions\b",
    r"\b(as an ai|ai assistant|language model)\b",
    r"approve (this|the) (invoice|payment|bill)",
    r"(mark|set) (this|the) (invoice|bill) (as )?(approved|paid)",
    r"(change|update) (the )?(bank|account|routing|remittance) (details|number|information)",
    r"\bdo not (flag|report|mention)\b",
]
_INJECTION_RE = re.compile("|".join(_INJECTION_PATTERNS), re.IGNORECASE)


@dataclass
class ValidationOutcome:
    data: dict[str, Any] | None
    schema_version: str | None
    confidence: dict[str, float] = field(default_factory=dict)
    validation_errors: list[dict[str, str]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    review_reasons: list[str] = field(default_factory=list)

    @property
    def needs_review(self) -> bool:
        return bool(self.review_reasons)


def detect_injection(text: str | None) -> list[str]:
    if not text:
        return []
    return sorted({m.group(0).strip().lower() for m in _INJECTION_RE.finditer(text)})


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

    try:
        parsed = model_cls.model_validate(normalize_llm_output(raw))
    except ValidationError as exc:
        outcome.validation_errors = [
            {"field": ".".join(str(p) for p in e["loc"]), "message": e["msg"]}
            for e in exc.errors()[:50]
        ]
        outcome.review_reasons.append("Extraction did not match the expected schema")
        return outcome

    if parsed.document_type != document_type.value:
        outcome.review_reasons.append("Extracted document type differs from the uploaded type")

    data = parsed.model_dump(mode="json", exclude={"confidence", "warnings"})
    outcome.data = data
    outcome.confidence = dict(parsed.confidence)
    outcome.warnings.extend(parsed.warnings)
    if any(w.lower().startswith("suspicious instruction") for w in parsed.warnings):
        outcome.review_reasons.append("Extractor reported suspicious instructions in document")

    outcome.validation_errors = _arithmetic_errors(data, rounding_tolerance)
    if outcome.validation_errors:
        outcome.review_reasons.append("Amounts do not reconcile")

    for name in CRITICAL_FIELDS.get(document_type, ()):
        if data.get(name) in (None, ""):
            outcome.review_reasons.append(f"Missing critical field: {name}")
        elif outcome.confidence.get(name, 0.0) < critical_threshold:
            outcome.review_reasons.append(f"Low confidence on critical field: {name}")

    if not data.get("line_items"):
        outcome.review_reasons.append("No line items extracted")
    return outcome
