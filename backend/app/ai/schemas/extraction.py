"""Versioned extraction contracts (CLAUDE.md §6.2).

Rules encoded here:
- Money and quantities are *decimal strings* (never floats).
- Every field may be null: absence is reported, never invented.
- Unknown fields are rejected (extra="forbid"), so a model cannot smuggle in
  things like ``"approved": true``.
- ``confidence`` holds per-field scores in [0, 1]; ``warnings`` are free text from
  the extractor and are treated as untrusted display data.

Bump the version suffix (``invoice.v2``) for any incompatible change and keep the
old class so stored extractions stay interpretable.
"""

from __future__ import annotations

from datetime import date
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.modules.documents.models import DocumentType

DecimalStr = Annotated[
    str, StringConstraints(strip_whitespace=True, pattern=r"^-?\d{1,16}(\.\d{1,6})?$")
]
Currency = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^[A-Z]{3}$")]
Text = Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)]
Score = Annotated[float, Field(ge=0, le=1)]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LineItem(_Strict):
    description: Text | None = None
    quantity: DecimalStr | None = None
    unit_of_measure: (
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=20)] | None
    ) = None
    unit_price: DecimalStr | None = None
    line_total: DecimalStr | None = None
    material_code: (
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)] | None
    ) = None


class QuoteLineItem(LineItem):
    lead_time: Text | None = None


class DeliveryLineItem(_Strict):
    description: Text | None = None
    quantity_delivered: DecimalStr | None = None
    unit_of_measure: (
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=20)] | None
    ) = None
    material_code: (
        Annotated[str, StringConstraints(strip_whitespace=True, max_length=60)] | None
    ) = None
    condition_notes: Text | None = None


class _Base(_Strict):
    vendor_name: Text | None = None
    currency: Currency | None = None
    confidence: dict[str, Score] = Field(default_factory=dict)
    warnings: list[Text] = Field(default_factory=list, max_length=20)


class _Totals(_Base):
    subtotal: DecimalStr | None = None
    tax_amount: DecimalStr | None = None
    shipping_amount: DecimalStr | None = None
    total_amount: DecimalStr | None = None


class InvoiceExtractionV1(_Totals):
    document_type: Literal["invoice"] = "invoice"
    vendor_address: Text | None = None
    invoice_number: Text | None = None
    invoice_date: date | None = None
    due_date: date | None = None
    purchase_order_number: Text | None = None
    discount_amount: DecimalStr | None = None
    line_items: list[LineItem] = Field(default_factory=list, max_length=500)


class QuotationExtractionV1(_Totals):
    document_type: Literal["quotation"] = "quotation"
    quote_number: Text | None = None
    quote_date: date | None = None
    valid_until: date | None = None
    delivery_days: Annotated[int, Field(ge=0, le=3650)] | None = None
    payment_terms: Text | None = None
    line_items: list[QuoteLineItem] = Field(default_factory=list, max_length=500)


class PurchaseOrderExtractionV1(_Totals):
    document_type: Literal["purchase_order"] = "purchase_order"
    po_number: Text | None = None
    order_date: date | None = None
    expected_delivery_date: date | None = None
    line_items: list[LineItem] = Field(default_factory=list, max_length=500)


class DeliveryTicketExtractionV1(_Base):
    document_type: Literal["delivery_ticket"] = "delivery_ticket"
    delivery_number: Text | None = None
    purchase_order_number: Text | None = None
    delivery_date: date | None = None
    line_items: list[DeliveryLineItem] = Field(default_factory=list, max_length=500)


type ExtractionModel = type[
    InvoiceExtractionV1
    | QuotationExtractionV1
    | PurchaseOrderExtractionV1
    | DeliveryTicketExtractionV1
]

# document type -> (schema class, schema version id)
SCHEMAS: dict[DocumentType, tuple[ExtractionModel, str]] = {
    DocumentType.INVOICE: (InvoiceExtractionV1, "invoice.v1"),
    DocumentType.QUOTATION: (QuotationExtractionV1, "quotation.v1"),
    DocumentType.PURCHASE_ORDER: (PurchaseOrderExtractionV1, "purchase_order.v1"),
    DocumentType.DELIVERY_TICKET: (DeliveryTicketExtractionV1, "delivery_ticket.v1"),
}

# High-importance fields (CLAUDE.md §6.3). Missing or low confidence -> manual review.
CRITICAL_FIELDS: dict[DocumentType, tuple[str, ...]] = {
    DocumentType.INVOICE: (
        "vendor_name",
        "invoice_number",
        "currency",
        "total_amount",
        "invoice_date",
    ),
    DocumentType.QUOTATION: ("vendor_name", "quote_number", "currency", "total_amount"),
    DocumentType.PURCHASE_ORDER: ("vendor_name", "po_number", "currency", "total_amount"),
    DocumentType.DELIVERY_TICKET: ("vendor_name", "purchase_order_number", "delivery_date"),
}


def strict_json_schema(model: type[BaseModel]) -> dict[str, Any]:
    """JSON schema for LLM structured output in strict mode.

    Strict mode needs every property required (nullability is expressed in the
    type) and ``additionalProperties: false``. Free-form maps are not allowed,
    so ``confidence`` becomes a list of {field, score} pairs.
    """
    schema = model.model_json_schema()

    def fix(node: Any) -> Any:
        if isinstance(node, dict):
            node = {k: fix(v) for k, v in node.items() if k not in ("default", "title")}
            if node.get("type") == "object" and "properties" in node:
                props = node["properties"]
                if "confidence" in props:
                    props["confidence"] = {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "field": {"type": "string"},
                                "score": {"type": "number", "minimum": 0, "maximum": 1},
                            },
                            "required": ["field", "score"],
                            "additionalProperties": False,
                        },
                    }
                node["required"] = list(props)
                node["additionalProperties"] = False
            return node
        if isinstance(node, list):
            return [fix(v) for v in node]
        return node

    result: dict[str, Any] = fix(schema)
    return result


def normalize_llm_output(raw: dict[str, Any]) -> dict[str, Any]:
    """Convert the strict-mode shape back to the canonical one."""
    out = dict(raw)
    conf = out.get("confidence")
    if isinstance(conf, list):
        out["confidence"] = {
            str(c.get("field")): c.get("score") for c in conf if isinstance(c, dict)
        }
    return out
