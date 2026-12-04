"""Quote line mapping and quote comparison (CLAUDE.md §7 Phase 7, §1.4).

Deterministic. The recommendation is advice with reasons; it never selects a
quote or places an order. A person selects, and that choice is audited.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from app.core.money import quantize_amount

ZERO = Decimal("0")


def _norm(text: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


@dataclass(frozen=True)
class ReqLine:
    id: uuid.UUID
    line_number: int
    description: str
    quantity: Decimal
    unit_of_measure: str
    material_name: str | None = None


@dataclass(frozen=True)
class QuoteLine:
    id: uuid.UUID
    description: str
    quantity: Decimal
    unit_of_measure: str | None
    unit_price: Decimal
    requisition_line_id: uuid.UUID | None  # explicit mapping, if confirmed


def map_lines(
    req_lines: list[ReqLine], quote_lines: list[QuoteLine]
) -> dict[uuid.UUID, tuple[uuid.UUID | None, str]]:
    """Return quote line id -> (requisition line id, how). Never guesses between candidates."""
    out: dict[uuid.UUID, tuple[uuid.UUID | None, str]] = {}
    by_id = {r.id for r in req_lines}
    for ql in quote_lines:
        if ql.requisition_line_id is not None:
            out[ql.id] = (
                (ql.requisition_line_id, "confirmed")
                if ql.requisition_line_id in by_id
                else (None, "unmatched")
            )
            continue
        if len(req_lines) == 1 and len(quote_lines) == 1:
            out[ql.id] = (req_lines[0].id, "single_line")
            continue
        desc = _norm(ql.description)
        hits = [
            r for r in req_lines if desc and desc in (_norm(r.description), _norm(r.material_name))
        ]
        out[ql.id] = (hits[0].id, "description") if len(hits) == 1 else (None, "unmatched")
    return out


@dataclass(frozen=True)
class QuoteFacts:
    id: uuid.UUID
    vendor_name: str
    vendor_ok: bool
    quote_date: date | None
    valid_until: date | None
    delivery_days: int | None
    payment_terms: str | None
    tax_amount: Decimal
    shipping_amount: Decimal
    status: str
    lines: list[QuoteLine]


@dataclass
class QuoteEvaluation:
    quotation_id: uuid.UUID
    vendor_name: str
    comparable_total: Decimal  # requisition quantities x quoted unit prices + tax + shipping
    covered_lines: int
    required_lines: int
    estimated_delivery: date | None
    on_time: bool | None
    eligible: bool
    issues: list[str] = field(default_factory=list)
    # Quotes fewer units than requested on some line: never recommended, and selecting it
    # needs a reason (PROC-02).
    quantity_short: bool = False
    line_prices: dict[str, str] = field(default_factory=dict)  # req line id -> unit price


@dataclass
class Comparison:
    evaluations: list[QuoteEvaluation]
    recommended_id: uuid.UUID | None
    reasons: list[str]


def evaluate(
    req_lines: list[ReqLine], needed_by: date | None, quote: QuoteFacts, today: date
) -> QuoteEvaluation:
    mapping = map_lines(req_lines, quote.lines)
    by_req: dict[uuid.UUID, QuoteLine] = {}
    issues: list[str] = []
    for ql in quote.lines:
        rid, _how = mapping[ql.id]
        if rid is None:
            issues.append(f"Quote line '{ql.description}' is not matched to a requested item")
        else:
            by_req[rid] = ql
    total = ZERO
    covered = 0
    short = False
    prices: dict[str, str] = {}
    for r in req_lines:
        found = by_req.get(r.id)
        if found is None:
            issues.append(f"No price for requested line {r.line_number} ({r.description})")
            continue
        if (found.unit_of_measure or r.unit_of_measure).lower() != r.unit_of_measure.lower():
            issues.append(
                f"Line {r.line_number}: quoted per '{found.unit_of_measure}', requested "
                f"per '{r.unit_of_measure}' (not comparable)"
            )
            continue
        if found.quantity <= 0 or found.unit_price < 0:
            # Defence in depth: intake refuses these, but stored data must never price a line.
            issues.append(
                f"Line {r.line_number}: invalid quantity {found.quantity} or price "
                f"{found.unit_price}"
            )
            continue
        if found.quantity < r.quantity:
            issues.append(f"Line {r.line_number}: quotes {found.quantity} of {r.quantity} needed")
            short = True
        covered += 1
        total += r.quantity * found.unit_price
        prices[str(r.id)] = format(found.unit_price, "f")
    total = quantize_amount(total + quote.tax_amount + quote.shipping_amount)
    expired = quote.valid_until is not None and quote.valid_until < today
    if expired:
        issues.append(f"Quote expired on {quote.valid_until}")
    if not quote.vendor_ok:
        issues.append("Vendor is not active and approved")
    eta = (today + timedelta(days=quote.delivery_days)) if quote.delivery_days is not None else None
    on_time = None if (eta is None or needed_by is None) else eta <= needed_by
    if on_time is False:
        issues.append(f"Estimated delivery {eta} is after the needed-by date {needed_by}")
    if eta is None:
        issues.append("No delivery lead time stated")
    eligible = (
        covered == len(req_lines)
        and not expired
        and quote.vendor_ok
        and quote.status not in ("rejected", "expired")
    )
    return QuoteEvaluation(
        quote.id,
        quote.vendor_name,
        total,
        covered,
        len(req_lines),
        eta,
        on_time,
        eligible,
        issues,
        line_prices=prices,
        quantity_short=short,
    )


def compare(
    req_lines: list[ReqLine], needed_by: date | None, quotes: list[QuoteFacts], today: date
) -> Comparison:
    evals = [evaluate(req_lines, needed_by, q, today) for q in quotes]
    eligible = [e for e in evals if e.eligible]
    if not eligible:
        return Comparison(
            evals,
            None,
            [
                "No quote covers every requested line with a valid, "
                "approved vendor; nothing can be recommended."
            ],
        )

    def key(e: QuoteEvaluation) -> tuple[Decimal, int]:
        days = (e.estimated_delivery - today).days if e.estimated_delivery else 10_000
        return (e.comparable_total, days)

    complete = [e for e in eligible if not e.quantity_short]
    if not complete:
        return Comparison(
            evals,
            None,
            [
                "No eligible quote offers the full requested quantity on every line; nothing "
                "is recommended. Selecting a short quote needs a reason."
            ]
            + [f"{e.vendor_name}: {'; '.join(e.issues)}." for e in evals if e.issues],
        )
    on_time = [e for e in complete if e.on_time is not False]
    pool = on_time or complete
    best = min(pool, key=key)
    scope = (
        "complete, valid quotes that arrive by the needed-by date"
        if on_time
        else "complete, valid quotes"
    )
    reasons = [f"{best.vendor_name}: lowest total ({best.comparable_total}) among {scope}."]
    if not on_time:
        reasons.append("No quote meets the needed-by date; consider asking about expediting.")
    for e in sorted(complete, key=key):
        if e is best:
            continue
        diff = e.comparable_total - best.comparable_total
        if e.on_time is False and on_time:
            reasons.append(
                f"{e.vendor_name} is {'cheaper by ' + str(-diff) if diff < 0 else 'not cheaper'}"
                f" but delivers after the needed-by date."
            )
        else:
            reasons.append(f"{e.vendor_name} costs {diff} more.")
    for e in evals:
        if e.eligible and e.quantity_short:
            reasons.append(
                f"{e.vendor_name} not recommended: it does not quote the full quantity "
                f"({'; '.join(e.issues)})."
            )
        elif not e.eligible:
            reasons.append(
                f"{e.vendor_name} not considered: {'; '.join(e.issues) or 'ineligible'}."
            )
    reasons.append(
        "This is a recommendation only. A person must select the quote; nothing is "
        "ordered until the resulting purchase order is approved."
    )
    return Comparison(evals, best.quotation_id, reasons)
