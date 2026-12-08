"""Deterministic mock extractor (D-13): no network, no credentials.

It understands "Label: value" lines and two line-item layouts: explicit
"Line: description | qty | unit | unit price | total" rows, and the common
supplier table (a "Description ... Qty ... Amount" header followed by rows ending
in quantity, unit, unit price and amount). When no vendor is labelled, the payee
on a "Remit to:" line is used, with high confidence only if the same name also
stands on its own line (the letterhead). Anything it does not recognise is
returned as null with confidence 0, which is exactly how a real provider should
behave.
"""

from __future__ import annotations

import re
from typing import Any

from app.ai.providers.base import (
    ExtractionRequest,
    ProviderPermanentError,
    ProviderResult,
    TaskRequest,
)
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
# Vendor taken from the remit-to payee: corroborated by the letterhead, or not.
_PAYEE_CONFIRMED_CONFIDENCE = 0.95
_PAYEE_ONLY_CONFIDENCE = 0.85

_AMOUNT = r"\(?-?\$?\d[\d,]*(?:\.\d+)?\)?"
_TABLE_ROW = re.compile(
    rf"^(?P<desc>.+?)\s+(?P<qty>-?\d[\d,]*(?:\.\d+)?)\s+(?P<unit>[A-Za-z][A-Za-z./]{{0,9}})"
    rf"\s+(?P<price>{_AMOUNT})\s+(?P<total>{_AMOUNT})$"
)
_TABLE_END = re.compile(
    r"^(sub\s?total|total|invoice total|tax|sales tax|freight|shipping|discount)\b", re.I
)
_PAGE_MARK = re.compile(r"\bpage \d+ of \d+\b", re.I)


def _is_table_header(line: str) -> bool:
    low = line.lower()
    return (
        "description" in low
        and ("qty" in low or "quantity" in low)
        and ("amount" in low or "total" in low)
    )


def _table_items(lines: list[str]) -> list[dict[str, Any]]:
    """Rows of a supplier line-item table. A wrapped description continues on the lines
    right after its row; page footers and repeated headers between pages are skipped."""
    items: list[dict[str, Any]] = []
    in_table = False
    continuing = False
    for line in lines:
        if _is_table_header(line):
            in_table, continuing = True, False
            continue
        if not in_table:
            continue
        if _TABLE_END.match(line):
            break
        row = _TABLE_ROW.match(line)
        if row:
            items.append(
                {
                    "description": row["desc"].strip(),
                    "quantity": _clean_number(row["qty"]) or None,
                    "unit_of_measure": row["unit"],
                    "unit_price": _clean_number(row["price"]) or None,
                    "line_total": _clean_number(row["total"]) or None,
                }
            )
            continuing = True
        elif continuing and ":" not in line and not _PAGE_MARK.search(line):
            items[-1]["description"] = f"{items[-1]['description']} {line}"
        else:
            continuing = False
    return items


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

        inferred: dict[str, float] = {}
        if "vendor_name" not in values and "vendor_address" in values:
            payee = values["vendor_address"].split(",")[0].strip()
            if payee and not any(ch.isdigit() for ch in payee):
                values["vendor_name"] = payee
                inferred["vendor_name"] = (
                    _PAYEE_CONFIRMED_CONFIDENCE
                    if any(ln.lower() == payee.lower() for ln in lines)
                    else _PAYEE_ONLY_CONFIDENCE
                )

        data: dict[str, Any] = {"document_type": request.document_type.value}
        confidence: dict[str, float] = {}
        for field in _FIELDS_BY_TYPE[request.document_type]:
            raw = values.get(field)
            if raw is None:
                data[field] = None
                confidence[field] = 0.0
                continue
            score = _AMBIGUOUS_CONFIDENCE if field in conflicting else FOUND_CONFIDENCE
            score = min(score, inferred.get(field, score))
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
        if not items and request.document_type is not DocumentType.DELIVERY_TICKET:
            items = _table_items(lines)
        data["line_items"] = items
        confidence["line_items"] = FOUND_CONFIDENCE if items else 0.0
        data["confidence"] = confidence
        data["warnings"] = warnings if lines else ["No readable text found in the document"]
        return ProviderResult(provider=self.name, model="mock-deterministic-v1", raw=data)

    def run_task(self, request: TaskRequest) -> ProviderResult:
        handler = _MOCK_TASKS.get(request.task)
        if handler is None:
            raise ProviderPermanentError("Unknown AI task")
        raw = handler(request.input)
        return ProviderResult(provider=self.name, model="mock-deterministic-v1", raw=raw)


class RulesExtractor(MockLLMProvider):
    """The same deterministic label parser, used in production as the first,
    free extraction tier before any paid AI call. Its results go through exactly
    the same validation; scores mean "label found", not model certainty."""

    name = "rules"

    def extract(self, request: ExtractionRequest) -> ProviderResult:
        result = super().extract(request)
        return ProviderResult(provider=self.name, model="label-rules-v1", raw=result.raw)


# --- Structured tasks ---------------------------------------------
# Deterministic stand-ins for the model, so every AI feature works offline. They are
# deliberately simple; what matters is that their output goes through the same
# validation as a real model's.

_SPEC_QUESTIONS: tuple[tuple[tuple[str, ...], tuple[str, ...], str], ...] = (
    # (keywords in the description, attributes that already answer it, question)
    (
        ("concrete", "ready mix", "readymix"),
        ("psi", "mpa", "slump"),
        "{item}: what strength (psi) and slump are needed?",
    ),
    (("rebar", "reinforcing"), ("#", "grade", "gr"), "{item}: which bar size and grade?"),
    (("lumber", "stud", "joist"), ("x",), "{item}: which nominal size, grade and length?"),
    (("pipe", "conduit"), ('"', "in", "mm"), "{item}: which diameter and material?"),
    (("beam", "steel"), ("w", "x"), "{item}: which section size and length?"),
    (("drywall", "gypsum", "sheetrock"), ("/", "in", "type"), "{item}: what thickness and type?"),
    (("paint", "coating"), ("color", "colour", "finish"), "{item}: which color and finish?"),
)
_VAGUE_QUANTITY = ("as needed", "as required", "tbd", "some", "enough", "misc")


def _mock_line_match(data: dict[str, Any]) -> dict[str, Any]:
    from app.modules.matching import similarity

    line = data.get("line", {}).get("description")
    cands = [(str(c.get("id")), str(c.get("description", ""))) for c in data.get("candidates", [])]
    ranked = similarity.rank(line, cands)
    usable = [r for r in ranked if not r.score.conflicts and r.score.value >= 0.2]
    if not usable:
        return {"choice_id": None, "certainty": 0.0, "reason": "No candidate is the same item."}
    best = usable[0]
    runner_up = usable[1].score.value if len(usable) > 1 else 0.0
    if best.score.value - runner_up < 0.05:
        return {"choice_id": None, "certainty": 0.3, "reason": "Two candidates fit equally."}
    shared = ", ".join(best.score.matched[:4]) or "wording"
    return {
        "choice_id": best.id,
        "certainty": min(0.95, 0.5 + best.score.value / 2),
        "reason": f"Same item: shares {shared}.",
    }


def _mock_rerank(data: dict[str, Any]) -> dict[str, Any]:
    cands = sorted(data.get("candidates", []), key=lambda c: -float(c.get("score", 0)))
    return {
        "ranking": [
            {"id": str(c["id"]), "reason": f"Closest on {c.get('closest_on', 'the given facts')}."}
            for c in cands
        ]
    }


_NEXT_STEP = {
    "quantity_variance": "check_delivery_with_site",
    "missing_delivery": "check_delivery_with_site",
    "price_variance": "contact_supplier",
    "duplicate_invoice": "reject_invoice",
    "missing_po": "link_purchase_order",
    "po_not_found": "link_purchase_order",
    "unmatched_line": "correct_invoice_data",
    "total_mismatch": "correct_invoice_data",
    "line_arithmetic": "correct_invoice_data",
    "unknown_vendor": "correct_invoice_data",
    "uom_mismatch": "contact_supplier",
}


def _mock_exception_summary(data: dict[str, Any]) -> dict[str, Any]:
    ev = data.get("evidence", {}) or {}
    kind = data.get("type", "")
    if kind in ("quantity_variance", "missing_delivery"):
        text = (
            f"The supplier billed {ev.get('billed_now')} now (plus {ev.get('previously_billed')} "
            f"before), but only {ev.get('accepted')} were accepted on site: "
            f"{ev.get('variance')} over."
        )
    elif kind == "price_variance":
        text = (
            f"Unit price {ev.get('invoice_unit_price')} is {ev.get('variance_pct')}% above the "
            f"PO price {ev.get('po_unit_price')}."
        )
    elif kind == "duplicate_invoice":
        text = (
            f"An invoice with the same number already exists (total {ev.get('other_total')}); "
            f"this one totals {ev.get('this_total')}."
        )
    else:
        text = str(
            data.get("description")
            or data.get("title")
            or "This invoice needs a person to check it."
        )
    return {"summary": text[:400], "next_step": _NEXT_STEP.get(kind, "correct_invoice_data")}


def _mock_requisition_questions(data: dict[str, Any]) -> dict[str, Any]:
    questions: list[dict[str, Any]] = []
    for ln in data.get("lines", []):
        desc = str(ln.get("description") or "")
        specs = " ".join(str(v) for v in (ln.get("specifications") or {}).values())
        text = f"{desc} {specs}".lower()
        item = desc.strip().split(",")[0][:40] or f"Line {ln.get('line_number')}"
        if any(v in text for v in _VAGUE_QUANTITY):
            questions.append(
                {
                    "line_number": ln.get("line_number"),
                    "question": f"{item}: how much exactly (quantity and unit)?",
                }
            )
            continue
        for keys, answered, question in _SPEC_QUESTIONS:
            if any(k in text for k in keys):
                has_digits = any(c.isdigit() for c in text)
                if not (has_digits and any(a in text for a in answered)):
                    questions.append(
                        {
                            "line_number": ln.get("line_number"),
                            "question": question.format(item=item),
                        }
                    )
                break
    return {"questions": questions[:3]}


def _mock_email_polish(data: dict[str, Any]) -> dict[str, Any]:
    draft = data.get("draft", {})
    body = str(draft.get("body", ""))
    lines = body.splitlines()
    if lines and lines[0].startswith("Hello"):
        lines[0] = lines[0].replace("Hello", "Good day", 1)
    polished = "\n".join(lines).replace(
        "and found the following:", "and need your help with one point:"
    )
    return {"subject": str(draft.get("subject", "")), "body": polished}


_ASK_ROUTES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("aging", "overdue", "due", "owe", "unpaid", "payable"), "ap_aging"),
    (("exception", "problem", "blocked", "issue"), "open_exceptions"),
    (("vendor", "supplier"), "vendor_spend"),
    (("budget", "spend", "spent", "cost", "project"), "project_spend"),
    (("purchase order", "po ", "delivery", "deliveries", "received", "fulfil"), "po_fulfillment"),
)


def _mock_ask(data: dict[str, Any]) -> dict[str, Any]:
    q = f" {str(data.get('question', '')).lower()} "
    tool = next((t for keys, t in _ASK_ROUTES if any(k in q for k in keys)), None)
    project = next((c for c in data.get("project_codes", []) if c.lower() in q), None)
    vendor = next((v for v in data.get("vendor_names", []) if v.lower() in q), None)
    return {
        "tool": tool,
        "project_code": project,
        "vendor_name": vendor,
        "reason": "Matched keywords in the question." if tool else "No report fits.",
    }


_MOCK_TASKS = {
    "line_match": _mock_line_match,
    "candidate_rerank": _mock_rerank,
    "exception_summary": _mock_exception_summary,
    "requisition_questions": _mock_requisition_questions,
    "email_polish": _mock_email_polish,
    "ask_data": _mock_ask,
}
