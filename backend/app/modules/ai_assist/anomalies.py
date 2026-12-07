"""Spend anomaly flags (plan §2.8). Statistics, not an LLM.

Raised as non-blocking ``info``/``low`` findings next to the matching results, with the
numbers behind them; they never stop an invoice. Each check needs enough history
(``MIN_HISTORY`` earlier data points) and stays silent otherwise.

- unit price well above this vendor's history for the same item;
- quantity unusually large for the same item on this project;
- invoices from one vendor split just under an approval threshold within a few days.
"""

from __future__ import annotations

import statistics
from datetime import timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.money import quantize_amount
from app.modules.invoices.models import Invoice, InvoiceLine, InvoiceStatus
from app.modules.matching.engine import Finding, normalize_text

MIN_HISTORY = 3
PRICE_FACTOR = Decimal("1.25")  # 25% above the median historic unit price
QUANTITY_FACTOR = Decimal("3")  # three times the median quantity
SPLIT_WINDOW_DAYS = 7
SPLIT_BAND = Decimal("0.10")  # both invoices within 10% below the threshold
# Demo approval tiers (CLAUDE.md §5.6). Configurable per organization in settings_json.ai.
DEFAULT_THRESHOLDS = (Decimal("1000"), Decimal("5000"), Decimal("15000"))
_IGNORED = (InvoiceStatus.REJECTED, InvoiceStatus.VOID)


def _median(values: list[Decimal]) -> Decimal:
    return Decimal(str(statistics.median(values)))


def findings(
    db: Session, inv: Invoice, lines: list[InvoiceLine], thresholds: tuple[Decimal, ...]
) -> list[Finding]:
    out: list[Finding] = []
    if inv.vendor_id is None:
        return out
    since = inv.received_at - timedelta(days=365)
    history = db.execute(
        select(
            InvoiceLine.description,
            InvoiceLine.unit_price,
            InvoiceLine.quantity,
            Invoice.project_id,
        )
        .join(Invoice, Invoice.id == InvoiceLine.invoice_id)
        .where(
            Invoice.organization_id == inv.organization_id,
            Invoice.vendor_id == inv.vendor_id,
            Invoice.id != inv.id,
            Invoice.status.notin_(_IGNORED),
            Invoice.received_at >= since,
            Invoice.received_at <= inv.received_at,
            Invoice.currency == inv.currency,
        )
    ).all()
    by_item: dict[str, list[tuple[Decimal, Decimal, object]]] = {}
    for desc, price, qty, project_id in history:
        by_item.setdefault(normalize_text(desc), []).append((price, qty, project_id))

    for ln in lines:
        past = by_item.get(normalize_text(ln.description), [])
        prices = [p for p, _q, _pr in past if p > 0]
        if len(prices) >= MIN_HISTORY:
            median = _median(prices)
            if ln.unit_price > median * PRICE_FACTOR:
                out.append(
                    Finding(
                        "anomaly_price",
                        f"line{ln.line_number}",
                        "low",
                        f"Line {ln.line_number} price is high for this vendor",
                        f"Unit price {ln.unit_price} vs a median of {median} over the last "
                        f"{len(prices)} invoices for '{ln.description}'.",
                        "Check the price against the PO or quote; no action needed if it was "
                        "agreed.",
                        {
                            "unit_price": ln.unit_price,
                            "median_price": median,
                            "history_points": len(prices),
                        },
                        amount_at_risk=quantize_amount((ln.unit_price - median) * ln.quantity),
                        blocking=False,
                    )
                )
        quantities = [q for _p, q, pr in past if pr == inv.project_id and q > 0]
        if inv.project_id and len(quantities) >= MIN_HISTORY:
            median_q = _median(quantities)
            if ln.quantity > median_q * QUANTITY_FACTOR:
                out.append(
                    Finding(
                        "anomaly_quantity",
                        f"line{ln.line_number}",
                        "info",
                        f"Line {ln.line_number} quantity is unusual for this project",
                        f"Quantity {ln.quantity} vs a median of {median_q} on "
                        f"{len(quantities)} earlier invoices for this item and project.",
                        "Confirm the quantity with the project manager.",
                        {
                            "quantity": ln.quantity,
                            "median_quantity": median_q,
                            "history_points": len(quantities),
                        },
                        blocking=False,
                    )
                )

    # Split invoices: this and another invoice from the vendor, a few days apart, both
    # just under the same approval threshold.
    for limit in thresholds:
        if not (limit * (1 - SPLIT_BAND) <= inv.total_amount < limit):
            continue
        window = timedelta(days=SPLIT_WINDOW_DAYS)
        siblings = db.scalars(
            select(Invoice).where(
                Invoice.organization_id == inv.organization_id,
                Invoice.vendor_id == inv.vendor_id,
                Invoice.id != inv.id,
                Invoice.status.notin_(_IGNORED),
                Invoice.received_at >= inv.received_at - window,
                Invoice.received_at <= inv.received_at + window,
                Invoice.total_amount >= limit * (1 - SPLIT_BAND),
                Invoice.total_amount < limit,
            )
        ).all()
        if siblings:
            combined = inv.total_amount + sum((s.total_amount for s in siblings), Decimal("0"))
            out.append(
                Finding(
                    "anomaly_split",
                    f"split{limit}",
                    "low",
                    "Possible split invoice",
                    f"{len(siblings) + 1} invoices from this vendor within "
                    f"{SPLIT_WINDOW_DAYS} days are each just under the {limit} approval "
                    f"threshold (combined {combined}).",
                    "Check whether these belong to one purchase; approval routing uses each "
                    "invoice's own amount.",
                    {
                        "threshold": limit,
                        "combined_total": combined,
                        "invoice_numbers": sorted(
                            [inv.invoice_number, *(s.invoice_number for s in siblings)]
                        ),
                    },
                    blocking=False,
                )
            )
    return out
