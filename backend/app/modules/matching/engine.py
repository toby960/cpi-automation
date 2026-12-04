"""Two/three-way matching engine (CLAUDE.md §5.5).

Pure and deterministic: given the facts (PO lines, accepted quantities from
deliveries, quantities already billed on other invoices, the invoice) and a
tolerance policy, it returns line results and findings. No database, no AI.
Every input is echoed into ``evidence`` so a stored result can be reproduced.
"""

from __future__ import annotations

import hashlib
import re
import uuid
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from decimal import Decimal
from typing import Any

from app.core.money import quantize_amount, to_json_safe

ZERO = Decimal("0")
HUNDRED = Decimal("100")
POLICY_VERSION = "matching.v1"


@dataclass(frozen=True)
class Policy:
    price_tolerance_pct: Decimal = Decimal("2")  # unit price may exceed PO by this %
    price_tolerance_amount: Decimal = ZERO  # ...or by this absolute amount per unit
    quantity_tolerance_pct: Decimal = ZERO
    rounding_tolerance: Decimal = Decimal("0.01")

    @property
    def version(self) -> str:
        digest = hashlib.sha256(repr(asdict(self)).encode()).hexdigest()[:10]
        return f"{POLICY_VERSION}:{digest}"


@dataclass(frozen=True)
class POLineFacts:
    id: uuid.UUID
    line_number: int
    description: str
    material_id: uuid.UUID | None
    unit_of_measure: str
    unit_price: Decimal
    quantity_ordered: Decimal
    quantity_cancelled: Decimal
    accepted: Decimal  # from counted deliveries
    previously_billed: Decimal  # on *other* active invoices
    delivery_ids: tuple[str, ...] = ()
    billed_by_invoice_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class POFacts:
    id: uuid.UUID
    po_number: str
    status: str
    vendor_id: uuid.UUID
    currency: str
    revision: int
    has_been_sent: bool
    lines: tuple[POLineFacts, ...]


@dataclass(frozen=True)
class InvoiceLineFacts:
    id: uuid.UUID
    line_number: int
    description: str
    quantity: Decimal
    unit_of_measure: str | None
    unit_price: Decimal
    line_total: Decimal
    purchase_order_line_id: uuid.UUID | None
    material_id: uuid.UUID | None


@dataclass(frozen=True)
class InvoiceFacts:
    vendor_id: uuid.UUID | None
    vendor_name_extracted: str | None
    purchase_order_number_extracted: str | None
    currency: str
    subtotal: Decimal
    tax_amount: Decimal
    shipping_amount: Decimal
    discount_amount: Decimal
    total_amount: Decimal
    non_po_confirmed: bool
    lines: tuple[InvoiceLineFacts, ...]
    vendor_status: str | None = None  # status of the selected vendor record (INV-19)


@dataclass(frozen=True)
class DuplicateCandidate:
    invoice_id: uuid.UUID
    invoice_number: str
    total_amount: Decimal
    status: str


@dataclass
class Finding:
    type: str
    key: str
    severity: str
    title: str
    description: str
    recommended_action: str
    evidence: dict[str, Any] = field(default_factory=dict)
    amount_at_risk: Decimal | None = None
    blocking: bool = True

    @property
    def fingerprint(self) -> str:
        """Same problem with the same numbers -> same fingerprint. If the numbers
        change, it is a new problem (an earlier acceptance does not carry over)."""
        signature = hashlib.sha256(
            repr(sorted(to_json_safe(self.evidence).items())).encode()
        ).hexdigest()[:12]
        return f"{self.type}:{self.key}:{signature}"


@dataclass
class LineResult:
    invoice_line_id: uuid.UUID
    invoice_line_number: int
    purchase_order_line_id: uuid.UUID | None
    po_line_number: int | None
    mapping: str  # explicit | single_line | material | description | unmatched | none
    quantity_billed: Decimal
    unit_price: Decimal
    po_unit_price: Decimal | None = None
    ordered: Decimal | None = None
    accepted: Decimal | None = None
    previously_billed: Decimal | None = None
    cumulative_billed: Decimal | None = None
    quantity_variance: Decimal | None = None
    price_variance_pct: Decimal | None = None
    ok: bool = True


@dataclass
class MatchResult:
    match_type: str  # three_way | non_po
    line_results: list[LineResult]
    findings: list[Finding]
    line_sum: Decimal
    expected_total: Decimal
    total_variance: Decimal
    evidence: dict[str, Any]

    @property
    def blocking_findings(self) -> list[Finding]:
        return [f for f in self.findings if f.blocking]


def normalize_invoice_number(value: str) -> str:
    """'INV-2026-1048', 'inv 2026 1048' and 'INV2026/1048' compare equal, and so do
    'INV-D-01' and 'INV-D-1' (leading zeros of each number group are ignored)."""
    tokens = re.findall(r"[A-Z]+|[0-9]+", value.upper())
    return "".join(t.lstrip("0") or "0" if t.isdigit() else t for t in tokens)


# Unit spellings that mean the same unit. Anything else is compared literally and a
# difference still needs a person (no quantity conversion, A-04).
_UNIT_ALIASES = {
    "each": "ea",
    "ea.": "ea",
    "feet": "ft",
    "foot": "ft",
    "ft.": "ft",
    "lbs": "lb",
    "pound": "lb",
    "pounds": "lb",
    "tons": "ton",
    "gallon": "gal",
    "gallons": "gal",
    "yard": "yd",
    "yards": "yd",
    "hour": "hr",
    "hours": "hr",
    "hrs": "hr",
    "pcs": "pc",
    "piece": "pc",
    "pieces": "pc",
    "bags": "bag",
    "boxes": "box",
    "rolls": "roll",
}


def normalize_unit(value: str | None) -> str:
    unit = " ".join((value or "").lower().split())
    return _UNIT_ALIASES.get(unit, unit)


def normalize_text(value: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (value or "").lower()).strip()


def _map_lines(
    invoice: InvoiceFacts, po: POFacts
) -> dict[uuid.UUID, tuple[POLineFacts | None, str]]:
    by_id = {pl.id: pl for pl in po.lines}
    mapping: dict[uuid.UUID, tuple[POLineFacts | None, str]] = {}
    for il in invoice.lines:
        if il.purchase_order_line_id is not None:
            pl = by_id.get(il.purchase_order_line_id)
            mapping[il.id] = (pl, "explicit") if pl else (None, "unmatched")
            continue
        if len(po.lines) == 1 and len(invoice.lines) == 1:
            mapping[il.id] = (po.lines[0], "single_line")
            continue
        by_material = [pl for pl in po.lines if il.material_id and pl.material_id == il.material_id]
        if len(by_material) == 1:
            mapping[il.id] = (by_material[0], "material")
            continue
        by_desc = [
            pl
            for pl in po.lines
            if normalize_text(pl.description) == normalize_text(il.description)
        ]
        if len(by_desc) == 1:
            mapping[il.id] = (by_desc[0], "description")
            continue
        mapping[il.id] = (None, "unmatched")  # never guess between candidates
    return mapping


def evaluate(
    invoice: InvoiceFacts,
    po: POFacts | None,
    policy: Policy,
    duplicates: list[DuplicateCandidate],
) -> MatchResult:
    findings: list[Finding] = []
    results: list[LineResult] = []

    # --- Document level -------------------------------------------------------------------
    for dup in duplicates:
        findings.append(
            Finding(
                "duplicate_invoice",
                str(dup.invoice_id),
                "high",
                "Possible duplicate invoice",
                f"Invoice number {dup.invoice_number} from this vendor already exists "
                f"(total {dup.total_amount}, status {dup.status}).",
                "Compare both documents. Confirm the duplicate (it will be rejected) or, with "
                "finance authority, record that it is not a duplicate.",
                {
                    "other_invoice_id": str(dup.invoice_id),
                    "other_total": dup.total_amount,
                    "this_total": invoice.total_amount,
                },
                amount_at_risk=invoice.total_amount,
            )
        )

    if invoice.vendor_id is None:
        findings.append(
            Finding(
                "unknown_vendor",
                "doc",
                "high",
                "Vendor not recognised",
                f"The vendor name '{invoice.vendor_name_extracted or '(none)'}' does not match an "
                "active vendor record.",
                "Select the correct vendor on the invoice, or set up and approve the vendor first.",
                {"vendor_name_extracted": invoice.vendor_name_extracted},
            )
        )
    elif invoice.vendor_status not in (None, "active"):
        findings.append(
            Finding(
                "vendor_inactive",
                "doc",
                "high",
                f"Vendor is {invoice.vendor_status}",
                f"The selected vendor record is {invoice.vendor_status}, not active.",
                "Check the vendor with procurement: activate it, or select the correct vendor.",
                {"vendor_status": invoice.vendor_status},
            )
        )

    line_sum = sum((ln.line_total for ln in invoice.lines), ZERO)
    expected_total = quantize_amount(
        line_sum + invoice.tax_amount + invoice.shipping_amount - invoice.discount_amount
    )
    total_variance = quantize_amount(invoice.total_amount - expected_total)
    if abs(total_variance) > policy.rounding_tolerance:
        findings.append(
            Finding(
                "total_mismatch",
                "doc",
                "medium",
                "Invoice total does not reconcile",
                f"Lines {line_sum} + tax {invoice.tax_amount} + shipping "
                f"{invoice.shipping_amount} - discount {invoice.discount_amount} = "
                f"{expected_total}, but the invoice total is {invoice.total_amount}.",
                "Correct the extracted amounts or ask the supplier for a corrected invoice.",
                {"expected_total": expected_total, "invoice_total": invoice.total_amount},
                amount_at_risk=abs(total_variance),
            )
        )
    for ln in invoice.lines:
        expected = quantize_amount(ln.quantity * ln.unit_price)
        if abs(expected - ln.line_total) > policy.rounding_tolerance:
            findings.append(
                Finding(
                    "line_arithmetic",
                    f"line{ln.line_number}",
                    "medium",
                    f"Line {ln.line_number} total is inconsistent",
                    f"{ln.quantity} x {ln.unit_price} = {expected}, but the line total is "
                    f"{ln.line_total}.",
                    "Correct the extracted line or ask the supplier for a corrected invoice.",
                    {"expected": expected, "line_total": ln.line_total},
                )
            )

    evidence: dict[str, Any] = {
        "policy": asdict(policy),
        "policy_version": policy.version,
        "invoice": asdict(invoice),
        "duplicates": [asdict(d) for d in duplicates],
        "po": asdict(po) if po else None,
    }

    # --- Non-PO ---------------------------------------------------------------------------
    if po is None:
        if not invoice.non_po_confirmed:
            if invoice.purchase_order_number_extracted:
                findings.append(
                    Finding(
                        "po_not_found",
                        "doc",
                        "medium",
                        "Referenced PO not found",
                        f"The invoice references PO '{invoice.purchase_order_number_extracted}', "
                        "which does not exist for this organization.",
                        "Link the correct purchase order, or confirm the invoice as non-PO.",
                        {"po_number": invoice.purchase_order_number_extracted},
                    )
                )
            else:
                findings.append(
                    Finding(
                        "missing_po",
                        "doc",
                        "medium",
                        "No purchase order",
                        "The invoice does not reference a purchase order. No PO was guessed.",
                        "Link the correct purchase order, or (with finance authority) route "
                        "it as a non-PO invoice.",
                        {},
                    )
                )
        for ln in invoice.lines:
            results.append(
                LineResult(ln.id, ln.line_number, None, None, "none", ln.quantity, ln.unit_price)
            )
        return MatchResult(
            "non_po",
            results,
            findings,
            line_sum,
            expected_total,
            total_variance,
            to_json_safe(evidence),
        )

    # --- PO-level checks ------------------------------------------------------------------
    if invoice.vendor_id is not None and invoice.vendor_id != po.vendor_id:
        findings.append(
            Finding(
                "vendor_mismatch",
                "doc",
                "high",
                "Vendor differs from the purchase order",
                f"The invoice vendor is not the vendor on {po.po_number}.",
                "Check the PO reference and the vendor; correct whichever is wrong.",
                {"invoice_vendor_id": str(invoice.vendor_id), "po_vendor_id": str(po.vendor_id)},
            )
        )
    if invoice.currency != po.currency:
        findings.append(
            Finding(
                "currency_mismatch",
                "doc",
                "high",
                "Currency differs from the purchase order",
                f"Invoice is in {invoice.currency}; {po.po_number} is in {po.currency}. No "
                "conversion source is configured.",
                "Ask the supplier to invoice in the PO currency.",
                {"invoice_currency": invoice.currency, "po_currency": po.currency},
            )
        )
    if po.status in ("draft", "cancelled", "closed") or not po.has_been_sent:
        findings.append(
            Finding(
                "po_invalid",
                "doc",
                "high",
                "Purchase order is not valid for billing",
                f"{po.po_number} is {po.status}"
                + ("" if po.has_been_sent else " and was never sent")
                + ".",
                "Confirm the PO with procurement before processing this invoice.",
                {"po_status": po.status},
            )
        )

    # --- Line level -----------------------------------------------------------------------
    mapping = _map_lines(invoice, po)
    billed_now: dict[uuid.UUID, Decimal] = defaultdict(lambda: ZERO)
    for ln in invoice.lines:
        pl, how = mapping[ln.id]
        if pl is None:
            findings.append(
                Finding(
                    "unmatched_line",
                    f"line{ln.line_number}",
                    "medium",
                    f"Invoice line {ln.line_number} could not be matched to a PO line",
                    f"'{ln.description}' does not clearly correspond to one line of "
                    f"{po.po_number}.",
                    "Select the PO line this invoice line belongs to.",
                    {"description": ln.description},
                )
            )
            results.append(
                LineResult(
                    ln.id,
                    ln.line_number,
                    None,
                    None,
                    "unmatched",
                    ln.quantity,
                    ln.unit_price,
                    ok=False,
                )
            )
            continue
        billed_now[pl.id] += ln.quantity
        result = LineResult(
            ln.id,
            ln.line_number,
            pl.id,
            pl.line_number,
            how,
            ln.quantity,
            ln.unit_price,
            po_unit_price=pl.unit_price,
            ordered=pl.quantity_ordered - pl.quantity_cancelled,
            accepted=pl.accepted,
            previously_billed=pl.previously_billed,
        )
        if ln.unit_of_measure and normalize_unit(ln.unit_of_measure) != normalize_unit(
            pl.unit_of_measure
        ):
            result.ok = False
            findings.append(
                Finding(
                    "uom_mismatch",
                    f"line{ln.line_number}",
                    "medium",
                    f"Line {ln.line_number} unit differs from the PO",
                    f"Invoice unit '{ln.unit_of_measure}' vs PO unit '{pl.unit_of_measure}'.",
                    "Confirm the unit with the supplier; unit conversion is not automatic.",
                    {"invoice_unit": ln.unit_of_measure, "po_unit": pl.unit_of_measure},
                )
            )
        if pl.unit_price > 0 and ln.unit_price > pl.unit_price:
            diff = ln.unit_price - pl.unit_price
            pct = (diff / pl.unit_price * HUNDRED).quantize(Decimal("0.01"))  # display only
            result.price_variance_pct = pct
            # Compare unrounded values: +2.004% must not pass a 2% tolerance (INV-13).
            over_pct = diff * HUNDRED > policy.price_tolerance_pct * pl.unit_price
            if over_pct and diff > policy.price_tolerance_amount:
                result.ok = False
                findings.append(
                    Finding(
                        "price_variance",
                        str(pl.id),
                        "medium",
                        f"Unit price above PO on line {ln.line_number}",
                        f"Invoice unit price {ln.unit_price} vs PO {pl.unit_price} (+{pct}%); "
                        f"tolerance is {policy.price_tolerance_pct}%.",
                        "Ask the supplier to correct the price, or (with finance authority) accept "
                        "the variance with a reason.",
                        {
                            "po_unit_price": pl.unit_price,
                            "invoice_unit_price": ln.unit_price,
                            "variance_pct": pct,
                            "quantity": ln.quantity,
                        },
                        amount_at_risk=quantize_amount(diff * ln.quantity),
                    )
                )
        results.append(result)

    for pl in po.lines:
        if billed_now[pl.id] == ZERO:
            continue
        cumulative = pl.previously_billed + billed_now[pl.id]
        open_qty = pl.quantity_ordered - pl.quantity_cancelled
        limit = min(pl.accepted, open_qty)
        allowed = limit + limit * policy.quantity_tolerance_pct / HUNDRED
        for r in results:
            if r.purchase_order_line_id == pl.id:
                r.cumulative_billed = cumulative
                r.quantity_variance = cumulative - limit
        if cumulative > allowed:
            variance = cumulative - limit
            no_receipt = pl.accepted == ZERO
            for r in results:
                if r.purchase_order_line_id == pl.id:
                    r.ok = False
            findings.append(
                Finding(
                    "missing_delivery" if no_receipt else "quantity_variance",
                    str(pl.id),
                    "high",
                    (
                        f"No accepted delivery for PO line {pl.line_number}"
                        if no_receipt
                        else f"Billed more than received on PO line {pl.line_number}"
                    ),
                    f"Billed {cumulative} {pl.unit_of_measure} in total (this invoice "
                    f"{billed_now[pl.id]}, previously {pl.previously_billed}) but only "
                    f"{pl.accepted} accepted of {open_qty} ordered: {variance} over.",
                    "Ask the site whether another delivery arrived (record it), or request a "
                    "corrected invoice from the supplier.",
                    {
                        "ordered": open_qty,
                        "accepted": pl.accepted,
                        "previously_billed": pl.previously_billed,
                        "billed_now": billed_now[pl.id],
                        "variance": variance,
                    },
                    amount_at_risk=quantize_amount(variance * pl.unit_price),
                )
            )

    return MatchResult(
        "three_way",
        results,
        findings,
        line_sum,
        expected_total,
        total_variance,
        to_json_safe(evidence),
    )
