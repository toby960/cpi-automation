"""Deterministic mock extractor (D-13): no network, no credentials.

It understands one fictional plain-text layout ("Label: value" lines and
"Line: description | qty | unit | unit price | total" rows) so tests and demos
are reproducible. Anything it does not recognise is returned as null with
confidence 0, which is exactly how a real provider should behave.
"""

from __future__ import annotations

import re
from typing import Any

from app.ai.providers.base import ExtractionRequest, ProviderPermanentError, ProviderResult
from app.modules.documents.models import DocumentType

FOUND_CONFIDENCE = 0.97

# canonical field -> accepted labels (case-insensitive)
_LABELS: dict[str, tuple[str, ...]] = {
    "vendor_name": ("vendor", "supplier", "from"),
    "vendor_address": ("vendor address", "remit to"),
    "invoice_number": ("invoice number", "invoice no", "invoice #", "invoice nr"),
    "invoice_date": ("invoice date",),
    "due_date": ("due date",),
    "purchase_order_number": ("po number", "purchase order", "po #", "po"),
    "quote_number": ("quote number", "quotation number"),
    "quote_date": ("quote date",),
    "valid_until": ("valid until",),
    "delivery_days": ("delivery days", "lead time days"),
    "payment_terms": ("payment terms", "terms"),
    "po_number": ("po number",),
    "order_date": ("order date",),
    "expected_delivery_date": ("expected delivery",),
    "delivery_number": ("delivery number", "ticket number"),
    "delivery_date": ("delivery date",),
    "currency": ("currency",),
    "subtotal": ("subtotal",),
    "tax_amount": ("tax", "sales tax"),
    "shipping_amount": ("shipping", "freight"),
    "discount_amount": ("discount",),
    # "Amount due" is net of deposits/retainage/payments; it is not the invoice total
    # and is deliberately not read as one (INV-12).
    "total_amount": ("total", "invoice total", "total due"),
}

_FIELDS_BY_TYPE: dict[DocumentType, tuple[str, ...]] = {
    DocumentType.INVOICE: (
        "vendor_name",
        "vendor_address",
        "invoice_number",
        "invoice_date",
        "due_date",
        "purchase_order_number",
        "currency",
        "subtotal",
        "tax_amount",
        "shipping_amount",
        "discount_amount",
        "total_amount",
    ),
    DocumentType.QUOTATION: (
        "vendor_name",
        "quote_number",
        "quote_date",
        "valid_until",
        "delivery_days",
        "payment_terms",
        "currency",
        "subtotal",
        "tax_amount",
        "shipping_amount",
        "total_amount",
    ),
    DocumentType.PURCHASE_ORDER: (
        "vendor_name",
        "po_number",
        "order_date",
        "expected_delivery_date",
        "currency",
        "subtotal",
        "tax_amount",
        "shipping_amount",
        "total_amount",
    ),
    DocumentType.DELIVERY_TICKET: (
        "vendor_name",
        "delivery_number",
        "purchase_order_number",
        "delivery_date",
    ),
}

_MONEY_FIELDS = {"subtotal", "tax_amount", "shipping_amount", "discount_amount", "total_amount"}


_AMBIGUOUS_CONFIDENCE = 0.5


def _clean_number(value: str) -> str:
    return parse_number(value)[0] or ""


def parse_number(value: str) -> tuple[str | None, str | None]:
    """Locale-aware amount parsing: (decimal string or None, warning or None).

    '12,000.00' and '12.000,00' both mean 12000.00; '12 000.00' too; '1,500' is read
    as US thousands. A lone dot followed by exactly three digits ('12.000') is
    ambiguous: it is kept as a decimal and reported, so the field goes to review
    instead of being trusted (a thousand-fold error must never pass silently)."""
    text = value.strip()
    negative = text.startswith("(") and text.endswith(")")
    text = re.sub(r"(?i)\b[A-Z]{3}\b|[$€£¥\s'()]", "", text)
    if text.startswith("-"):
        negative, text = True, text[1:]
    if text.endswith("%") or not text or not re.fullmatch(r"[\d.,]+", text):
        return None, f"'{value.strip()}' is not an amount"
    warning = None
    if "," in text and "." in text:
        decimal_sep = "," if text.rfind(",") > text.rfind(".") else "."
        thousands = "." if decimal_sep == "," else ","
        text = text.replace(thousands, "").replace(decimal_sep, ".")
    elif "," in text or "." in text:
        sep = "," if "," in text else "."
        groups = text.split(sep)
        if len(groups) > 2:
            text = text.replace(sep, "")  # 1,000,000 or 1.000.000: thousands separators
        elif len(groups[1]) == 3 and sep == ",":
            text = text.replace(",", "")  # '1,500': US thousands (organization locale)
        elif len(groups[1]) == 3:
            warning = f"'{value.strip()}' is ambiguous (thousands or decimal separator)"
        else:
            text = text.replace(",", ".")
    if text.count(".") > 1 or text in (".", ""):
        return None, f"'{value.strip()}' is not an amount"
    return ("-" if negative else "") + text, warning


class MockLLMProvider:
    name = "mock"

    def extract(self, request: ExtractionRequest) -> ProviderResult:
        if request.document_type not in _FIELDS_BY_TYPE:
            raise ProviderPermanentError("No extraction schema for this document type")
        text = request.text or ""
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        values: dict[str, str] = {}
        warnings: list[str] = []
        conflicting: set[str] = set()
        for line in lines:
            if ":" not in line:
                continue
            label, _, value = line.partition(":")
            key = " ".join(label.strip().lower().rstrip(".").split())
            for field, labels in _LABELS.items():
                if key in labels and value.strip():
                    if field not in values:
                        values[field] = value.strip()
                    elif values[field] != value.strip() and field not in conflicting:
                        # First match is kept, but never silently (INV-12).
                        conflicting.add(field)
                        warnings.append(f"{field} appears more than once with different values")

        data: dict[str, Any] = {"document_type": request.document_type.value}
        confidence: dict[str, float] = {}
        for field in _FIELDS_BY_TYPE[request.document_type]:
            raw = values.get(field)
            if raw is None:
                data[field] = None
                confidence[field] = 0.0
                continue
            score = _AMBIGUOUS_CONFIDENCE if field in conflicting else FOUND_CONFIDENCE
            if field in _MONEY_FIELDS:
                number, problem = parse_number(raw)
                if problem:
                    warnings.append(f"{field}: {problem}")
                    score = min(score, _AMBIGUOUS_CONFIDENCE)
                if number is None:
                    data[field], confidence[field] = None, 0.0
                    continue
                raw = number
            if field == "currency":
                raw = raw.upper()
            if field == "delivery_days":
                digits = re.sub(r"\D", "", raw)
                data[field] = int(digits) if digits else None
            else:
                data[field] = raw
            confidence[field] = score

        items: list[dict[str, Any]] = []
        for line in lines:
            if not line.lower().startswith("line:"):
                continue
            parts = [p.strip() for p in line.split(":", 1)[1].split("|")]
            if request.document_type is DocumentType.DELIVERY_TICKET:
                parts += [""] * (4 - len(parts))
                items.append(
                    {
                        "description": parts[0] or None,
                        "quantity_delivered": _clean_number(parts[1]) or None,
                        "unit_of_measure": parts[2] or None,
                        "condition_notes": parts[3] or None,
                    }
                )
            else:
                parts += [""] * (5 - len(parts))
                items.append(
                    {
                        "description": parts[0] or None,
                        "quantity": _clean_number(parts[1]) or None,
                        "unit_of_measure": parts[2] or None,
                        "unit_price": _clean_number(parts[3]) or None,
                        "line_total": _clean_number(parts[4]) or None,
                    }
                )
        data["line_items"] = items
        confidence["line_items"] = FOUND_CONFIDENCE if items else 0.0
        data["confidence"] = confidence
        data["warnings"] = warnings if lines else ["No readable text found in the document"]
        return ProviderResult(provider=self.name, model="mock-deterministic-v1", raw=data)


class RulesExtractor(MockLLMProvider):
    """The same deterministic label parser, used in production as the first,
    free extraction tier before any paid AI call. Its results go through exactly
    the same validation; scores mean "label found", not model certainty."""

    name = "rules"

    def extract(self, request: ExtractionRequest) -> ProviderResult:
        result = super().extract(request)
        return ProviderResult(provider=self.name, model="label-rules-v1", raw=result.raw)
