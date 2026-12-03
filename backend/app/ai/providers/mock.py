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
    "invoice_number": ("invoice number", "invoice no", "invoice #"),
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
    "total_amount": ("total", "total due", "amount due"),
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


def _clean_number(value: str) -> str:
    return value.replace("$", "").replace(",", "").strip()


class MockLLMProvider:
    name = "mock"

    def extract(self, request: ExtractionRequest) -> ProviderResult:
        if request.document_type not in _FIELDS_BY_TYPE:
            raise ProviderPermanentError("No extraction schema for this document type")
        text = request.text or ""
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        values: dict[str, str] = {}
        for line in lines:
            if ":" not in line:
                continue
            label, _, value = line.partition(":")
            key = label.strip().lower()
            for field, labels in _LABELS.items():
                if key in labels and field not in values and value.strip():
                    values[field] = value.strip()

        data: dict[str, Any] = {"document_type": request.document_type.value}
        confidence: dict[str, float] = {}
        for field in _FIELDS_BY_TYPE[request.document_type]:
            raw = values.get(field)
            if raw is None:
                data[field] = None
                confidence[field] = 0.0
                continue
            if field in _MONEY_FIELDS:
                raw = _clean_number(raw)
            if field == "delivery_days":
                digits = re.sub(r"\D", "", raw)
                data[field] = int(digits) if digits else None
            else:
                data[field] = raw
            confidence[field] = FOUND_CONFIDENCE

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
        data["warnings"] = [] if lines else ["No readable text found in the document"]
        return ProviderResult(provider=self.name, model="mock-deterministic-v1", raw=data)


class RulesExtractor(MockLLMProvider):
    """The same deterministic label parser, used in production as the first,
    free extraction tier before any paid AI call. Its results go through exactly
    the same validation; scores mean "label found", not model certainty."""

    name = "rules"

    def extract(self, request: ExtractionRequest) -> ProviderResult:
        result = super().extract(request)
        return ProviderResult(provider=self.name, model="label-rules-v1", raw=result.raw)
